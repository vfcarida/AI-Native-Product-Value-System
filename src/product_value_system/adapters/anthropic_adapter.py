"""Anthropic Claude model adapter with extended context caching and vision support (W1-03)."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
from collections.abc import AsyncIterator
from dataclasses import dataclass
from types import TracebackType
from typing import TYPE_CHECKING, Any, Self

import httpx

from product_value_system.adapters.model_adapter import (
    Message,
    ModelAdapter,
    ModelChunk,
    ModelError,
    ModelResponse,
    ModelUsage,
    NetworkError,
    RateLimitError,
    Role,
    Tool,
    ToolCall,
)
from product_value_system.secrets.vault_client import resolve_secret
from product_value_system.security.hybrid_detector import HybridSecretDetector

if TYPE_CHECKING:
    from product_value_system.caching.prompt_cache import PromptCache

logger = logging.getLogger(__name__)

_PROMPT_CACHING_BETA_HEADER = "prompt-caching-2024-07-31"
_MAX_CACHE_BREAKPOINTS = 4
_TRANSIENT_STATUS_CODES = frozenset({500, 502, 503, 529})
_FINISH_REASON_MAP: dict[str | None, str | None] = {
    "end_turn": "stop",
    "max_tokens": "length",
    "stop_sequence": "stop",
    "tool_use": "tool_calls",
}


@dataclass
class AnthropicCacheStats:
    """Cumulative Anthropic ephemeral prompt-cache hit/miss and FinOps savings metrics."""

    cache_ttl_seconds: int = 300
    requests: int = 0
    cache_hits: int = 0
    cache_misses: int = 0
    cache_writes: int = 0
    cache_read_tokens: int = 0
    cache_creation_tokens: int = 0
    estimated_savings_usd: float = 0.0
    degraded_fallbacks: int = 0

    @property
    def hit_rate(self) -> float:
        """Return ratio of requests hitting Anthropic's prompt cache in ``[0.0, 1.0]``."""
        return (self.cache_hits / self.requests) if self.requests > 0 else 0.0

    def to_dict(self) -> dict[str, Any]:
        """Serialize metrics as a JSON-friendly dictionary."""
        return {
            "cache_ttl_seconds": self.cache_ttl_seconds,
            "requests": self.requests,
            "cache_hits": self.cache_hits,
            "cache_misses": self.cache_misses,
            "cache_writes": self.cache_writes,
            "cache_read_tokens": self.cache_read_tokens,
            "cache_creation_tokens": self.cache_creation_tokens,
            "estimated_savings_usd": round(self.estimated_savings_usd, 6),
            "hit_rate": round(self.hit_rate, 4),
            "degraded_fallbacks": self.degraded_fallbacks,
        }


