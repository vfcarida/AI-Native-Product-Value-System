"""
OpenAI model adapter implementation.
"""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Any

import httpx

from product_value_system.adapters.model_adapter import (
    Message,
    ModelChunk,
    ModelError,
    ModelResponse,
    ModelUsage,
    NetworkError,
    RateLimitError,
    Role,
    Tool,
    ToolCall,
    Usage,
)
from product_value_system.secrets.vault_client import resolve_secret
from product_value_system.security.hybrid_detector import HybridSecretDetector

if TYPE_CHECKING:
    from product_value_system.caching.prompt_cache import PromptCache

logger = logging.getLogger(__name__)


class OpenAIModelAdapter:
    """
    Adapter for OpenAI API (gpt-4, gpt-4-turbo, gpt-3.5-turbo, etc.).

    Handles:
    - Rate limiting with exponential backoff
    - Retries for transient failures
    - Real Server-Sent Events (SSE) streaming
    - Tool/function calling
    - Token usage tracking and USD cost calculation
    """

    # Pricing in USD per 1M tokens
    PRICING: dict[str, dict[str, float]] = {
        "gpt-4": {"input": 30.00, "output": 60.00},
        "gpt-4-turbo": {"input": 10.00, "output": 30.00},
        "gpt-4o": {"input": 2.50, "output": 10.00},
        "gpt-4o-mini": {"input": 0.15, "output": 0.60},
        "gpt-3.5-turbo": {"input": 0.50, "output": 1.50},
    }

    FLAG_MODEL_KEY = "enable_gpt4o"
    FLAG_MODEL_OVERRIDE = "gpt-4o"

    def __init__(
        self,
        api_key: str | None = None,
        model: str = "gpt-4",
        base_url: str = "https://api.openai.com/v1",
        timeout: float = 60.0,
        max_retries: int = 3,
        transport: httpx.AsyncBaseTransport | httpx.BaseTransport | None = None,
        client: httpx.AsyncClient | None = None,
        cache: "PromptCache | None" = None,
        cache_max_temperature: float = 0.3,
        feature_flag_client: Any | None = None,
        prompt_variant_prefixes: dict[str, str] | None = None,
    ) -> None:
        """
        Initialize OpenAI adapter.

        Args:
            api_key: OpenAI API key (defaults to OPENAI_API_KEY env var)
            model: Model identifier
            base_url: API base URL
            timeout: Request timeout in seconds
            max_retries: Max retry attempts for transient failures
            transport: Optional custom httpx transport (for testing)
            client: Optional pre-configured httpx.AsyncClient (for testing)
            feature_flag_client: Optional FeatureFlagClient for dynamic model/prompt selection
            prompt_variant_prefixes: Optional mapping of A/B variant keys to prompt prefixes
        """
        self.api_key = resolve_secret(
            vault_path="product-value-system/openai",
            key="api_key",
            env_vars=("OPENAI_API_KEY",),
            explicit=api_key,
        )
        if not self.api_key:
            raise ValueError(
                "OpenAI API key required (configure HashiCorp Vault or set OPENAI_API_KEY)"
            )

        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self.cache = cache
        self.cache_max_temperature = float(cache_max_temperature)
        self.feature_flag_client = feature_flag_client
        self.prompt_variant_prefixes = prompt_variant_prefixes
        self._secret_detector = HybridSecretDetector(use_ml=False)

        if client is not None:
            self._client = client
        else:
            client_kwargs: dict[str, Any] = {
                "base_url": self.base_url,
                "headers": {
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                "timeout": httpx.Timeout(timeout=self.timeout),
            }
            if transport is not None:
                client_kwargs["transport"] = transport
            self._client = httpx.AsyncClient(**client_kwargs)

    @property
    def client(self) -> httpx.AsyncClient:
        """Return underlying HTTP client."""
        return self._client

    async def _maybe_get_cached(
        self,
        *,
        should_cache: bool,
        messages: list[Message | dict[str, Any]],
        model_name: str,
        temperature: float,
        max_tokens: int | None,
        tools: list[Tool | dict[str, Any]] | None,
    ) -> ModelResponse | None:
        if not should_cache or self.cache is None:
            return None
        from product_value_system.caching.prompt_cache import deserialize_model_response

        cached = await self.cache.get(
            messages=messages,
            model=model_name,
            temperature=temperature,
            max_tokens=max_tokens,
            tools=tools,
        )
        if cached is not None:
            logger.info("PromptCache hit for OpenAI model %s", model_name)
            return deserialize_model_response(cached)
        return None

    async def _maybe_set_cached(
        self,
        *,
        should_cache: bool,
        messages: list[Message | dict[str, Any]],
        model_name: str,
        temperature: float,
        max_tokens: int | None,
        tools: list[Tool | dict[str, Any]] | None,
        model_response: ModelResponse,
    ) -> None:
        if not should_cache or self.cache is None:
            return
        from product_value_system.caching.prompt_cache import serialize_model_response

        await self.cache.set(
            messages=messages,
            model=model_name,
            temperature=temperature,
            max_tokens=max_tokens,
            response=serialize_model_response(model_response),
            tools=tools,
        )

    async def _handle_rate_limit_or_error(
        self, response: httpx.Response, *, attempt: int, max_attempts: int, is_stream: bool = False
    ) -> bool:
        """Handle 429/4xx/5xx responses; returns True to retry or raises."""
        if response.status_code == 429:
            retry_after = float(response.headers.get("Retry-After", 5))
            if attempt < max_attempts - 1:
                await asyncio.sleep(retry_after)
                return True
            raise RateLimitError(retry_after)
        if response.status_code >= 400:
            raw_err = (
                (await response.aread()).decode("utf-8", errors="replace")
                if is_stream
                else response.text
            )
            safe_text = self._secret_detector.redact_secrets(raw_err)
            prefix = "OpenAI API error" if is_stream else "API error"
            raise ModelError(f"{prefix}: {response.status_code} {safe_text}")
        return False

    async def invoke(
        self,
        messages: list[Message | dict[str, Any]],
        tools: list[Tool | dict[str, Any]] | None = None,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> ModelResponse:
        """Invoke OpenAI chat completion API with optional token cache and feature flags."""
        from product_value_system.feature_flags.client import resolve_adapter_flags

        explicit_model = kwargs.get("model")
        flag_res = resolve_adapter_flags(
            self.feature_flag_client,
            default_model=self.model,
            explicit_model=str(explicit_model) if explicit_model else None,
            messages=list(messages),
            model_flag_key=self.FLAG_MODEL_KEY,
            flag_model_override=self.FLAG_MODEL_OVERRIDE,
            kwargs=kwargs,
            prompt_variant_prefixes=self.prompt_variant_prefixes,
        )
        model_name = flag_res.model
        messages = flag_res.messages
        if flag_res.model != self.model and "model" not in kwargs:
            kwargs["model"] = flag_res.model
        max_attempts = max(1, self.max_retries) if flag_res.enable_retry_logic else 1
        should_cache = (
            self.cache is not None
            and flag_res.enable_caching
            and temperature < self.cache_max_temperature
        )
        cached_resp = await self._maybe_get_cached(
            should_cache=should_cache,
            messages=messages,
            model_name=model_name,
            temperature=temperature,
            max_tokens=max_tokens,
            tools=tools,
        )
        if cached_resp is not None:
            return cached_resp

        payload = self._build_payload(messages, tools, temperature, max_tokens, **kwargs)
        for attempt in range(max_attempts):
            try:
                response = await self._client.post("/chat/completions", json=payload)
                if await self._handle_rate_limit_or_error(
                    response, attempt=attempt, max_attempts=max_attempts
                ):
                    continue
                model_response = self._parse_response(response.json())
                await self._maybe_set_cached(
                    should_cache=should_cache,
                    messages=messages,
                    model_name=model_name,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    tools=tools,
                    model_response=model_response,
                )
                return model_response
            except httpx.RequestError as e:
                if attempt < max_attempts - 1:
                    await asyncio.sleep(2**attempt)
                    continue
                raise NetworkError(f"Request failed: {e}") from e

        raise ModelError("Max retries exceeded")

    @staticmethod
    def _parse_stream_usage(data: dict[str, Any]) -> ModelUsage | None:
        usage_data = data.get("usage")
        if not isinstance(usage_data, dict):
            return None
        prompt_tokens = int(usage_data.get("prompt_tokens", 0))
        completion_tokens = int(usage_data.get("completion_tokens", 0))
        total_tokens = int(usage_data.get("total_tokens", prompt_tokens + completion_tokens))
        return ModelUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
        )

    @staticmethod
    def _decode_sse_data(raw_line: str) -> tuple[bool, dict[str, Any] | None]:
        """Parse one SSE line; returns ``(is_done, json_payload_or_none)``."""
        line = raw_line.strip()
        if not line or line.startswith(":"):
            return False, None
        if line == "data: [DONE]":
            return True, None
        if not line.startswith("data: "):
            return False, None
        try:
            return False, json.loads(line[6:])
        except json.JSONDecodeError:
            logger.warning("Skipping malformed OpenAI SSE JSON payload")
            return False, None

    @staticmethod
    def _chunk_from_sse_payload(
        data: dict[str, Any],
        accumulated_usage: ModelUsage | None,
        finish_reason: str | None,
        yielded_final: bool,
    ) -> tuple[ModelChunk | None, str | None, bool]:
        choices = data.get("choices", [])
        if not choices:
            if accumulated_usage is not None and not yielded_final:
                return (
                    ModelChunk(
                        delta="",
                        finish_reason=finish_reason or "stop",
                        usage=accumulated_usage,
                    ),
                    finish_reason,
                    True,
                )
            return None, finish_reason, yielded_final

        choice = choices[0]
        content_delta = str(choice.get("delta", {}).get("content") or "")
        chunk_finish = choice.get("finish_reason")
        next_finish = str(chunk_finish) if chunk_finish else finish_reason
        if not (content_delta or chunk_finish):
            return None, next_finish, yielded_final
        return (
            ModelChunk(
                delta=content_delta,
                finish_reason=next_finish if chunk_finish else None,
                usage=accumulated_usage if chunk_finish else None,
            ),
            next_finish,
            bool(chunk_finish) or yielded_final,
        )

    async def _consume_sse_lines(
        self,
        response: httpx.Response,
    ) -> AsyncIterator[ModelChunk]:
        accumulated_usage: ModelUsage | None = None
        finish_reason: str | None = None
        yielded_any = False
        yielded_final = False
        async for raw_line in response.aiter_lines():
            is_done, data = self._decode_sse_data(raw_line)
            if is_done:
                break
            if data is None:
                continue
            parsed_usage = self._parse_stream_usage(data)
            if parsed_usage is not None:
                accumulated_usage = parsed_usage
            chunk, finish_reason, yielded_final = self._chunk_from_sse_payload(
                data, accumulated_usage, finish_reason, yielded_final
            )
            if chunk is not None:
                yielded_any = True
                yield chunk

        if not yielded_final and (yielded_any or accumulated_usage is not None):
            final_usage = accumulated_usage or ModelUsage(
                prompt_tokens=0, completion_tokens=0, total_tokens=0
            )
            yield ModelChunk(
                delta="",
                finish_reason=finish_reason or "stop",
                usage=final_usage,
            )

    async def stream(
        self,
        messages: list[Message | dict[str, Any]],
        tools: list[Tool | dict[str, Any]] | None = None,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ModelChunk]:
        """Stream model response with real Server-Sent Events parsing."""
        payload = self._build_payload(messages, tools, temperature, max_tokens, **kwargs)
        payload["stream"] = True
        yielded_any = False

        for attempt in range(self.max_retries):
            try:
                async with self._client.stream(
                    "POST", "/chat/completions", json=payload
                ) as response:
                    if await self._handle_rate_limit_or_error(
                        response, attempt=attempt, max_attempts=self.max_retries, is_stream=True
                    ):
                        continue
                    async for chunk in self._consume_sse_lines(response):
                        yielded_any = True
                        yield chunk
                return
            except httpx.RequestError as exc:
                if not yielded_any and attempt < self.max_retries - 1:
                    await asyncio.sleep(2**attempt)
                    continue
                raise NetworkError(f"Stream connection failed: {exc}") from exc

    @staticmethod
    def _format_messages_for_payload(
        messages: list[Message | dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], list[str]]:
        formatted: list[dict[str, Any]] = []
        cached_segments: list[str] = []
        for msg in messages:
            if isinstance(msg, Message):
                formatted.append({"role": msg.role.value, "content": msg.content})
                if msg.cache_control:
                    cached_segments.append(f"{msg.role.value}:{msg.content}")
            elif isinstance(msg, dict):
                role_val = msg.get("role", "user")
                role_str = role_val.value if isinstance(role_val, Role) else str(role_val)
                content_str = str(msg.get("content", ""))
                formatted.append({"role": role_str, "content": content_str})
                if msg.get("cache_control"):
                    cached_segments.append(f"{role_str}:{content_str}")
            else:
                raise ValueError(f"Unsupported message type: {type(msg)}")
        return formatted, cached_segments

    @staticmethod
    def _format_tools_for_payload(tools: list[Tool | dict[str, Any]]) -> list[dict[str, Any]]:
        formatted_tools: list[dict[str, Any]] = []
        for tool in tools:
            if isinstance(tool, Tool):
                formatted_tools.append(
                    {
                        "type": "function",
                        "function": {
                            "name": tool.name,
                            "description": tool.description,
                            "parameters": tool.parameters,
                        },
                    }
                )
            elif isinstance(tool, dict):
                formatted_tools.append(tool)
        return formatted_tools

    def _build_payload(
        self,
        messages: list[Message | dict[str, Any]],
        tools: list[Tool | dict[str, Any]] | None,
        temperature: float,
        max_tokens: int | None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Build OpenAI API request payload with native Structured Outputs & prompt caching."""
        import hashlib

        response_schema = kwargs.pop("response_schema", None)
        prompt_cache_key = kwargs.pop("prompt_cache_key", None)
        formatted_messages, cached_segments = self._format_messages_for_payload(messages)

        payload: dict[str, Any] = {
            "model": kwargs.pop("model", self.model),
            "messages": formatted_messages,
            "temperature": temperature,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if response_schema is not None and "response_format" not in kwargs:
            schema_name, json_schema = self._normalize_response_schema(response_schema)
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": schema_name, "strict": True, "schema": json_schema},
            }
        if prompt_cache_key:
            payload["prompt_cache_key"] = str(prompt_cache_key)
        elif cached_segments:
            prefix_hash = hashlib.sha256("\n".join(cached_segments).encode("utf-8")).hexdigest()
            payload["prompt_cache_key"] = f"pvs-cache-{prefix_hash[:16]}"
        if tools:
            payload["tools"] = self._format_tools_for_payload(tools)
        payload.update(kwargs)
        return payload

    @staticmethod
    def _normalize_response_schema(schema_or_model: Any) -> tuple[str, dict[str, Any]]:
        """Convert Pydantic BaseModel subclass or JSON Schema dict to OpenAI strict schema."""
        if isinstance(schema_or_model, type) and hasattr(schema_or_model, "model_json_schema"):
            raw = dict(schema_or_model.model_json_schema())
            raw.setdefault("additionalProperties", False)
            return schema_or_model.__name__, raw
        if isinstance(schema_or_model, dict):
            raw = dict(schema_or_model)
            raw.setdefault("additionalProperties", False)
            return str(raw.get("title", "StructuredResponse")), raw
        raise ValueError(f"Unsupported response_schema type: {type(schema_or_model)}")

    def _parse_response(self, data: dict[str, Any]) -> ModelResponse:
        """Parse OpenAI API response including native cached token usage."""
        choice = data["choices"][0]
        message = choice["message"]

        content = message.get("content") or ""

        tool_calls = None
        if "tool_calls" in message and message["tool_calls"]:
            tool_calls = [
                ToolCall(
                    id=tc["id"],
                    name=tc["function"]["name"],
                    arguments=tc["function"]["arguments"],
                )
                for tc in message["tool_calls"]
            ]

        usage = None
        if "usage" in data:
            u = data["usage"]
            prompt_details = u.get("prompt_tokens_details") or {}
            cached_tokens = int(
                prompt_details.get("cached_tokens", 0)
                if isinstance(prompt_details, dict)
                else 0
            )
            usage = Usage(
                input_tokens=u["prompt_tokens"],
                output_tokens=u["completion_tokens"],
                total_tokens=u["total_tokens"],
                cache_read_tokens=cached_tokens,
            )

        return ModelResponse(
            content=content,
            tool_calls=tool_calls,
            usage=usage,
            finish_reason=choice.get("finish_reason"),
            model=data.get("model"),
        )

    def calculate_cost(self, usage: Usage, model: str | None = None) -> float:
        """
        Calculate cost in USD from token usage, including 50% OpenAI prompt cache discount.

        Args:
            usage: Token usage stats
            model: Model identifier (defaults to self.model)

        Returns:
            Cost in USD
        """
        resolved_model = model or self.model
        pricing = self.PRICING.get(resolved_model, self.PRICING["gpt-4"])

        cached_tokens = min(usage.cache_read_tokens, usage.prompt_tokens)
        uncached_prompt_tokens = max(0, usage.prompt_tokens - cached_tokens)
        input_cost = (uncached_prompt_tokens / 1_000_000) * pricing["input"]
        cached_cost = (cached_tokens / 1_000_000) * (pricing["input"] * 0.50)
        output_cost = (usage.completion_tokens / 1_000_000) * pricing["output"]
        return input_cost + cached_cost + output_cost

    async def close(self) -> None:
        """Close underlying HTTP client."""
        await self._client.aclose()


OpenAIAdapter = OpenAIModelAdapter