def _estimate_tokens(content: Any) -> int:
    """Estimate token count using deterministic ~4 chars/token heuristic."""
    if isinstance(content, str):
        return max(0, len(content) // 4)
    if isinstance(content, list):
        total = 0
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                total += len(str(item.get("text", ""))) // 4
        return total
    return len(str(content)) // 4


def _normalize_content_blocks(content: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize Anthropic native & OpenAI ``image_url`` multimodal content blocks."""
    normalized: list[dict[str, Any]] = []
    for block in content:
        block_type = block.get("type")
        if block_type == "image_url":
            image_url_obj = block.get("image_url", {})
            url = (
                image_url_obj.get("url", "")
                if isinstance(image_url_obj, dict)
                else str(image_url_obj)
            )
            if url.startswith("data:") and ";base64," in url:
                header, b64_data = url.split(";base64,", 1)
                media_type = header[5:] or "image/png"
                normalized.append(
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": media_type,
                            "data": b64_data,
                        },
                    }
                )
            else:
                normalized.append(
                    {
                        "type": "image",
                        "source": {"type": "url", "url": url},
                    }
                )
        else:
            normalized.append(dict(block))
    return normalized


def _payload_has_cache_control(payload: dict[str, Any]) -> bool:
    """Return ``True`` if ``payload`` includes any ``cache_control`` block."""
    system_val = payload.get("system")
    if isinstance(system_val, list) and any(
        isinstance(b, dict) and "cache_control" in b for b in system_val
    ):
        return True
    for msg in payload.get("messages", []):
        content = msg.get("content") if isinstance(msg, dict) else None
        if isinstance(content, list) and any(
            isinstance(b, dict) and "cache_control" in b for b in content
        ):
            return True
    return False


def _strip_cache_control(payload: dict[str, Any]) -> dict[str, Any]:
    """Return a shallow-copied payload with all ``cache_control`` markers removed."""
    cleaned = dict(payload)
    system_val = payload.get("system")
    if isinstance(system_val, list):
        cleaned["system"] = [
            {k: v for k, v in b.items() if k != "cache_control"} if isinstance(b, dict) else b
            for b in system_val
        ]
    new_messages: list[dict[str, Any]] = []
    for msg in payload.get("messages", []):
        if isinstance(msg, dict) and isinstance(msg.get("content"), list):
            msg_copy = dict(msg)
            msg_copy["content"] = [
                {k: v for k, v in b.items() if k != "cache_control"} if isinstance(b, dict) else b
                for b in msg["content"]
            ]
            new_messages.append(msg_copy)
        else:
            new_messages.append(msg)
    cleaned["messages"] = new_messages
    return cleaned


class AnthropicAdapter:
    """Async adapter for Anthropic Claude models with extended context caching (W1-03).

    Implements the ``ModelAdapter`` protocol (``invoke`` / ``stream``) plus convenience
    ``chat()`` and ``embed()`` parity methods, automatic ephemeral ``cache_control``
    injection (up to 90% cost discount on cache reads, 5-minute TTL), multimodal vision
    inputs, SSE streaming with cache-usage tracking, and graceful caching degradation.
    """

    SUPPORTED_MODELS: tuple[str, ...] = (
        "claude-3-5-sonnet-20241022",
        "claude-3-5-sonnet-latest",
        "claude-3-5-haiku-20241022",
        "claude-3-5-haiku-latest",
        "claude-opus-4-20250514",
        "claude-sonnet-4-20250514",
        "claude-3-opus-20240229",
        "claude-3-sonnet-20240229",
        "claude-3-haiku-20240307",
    )

    # Pricing in USD per 1M tokens (cache reads = 0.10x input; cache writes = 1.25x input)
    PRICING: dict[str, dict[str, float]] = {
        "claude-3-5-sonnet-20241022": {"input": 3.00, "output": 15.00},
        "claude-3-5-sonnet-latest": {"input": 3.00, "output": 15.00},
        "claude-3-5-haiku-20241022": {"input": 0.80, "output": 4.00},
        "claude-3-5-haiku-latest": {"input": 0.80, "output": 4.00},
        "claude-sonnet-4-20250514": {"input": 3.00, "output": 15.00},
        "claude-opus-4-20250514": {"input": 15.00, "output": 75.00},
        "claude-3-sonnet-20240229": {"input": 3.00, "output": 15.00},
        "claude-3-opus-20240229": {"input": 15.00, "output": 75.00},
        "claude-3-haiku-20240307": {"input": 0.25, "output": 1.25},
    }

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float = 60.0,
        max_retries: int = 3,
        transport: httpx.AsyncBaseTransport | httpx.BaseTransport | None = None,
        client: httpx.AsyncClient | None = None,
        cache: PromptCache | None = None,
        cache_max_temperature: float = 0.3,
        *,
        enable_caching: bool = True,
        cache_threshold_tokens: int = 5000,
        cache_ttl_seconds: int = 300,
        strict_model_validation: bool = False,
    ) -> None:
        """Initialize the Anthropic Claude adapter.

        Args:
            api_key: Anthropic API key (falls back to Vault / ``ANTHROPIC_API_KEY``).
            base_url: Base API URL (defaults to ``https://api.anthropic.com``).
            model: Default model identifier (defaults to ``claude-3-5-sonnet-20241022``).
            timeout: HTTP request timeout in seconds.
            max_retries: Maximum retry attempts on rate limits / transient errors.
            transport: Optional ``httpx`` transport (e.g. ``httpx.MockTransport``).
            client: Optional pre-configured ``httpx.AsyncClient``.
            cache: Optional external :class:`PromptCache` for response-level caching.
            cache_max_temperature: Max sampling temperature eligible for ``PromptCache``.
            enable_caching: Automatically inject Anthropic ephemeral ``cache_control``
                breakpoints on large system prompts and historical user context blocks.
            cache_threshold_tokens: Minimum estimated tokens (~4 chars/token) before
                automatic ``cache_control`` injection activates (default ``5000``).
            cache_ttl_seconds: Anthropic ephemeral cache TTL in seconds (default ``300``).
            strict_model_validation: If ``True``, raise ``ValueError`` for models not in
                :attr:`SUPPORTED_MODELS`.

        Raises:
            ValueError: If no API key is configured or ``strict_model_validation`` fails.
        """
        self.api_key = resolve_secret(
            vault_path="product-value-system/anthropic",
            key="api_key",
            env_vars=("ANTHROPIC_API_KEY",),
            explicit=api_key,
        )
        if not self.api_key:
            raise ValueError(
                "Anthropic API key required. Configure HashiCorp Vault, "
                "set ANTHROPIC_API_KEY env var, or pass api_key parameter."
            )
        if not self.api_key.startswith("sk-ant-"):
            logger.warning("Anthropic API key does not start with expected 'sk-ant-' prefix")

        if cache_threshold_tokens < 0:
            raise ValueError("cache_threshold_tokens must be non-negative")

        self._secret_detector = HybridSecretDetector(use_ml=False)

        resolved_base_url = (
            base_url or os.getenv("ANTHROPIC_BASE_URL") or "https://api.anthropic.com"
        )
        self.base_url = resolved_base_url.rstrip("/")
        self.model = model or os.getenv("ANTHROPIC_DEFAULT_MODEL") or "claude-3-5-sonnet-20241022"
        if strict_model_validation and self.model not in self.SUPPORTED_MODELS:
            raise ValueError(
                f"Unsupported model: {self.model}. Supported models: {self.SUPPORTED_MODELS}"
            )

        self.timeout = timeout
        self.max_retries = max(1, int(max_retries))
        self.cache = cache
        self.cache_max_temperature = float(cache_max_temperature)
        self.enable_caching = bool(enable_caching)
        self.cache_threshold_tokens = int(cache_threshold_tokens)
        self.cache_ttl_seconds = int(cache_ttl_seconds)
        self.cache_stats = AnthropicCacheStats(cache_ttl_seconds=self.cache_ttl_seconds)

        if client is not None:
            self.client = client
        else:
            client_kwargs: dict[str, Any] = {
                "base_url": self.base_url,
                "headers": {
                    "Authorization": f"Bearer {self.api_key}",
                    "x-api-key": self.api_key,
                    "anthropic-version": "2023-06-01",
                    "Content-Type": "application/json",
                },
                "timeout": httpx.Timeout(timeout=self.timeout),
            }
            if transport is not None:
                client_kwargs["transport"] = transport
            self.client = httpx.AsyncClient(**client_kwargs)

    async def __aenter__(self) -> Self:
        """Enter async context manager."""
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Exit async context manager and close underlying HTTP client."""
        await self.close()

    def _prepare_cached_messages(
        self,
        messages: list[Message | dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Normalize messages and automatically mark large context prefixes for caching.

        Applies ``cache_control: {"type": "ephemeral"}`` (up to Anthropic's 4-breakpoint
        limit) to:
        - Messages already carrying explicit ``cache_control``
        - System messages whose estimated tokens >= ``cache_threshold_tokens``
        - Non-final user messages whose estimated tokens >= ``cache_threshold_tokens``
        """
        normalized: list[dict[str, Any]] = []
        for msg in messages:
            if isinstance(msg, Message):
                entry: dict[str, Any] = {
                    "role": msg.role.value,
                    "content": msg.content,
                }
                if msg.cache_control:
                    entry["cache_control"] = {"type": "ephemeral"}
            elif isinstance(msg, dict):
                role_val = msg.get("role")
                role_str = role_val.value if isinstance(role_val, Role) else str(role_val or "")
                raw_content = msg.get("content", "")
                entry = {
                    "role": role_str,
                    "content": (
                        _normalize_content_blocks(raw_content)
                        if isinstance(raw_content, list)
                        else str(raw_content)
                    ),
                }
                if msg.get("cache_control"):
                    entry["cache_control"] = (
                        msg["cache_control"]
                        if isinstance(msg["cache_control"], dict)
                        else {"type": "ephemeral"}
                    )
            else:
                raise ValueError(f"Unsupported message type: {type(msg)}")
            normalized.append(entry)

        if not self.enable_caching:
            return normalized

        breakpoints = sum(1 for m in normalized if "cache_control" in m)
        last_index = len(normalized) - 1
        for idx, entry in enumerate(normalized):
            if breakpoints >= _MAX_CACHE_BREAKPOINTS or "cache_control" in entry:
                continue
            role = entry["role"]
            if role == "system" or (role == "user" and idx < last_index):
                if _estimate_tokens(entry["content"]) >= self.cache_threshold_tokens:
                    entry["cache_control"] = {"type": "ephemeral"}
                    breakpoints += 1
        return normalized

    def _build_payload(
        self,
        messages: list[Message | dict[str, Any]],
        tools: list[Tool | dict[str, Any]] | None = None,
        temperature: float = 0.7,
        max_tokens: int | None = 2000,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Validate messages and build Anthropic ``/v1/messages`` JSON payload."""
        if not messages:
            raise ValueError("messages list cannot be empty")

        response_schema = kwargs.pop("response_schema", None)
        prepared = self._prepare_cached_messages(messages)

        system_entries: list[tuple[str, dict[str, Any] | None]] = []
        user_messages: list[dict[str, Any]] = []

        for entry in prepared:
            role_str = str(entry["role"])
            if role_str not in {"system", "user", "assistant", "tool"}:
                raise ValueError(f"Invalid message role: '{role_str}'")

            cache_ctrl: dict[str, Any] | None = entry.get("cache_control")
            content = entry["content"]

            if role_str == "system":
                text_val = (
                    "\n".join(str(b.get("text", "")) for b in content if isinstance(b, dict))
                    if isinstance(content, list)
                    else str(content)
                )
                system_entries.append((text_val, cache_ctrl))
            else:
                mapped_role = "user" if role_str == "tool" else role_str
                if isinstance(content, list):
                    blocks = [dict(b) for b in content]
                    if cache_ctrl is not None and blocks:
                        blocks[-1]["cache_control"] = dict(cache_ctrl)
                    user_messages.append({"role": mapped_role, "content": blocks})
                elif cache_ctrl is not None:
                    user_messages.append(
                        {
                            "role": mapped_role,
                            "content": [
                                {
                                    "type": "text",
                                    "text": str(content),
                                    "cache_control": dict(cache_ctrl),
                                }
                            ],
                        }
                    )
                else:
                    user_messages.append({"role": mapped_role, "content": str(content)})

        if response_schema is not None:
            from product_value_system.adapters.model_adapter import schema_to_json_schema

            schema_dict = schema_to_json_schema(response_schema)
            schema_instruction = (
                "Respond ONLY with valid JSON strictly matching this JSON Schema:\n"
                f"{json.dumps(schema_dict, separators=(',', ':'))}"
            )
            system_entries.append((schema_instruction, None))

        resolved_max_tokens = max_tokens if max_tokens is not None else 2000
        payload: dict[str, Any] = {
            "model": kwargs.pop("model", self.model),
            "messages": user_messages,
            "max_tokens": resolved_max_tokens,
            "temperature": temperature,
        }

        if system_entries:
            if any(ctrl is not None for _, ctrl in system_entries):
                system_blocks: list[dict[str, Any]] = []
                for text, ctrl in system_entries:
                    block: dict[str, Any] = {"type": "text", "text": text}
                    if ctrl is not None:
                        block["cache_control"] = dict(ctrl)
                    system_blocks.append(block)
                payload["system"] = system_blocks
            else:
                payload["system"] = "\n".join(text for text, _ in system_entries)

        if tools:
            payload["tools"] = self._convert_tools(tools)

        payload.update(kwargs)
        return payload

    @staticmethod
    def _parse_retry_after(response: httpx.Response, attempt: int) -> float:
        """Compute retry delay honoring numeric ``Retry-After`` or capped exponential backoff."""
        raw = response.headers.get("Retry-After")
        if raw is not None:
            try:
                return max(0.0, float(raw))
            except ValueError:
                pass
        return float(min(16.0, (2**attempt)))

    @staticmethod
    def _is_cache_control_error(status_code: int, message: str) -> bool:
        """Return ``True`` when Anthropic rejects ``cache_control`` for a request."""
        lower = message.lower()
        return status_code == 400 and ("cache_control" in lower or "prompt-caching" in lower)

    def _record_cache_usage(self, usage: ModelUsage, model: str) -> None:
        """Update cumulative Anthropic prompt-cache hit/miss and FinOps savings stats."""
        pricing = self.PRICING.get(model, self.PRICING["claude-3-5-sonnet-20241022"])
        self.cache_stats.requests += 1
        if usage.cache_read_tokens > 0:
            self.cache_stats.cache_hits += 1
            self.cache_stats.cache_read_tokens += usage.cache_read_tokens
            # Cache reads cost 10% of normal input rate -> 90% discount saved
            self.cache_stats.estimated_savings_usd += (
                usage.cache_read_tokens / 1_000_000
            ) * (pricing["input"] * 0.90)
        else:
            self.cache_stats.cache_misses += 1
        if usage.cache_creation_tokens > 0:
            self.cache_stats.cache_writes += 1
            self.cache_stats.cache_creation_tokens += usage.cache_creation_tokens

    def _extract_error_message(self, response: httpx.Response, raw_text: str | None = None) -> str:
        """Extract and redact API error messages without leaking credentials."""
        try:
            error_data = response.json() if raw_text is None else json.loads(raw_text)
            error_msg = (
                error_data.get("error", {}).get("message")
                if isinstance(error_data, dict)
                else str(error_data)
            ) or f"HTTP {response.status_code}"
        except (json.JSONDecodeError, ValueError):
            error_msg = (raw_text if raw_text is not None else response.text) or (
                f"HTTP {response.status_code}"
            )
        return self._secret_detector.redact(str(error_msg))

    async def chat(
        self,
        messages: list[Message | dict[str, Any]],
        *,
        temperature: float = 0.7,
        max_tokens: int | None = 4096,
        **kwargs: Any,
    ) -> str:
        """Convenience single-turn/multi-turn chat helper returning response text (W1-03)."""
        response = await self.invoke(
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            **kwargs,
        )
        return response.content

    async def embed(self, text: str) -> list[float]:
        """Raise ``NotImplementedError`` (Anthropic does not offer a native embeddings API)."""
        _ = text
        raise NotImplementedError(
            "Anthropic does not provide an embeddings API. "
            "Use OpenAIEmbeddingAdapter or GeminiEmbeddingAdapter for embeddings."
        )

    async def invoke(
        self,
        messages: list[Message | dict[str, Any]],
        tools: list[Tool | dict[str, Any]] | None = None,
        temperature: float = 0.7,
        max_tokens: int | None = 2000,
        **kwargs: Any,
    ) -> ModelResponse:
        """Invoke Anthropic Claude ``/v1/messages`` with retries and caching.

        Args:
            messages: List of ``Message`` dataclasses or dicts (supports multimodal vision).
            tools: Optional ``Tool`` dataclasses or OpenAI/Anthropic tool schemas.
            temperature: Sampling temperature in ``[0.0, 1.0]``.
            max_tokens: Maximum tokens to generate (default ``2000``).
            **kwargs: Additional API options (e.g. ``model``, ``response_schema``).

        Returns:
            Parsed :class:`ModelResponse` with usage (including cache metrics).
        """
        payload = self._build_payload(
            messages=messages,
            tools=tools,
            temperature=temperature,
            max_tokens=max_tokens,
            **kwargs,
        )
        model_name = str(payload.get("model") or self.model)
        should_cache = self.cache is not None and temperature < self.cache_max_temperature
        if should_cache and self.cache is not None:
            from product_value_system.caching.prompt_cache import deserialize_model_response

            cached = await self.cache.get(
                messages=messages,
                model=model_name,
                temperature=temperature,
                max_tokens=max_tokens,
                tools=tools,
            )
            if cached is not None:
                logger.info("PromptCache hit for Anthropic model %s", model_name)
                return deserialize_model_response(cached)

        active_payload = payload
        degraded_cache = False

        for attempt in range(self.max_retries):
            req_headers = (
                {"anthropic-beta": _PROMPT_CACHING_BETA_HEADER}
                if _payload_has_cache_control(active_payload)
                else None
            )
            try:
                response = await self.client.post(
                    "/v1/messages",
                    json=active_payload,
                    headers=req_headers,
                )

                if response.status_code == 429:
                    retry_after = self._parse_retry_after(response, attempt)
                    if attempt < self.max_retries - 1:
                        logger.warning("Anthropic rate limit hit; retrying in %.2fs", retry_after)
                        await asyncio.sleep(retry_after)
                        continue
                    raise RateLimitError(
                        f"Rate limit exceeded. Retry after {retry_after}s",
                        retry_after_seconds=retry_after,
                    )

                if response.status_code in _TRANSIENT_STATUS_CODES:
                    if attempt < self.max_retries - 1:
                        delay = min(16.0, float(2**attempt))
                        logger.warning(
                            "Anthropic transient HTTP %d; retrying in %.2fs",
                            response.status_code,
                            delay,
                        )
                        await asyncio.sleep(delay)
                        continue
                    safe_msg = self._extract_error_message(response)
                    raise ModelError(f"Anthropic API error: {safe_msg}")

                if response.status_code >= 400:
                    safe_msg = self._extract_error_message(response)
                    if (
                        not degraded_cache
                        and _payload_has_cache_control(active_payload)
                        and self._is_cache_control_error(response.status_code, safe_msg)
                    ):
                        logger.warning(
                            "Anthropic rejected cache_control (%s); retrying without caching",
                            safe_msg,
                        )
                        active_payload = _strip_cache_control(active_payload)
                        degraded_cache = True
                        self.cache_stats.degraded_fallbacks += 1
                        retry_resp = await self.client.post("/v1/messages", json=active_payload)
                        if retry_resp.status_code < 400:
                            model_response = self._parse_response(retry_resp.json())
                            return model_response
                        safe_msg = self._extract_error_message(retry_resp)
                    raise ModelError(f"Anthropic API error: {safe_msg}")

                data: dict[str, Any] = response.json()
                model_response = self._parse_response(data)
                if should_cache and self.cache is not None:
                    from product_value_system.caching.prompt_cache import serialize_model_response

                    await self.cache.set(
                        messages=messages,
                        model=model_name,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        response=serialize_model_response(model_response),
                        tools=tools,
                    )
                return model_response

            except httpx.RequestError as exc:
                if attempt < self.max_retries - 1:
                    backoff = min(16.0, (2**attempt) + random.uniform(0.0, 0.25))
                    await asyncio.sleep(backoff)
                    continue
                raise NetworkError(
                    f"Request failed after {self.max_retries} attempts: {exc}"
                ) from exc

        raise ModelError("Unexpected: retry loop exhausted")  # pragma: no cover

    async def stream(
        self,
        messages: list[Message | dict[str, Any]],
        tools: list[Tool | dict[str, Any]] | None = None,
        temperature: float = 0.7,
        max_tokens: int | None = 2000,
        **kwargs: Any,
    ) -> AsyncIterator[ModelChunk]:
        """Stream Claude response via Server-Sent Events with cache-token usage tracking."""
        payload = self._build_payload(
            messages=messages,
            tools=tools,
            temperature=temperature,
            max_tokens=max_tokens,
            **kwargs,
        )
        payload["stream"] = True
        resolved_model = str(payload.get("model") or self.model)
        req_headers = (
            {"anthropic-beta": _PROMPT_CACHING_BETA_HEADER}
            if _payload_has_cache_control(payload)
            else None
        )

        input_tokens = 0
        output_tokens = 0
        cache_read_tokens = 0
        cache_creation_tokens = 0
        finish_reason: str | None = None
        yielded_any = False
        yielded_final = False

        for attempt in range(self.max_retries):
            try:
                async with self.client.stream(
                    "POST",
                    "/v1/messages",
                    json=payload,
                    headers=req_headers,
                ) as response:
                    if response.status_code == 429:
                        retry_after = self._parse_retry_after(response, attempt)
                        if attempt < self.max_retries - 1:
                            await asyncio.sleep(retry_after)
                            continue
                        raise RateLimitError(
                            f"Rate limit exceeded. Retry after {retry_after}s",
                            retry_after_seconds=retry_after,
                        )

                    if response.status_code >= 400:
                        error_bytes = await response.aread()
                        raw_err = error_bytes.decode("utf-8", errors="replace")
                        safe_error = self._secret_detector.redact(raw_err)
                        raise ModelError(f"Anthropic API error: {safe_error}")

                    current_event: str | None = None
                    async for raw_line in response.aiter_lines():
                        line = raw_line.strip()
                        if not line or line.startswith(":"):
                            continue

                        if line.startswith("event: "):
                            current_event = line[7:].strip()
                            continue

                        if not line.startswith("data: "):
                            continue

                        try:
                            data: dict[str, Any] = json.loads(line[6:])
                        except json.JSONDecodeError:
                            logger.warning("Skipping malformed Anthropic SSE JSON payload")
                            continue

                        event_type = current_event or str(data.get("type", ""))

                        if event_type == "message_start":
                            msg_usage = data.get("message", {}).get("usage", {})
                            if isinstance(msg_usage, dict):
                                if "input_tokens" in msg_usage:
                                    input_tokens = int(msg_usage["input_tokens"])
                                if "cache_read_input_tokens" in msg_usage:
                                    cache_read_tokens = int(msg_usage["cache_read_input_tokens"])
                                if "cache_creation_input_tokens" in msg_usage:
                                    cache_creation_tokens = int(
                                        msg_usage["cache_creation_input_tokens"]
                                    )

                        elif event_type == "content_block_delta":
                            delta_data = data.get("delta", {})
                            if delta_data.get("type") == "text_delta":
                                content_delta = str(delta_data.get("text", ""))
                                if content_delta:
                                    yielded_any = True
                                    yield ModelChunk(
                                        delta=content_delta,
                                        finish_reason=None,
                                        usage=None,
                                    )

                        elif event_type == "message_delta":
                            delta_data = data.get("delta", {})
                            stop_reason = delta_data.get("stop_reason")
                            if stop_reason is not None:
                                finish_reason = _FINISH_REASON_MAP.get(
                                    stop_reason, str(stop_reason)
                                )

                            usage_data = data.get("usage", {})
                            if isinstance(usage_data, dict):
                                if "input_tokens" in usage_data:
                                    input_tokens = int(usage_data["input_tokens"])
                                if "output_tokens" in usage_data:
                                    output_tokens = int(usage_data["output_tokens"])

                        elif event_type == "error":
                            err = data.get("error", {})
                            err_msg = (
                                err.get("message", str(err)) if isinstance(err, dict) else str(err)
                            )
                            safe_err = self._secret_detector.redact(err_msg)
                            raise ModelError(f"Anthropic stream error: {safe_err}")

                        elif event_type == "message_stop":
                            yielded_any = True
                            yielded_final = True
                            accumulated_usage = ModelUsage(
                                prompt_tokens=input_tokens,
                                completion_tokens=output_tokens,
                                total_tokens=(
                                    input_tokens
                                    + output_tokens
                                    + cache_read_tokens
                                    + cache_creation_tokens
                                ),
                                cache_read_tokens=cache_read_tokens,
                                cache_creation_tokens=cache_creation_tokens,
                            )
                            self._record_cache_usage(accumulated_usage, resolved_model)
                            yield ModelChunk(
                                delta="",
                                finish_reason=finish_reason or "stop",
                                usage=accumulated_usage,
                            )
                            break

                if not yielded_final and (yielded_any or finish_reason is not None):
                    fallback_usage = ModelUsage(
                        prompt_tokens=input_tokens,
                        completion_tokens=output_tokens,
                        total_tokens=(
                            input_tokens
                            + output_tokens
                            + cache_read_tokens
                            + cache_creation_tokens
                        ),
                        cache_read_tokens=cache_read_tokens,
                        cache_creation_tokens=cache_creation_tokens,
                    )
                    self._record_cache_usage(fallback_usage, resolved_model)
                    yield ModelChunk(
                        delta="",
                        finish_reason=finish_reason or "stop",
                        usage=fallback_usage,
                    )
                return

            except httpx.RequestError as exc:
                if not yielded_any and attempt < self.max_retries - 1:
                    backoff = min(16.0, (2**attempt) + random.uniform(0.0, 0.25))
                    await asyncio.sleep(backoff)
                    continue
                raise NetworkError(f"Stream connection failed: {exc}") from exc

    def _parse_response(self, data: dict[str, Any]) -> ModelResponse:
        """Parse Anthropic ``/v1/messages`` JSON response into :class:`ModelResponse`."""
        content_blocks = data.get("content", [])
        text_content = ""
        tool_calls: list[ToolCall] = []

        for block in content_blocks:
            block_type = block.get("type")
            if block_type == "text":
                text_content += str(block.get("text", ""))
            elif block_type == "tool_use":
                tool_calls.append(
                    ToolCall(
                        id=str(block.get("id", "")),
                        name=str(block.get("name", "")),
                        arguments=block.get("input", {}),
                    )
                )

        stop_reason = data.get("stop_reason")
        finish_reason = _FINISH_REASON_MAP.get(stop_reason, stop_reason)

        usage_data = data.get("usage", {})
        input_tokens = int(usage_data.get("input_tokens", 0))
        output_tokens = int(usage_data.get("output_tokens", 0))
        cache_read_tokens = int(usage_data.get("cache_read_input_tokens", 0))
        cache_creation_tokens = int(usage_data.get("cache_creation_input_tokens", 0))
        usage = ModelUsage(
            prompt_tokens=input_tokens,
            completion_tokens=output_tokens,
            total_tokens=(
                input_tokens + output_tokens + cache_read_tokens + cache_creation_tokens
            ),
            cache_read_tokens=cache_read_tokens,
            cache_creation_tokens=cache_creation_tokens,
        )

        sanitized_content = self._secret_detector.redact(text_content)
        resolved_model = str(data.get("model", self.model))
        self._record_cache_usage(usage, resolved_model)
        cost_usd = self.calculate_cost(usage, resolved_model)
        logger.debug(
            "Anthropic invocation complete: model=%s input=%d output=%d "
            "cache_read=%d cache_create=%d cost_usd=%.6f",
            resolved_model,
            input_tokens,
            output_tokens,
            cache_read_tokens,
            cache_creation_tokens,
            cost_usd,
        )

        return ModelResponse(
            content=sanitized_content,
            finish_reason=finish_reason,
            usage=usage,
            tool_calls=tool_calls if tool_calls else None,
            model=resolved_model,
        )

    def _convert_tools(self, tools: list[Tool | dict[str, Any]]) -> list[dict[str, Any]]:
        """Convert ``Tool`` dataclasses or OpenAI/Anthropic dicts to Anthropic schema."""
        anthropic_tools: list[dict[str, Any]] = []
        for tool in tools:
            if isinstance(tool, Tool):
                anthropic_tools.append(
                    {
                        "name": tool.name,
                        "description": tool.description,
                        "input_schema": tool.parameters,
                    }
                )
            elif isinstance(tool, dict):
                if tool.get("type") == "function" and "function" in tool:
                    func = tool["function"]
                    anthropic_tools.append(
                        {
                            "name": func["name"],
                            "description": func.get("description", ""),
                            "input_schema": func.get("parameters", {}),
                        }
                    )
                elif "name" in tool and "input_schema" in tool:
                    anthropic_tools.append(tool)
                elif "name" in tool and "parameters" in tool:
                    anthropic_tools.append(
                        {
                            "name": tool["name"],
                            "description": tool.get("description", ""),
                            "input_schema": tool.get("parameters", {}),
                        }
                    )
        return anthropic_tools

    def calculate_cost(self, usage: ModelUsage, model: str | None = None) -> float:
        """Calculate USD cost accounting for Anthropic prompt caching (90% read discount)."""
        resolved_model = model or self.model
        pricing = self.PRICING.get(resolved_model, self.PRICING["claude-3-5-sonnet-20241022"])

        input_cost = (usage.prompt_tokens / 1_000_000) * pricing["input"]
        cache_read_cost = (usage.cache_read_tokens / 1_000_000) * (pricing["input"] * 0.10)
        cache_create_cost = (usage.cache_creation_tokens / 1_000_000) * (pricing["input"] * 1.25)
        output_cost = (usage.completion_tokens / 1_000_000) * pricing["output"]
        return input_cost + cache_read_cost + cache_create_cost + output_cost

    async def close(self) -> None:
        """Close the underlying async HTTP client."""
        await self.client.aclose()


AnthropicModelAdapter = AnthropicAdapter

__all__ = [
    "AnthropicAdapter",
    "AnthropicCacheStats",
    "AnthropicModelAdapter",
    "ModelAdapter",
    "ModelChunk",
    "ModelError",
    "ModelResponse",
    "ModelUsage",
    "NetworkError",
    "RateLimitError",
]
