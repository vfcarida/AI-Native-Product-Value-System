"""
AWS Bedrock private cloud model adapter (v3.1.0 — Internal Engineering Platform).

Uses Amazon Bedrock's unified ``converse`` / ``converse_stream`` API via ``boto3``
(lazy-imported so slim ASGI containers without boto3 boot cleanly):
- Native AWS IAM / EKS IRSA authentication (no static API keys required)
- Private VPC endpoint support (``endpoint_url`` / ``BEDROCK_ENDPOINT_URL``)
- Native Bedrock Prompt Caching (``cachePoint``) with 90% cache-read discount
- Native Tool Use / Structured Output support
- Exponential backoff retry on ``ThrottlingException`` / ``ServiceUnavailableException``
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
from collections.abc import AsyncIterator
from typing import Any

from product_value_system.adapters.model_adapter import (
    Message,
    ModelChunk,
    ModelError,
    ModelResponse,
    NetworkError,
    RateLimitError,
    Role,
    Tool,
    ToolCall,
    Usage,
)

logger = logging.getLogger(__name__)


class BedrockAdapter:
    """
    Model adapter for Amazon Bedrock private-cloud foundation models.

    Supports Anthropic Claude, Amazon Nova, and Meta Llama models over AWS
    Bedrock Converse API with VPC PrivateLink and IRSA authentication.
    """

    DEFAULT_MODEL = "anthropic.claude-3-5-sonnet-20241022-v2:0"

    # USD per 1M tokens (AWS Bedrock On-Demand reference pricing)
    PRICING: dict[str, dict[str, float]] = {
        "anthropic.claude-opus-4-20250514-v1:0": {"input": 15.00, "output": 75.00},
        "anthropic.claude-3-7-sonnet-20250219-v1:0": {"input": 3.00, "output": 15.00},
        "anthropic.claude-3-5-sonnet-20241022-v2:0": {"input": 3.00, "output": 15.00},
        "anthropic.claude-3-5-haiku-20241022-v1:0": {"input": 0.80, "output": 4.00},
        "amazon.nova-pro-v1:0": {"input": 0.80, "output": 3.20},
        "amazon.nova-lite-v1:0": {"input": 0.06, "output": 0.24},
        "amazon.nova-micro-v1:0": {"input": 0.035, "output": 0.14},
        "meta.llama3-3-70b-instruct-v1:0": {"input": 0.72, "output": 0.72},
    }

    provider = "bedrock"
    FLAG_MODEL_KEY = "enable_claude_opus"
    FLAG_MODEL_OVERRIDE = "anthropic.claude-opus-4-20250514-v1:0"

    def __init__(
        self,
        *,
        model: str | None = None,
        region_name: str | None = None,
        endpoint_url: str | None = None,
        profile_name: str | None = None,
        max_retries: int = 3,
        client: Any | None = None,
        feature_flag_client: Any | None = None,
        prompt_variant_prefixes: dict[str, str] | None = None,
    ) -> None:
        self.default_model = (
            model
            or os.environ.get("BEDROCK_DEFAULT_MODEL")
            or self.DEFAULT_MODEL
        )
        self.region_name = (
            region_name
            or os.environ.get("AWS_REGION")
            or os.environ.get("AWS_DEFAULT_REGION")
            or "us-east-1"
        )
        self.endpoint_url = (
            endpoint_url
            or os.environ.get("BEDROCK_ENDPOINT_URL")
            or None
        )
        self.profile_name = profile_name or os.environ.get("AWS_PROFILE") or None
        self.max_retries = max(1, int(max_retries))
        self._client: Any | None = client
        self.feature_flag_client = feature_flag_client
        self.prompt_variant_prefixes = prompt_variant_prefixes

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        try:
            import boto3
        except ImportError as exc:
            raise ImportError(
                "boto3 is required for AWS Bedrock support. "
                "Install via `pip install 'product-value-system[bedrock]'`."
            ) from exc

        session_kwargs: dict[str, Any] = {"region_name": self.region_name}
        if self.profile_name:
            session_kwargs["profile_name"] = self.profile_name
        session = boto3.Session(**session_kwargs)
        client_kwargs: dict[str, Any] = {}
        if self.endpoint_url:
            client_kwargs["endpoint_url"] = self.endpoint_url
        self._client = session.client("bedrock-runtime", **client_kwargs)
        return self._client

    @staticmethod
    def _normalize_messages(
        messages: list[Any],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Convert PVS messages into Bedrock Converse ``(system_blocks, converse_messages)``."""
        system_blocks: list[dict[str, Any]] = []
        converse_msgs: list[dict[str, Any]] = []

        for item in messages:
            if isinstance(item, Message):
                role_str = item.role.value
                content = item.content
                cache_control = item.cache_control
                name = item.name
            elif isinstance(item, dict):
                raw_role = item.get("role", "user")
                role_str = raw_role.value if isinstance(raw_role, Role) else str(raw_role)
                content = str(item.get("content", ""))
                cache_control = bool(item.get("cache_control", False))
                name = item.get("name")
            else:
                role_str = "user"
                content = str(item)
                cache_control = False
                name = None

            if role_str == "system":
                system_blocks.append({"text": content})
                if cache_control:
                    system_blocks.append({"cachePoint": {"type": "default"}})
            elif role_str == "tool":
                tool_use_id = str(name or "tool-result")
                converse_msgs.append(
                    {
                        "role": "user",
                        "content": [
                            {
                                "toolResult": {
                                    "toolUseId": tool_use_id,
                                    "content": [{"text": content}],
                                }
                            }
                        ],
                    }
                )
            else:
                mapped_role = "assistant" if role_str == "assistant" else "user"
                blocks: list[dict[str, Any]] = [{"text": content}]
                if cache_control:
                    blocks.append({"cachePoint": {"type": "default"}})
                converse_msgs.append({"role": mapped_role, "content": blocks})

        return system_blocks, converse_msgs

    @staticmethod
    def _format_tools(tools: list[Any] | None) -> dict[str, Any] | None:
        if not tools:
            return None
        tool_specs: list[dict[str, Any]] = []
        for tool in tools:
            if isinstance(tool, Tool):
                name, desc, params = tool.name, tool.description, tool.parameters
            elif isinstance(tool, dict):
                name = str(tool["name"])
                desc = str(tool.get("description", ""))
                params = dict(tool.get("parameters") or {"type": "object", "properties": {}})
            else:
                continue
            tool_specs.append(
                {
                    "toolSpec": {
                        "name": name,
                        "description": desc,
                        "inputSchema": {"json": params},
                    }
                }
            )
        return {"tools": tool_specs} if tool_specs else None

    @staticmethod
    def _classify_error(exc: Exception) -> Exception:
        resp = getattr(exc, "response", None)
        code = ""
        if isinstance(resp, dict):
            code = str((resp.get("Error") or {}).get("Code") or "")
        if code in {"ThrottlingException", "TooManyRequestsException"}:
            return RateLimitError(f"Bedrock throttled request ({code}): {exc}")
        if code in {
            "ServiceUnavailableException",
            "InternalServerException",
            "ModelTimeoutException",
        }:
            return NetworkError(f"Bedrock transient service error ({code}): {exc}")
        if isinstance(exc, (TimeoutError, ConnectionError)):
            return NetworkError(f"Bedrock network error: {exc}")
        return ModelError(f"Bedrock invocation failed ({code or type(exc).__name__}): {exc}")

    async def _invoke_converse_with_retry(
        self, req: dict[str, Any], max_attempts: int
    ) -> dict[str, Any]:
        client = self._get_client()
        last_err: Exception | None = None
        for attempt in range(max_attempts):
            try:
                raw_resp: dict[str, Any] = await asyncio.to_thread(client.converse, **req)
                return raw_resp
            except Exception as exc:
                classified = self._classify_error(exc)
                last_err = classified
                if isinstance(classified, (RateLimitError, NetworkError)) and (
                    attempt + 1 < max_attempts
                ):
                    backoff = (0.25 * (2**attempt)) + random.uniform(0.0, 0.1)
                    await asyncio.sleep(backoff)
                    continue
                raise classified from exc
        raise last_err or ModelError("Bedrock returned empty response")

    @staticmethod
    def _parse_converse_response(raw_resp: dict[str, Any], model_id: str) -> ModelResponse:
        output_msg = ((raw_resp.get("output") or {}).get("message")) or {}
        text_parts: list[str] = []
        tool_calls: list[ToolCall] = []
        for block in output_msg.get("content") or []:
            if "text" in block:
                text_parts.append(str(block["text"]))
            elif "toolUse" in block:
                tu = block["toolUse"]
                tool_calls.append(
                    ToolCall(
                        id=str(tu.get("toolUseId", "")),
                        name=str(tu.get("name", "")),
                        arguments=tu.get("input") if tu.get("input") is not None else {},
                    )
                )

        usage_raw = raw_resp.get("usage") or {}
        in_tok = int(usage_raw.get("inputTokens", 0))
        out_tok = int(usage_raw.get("outputTokens", 0))
        usage = Usage(
            input_tokens=in_tok,
            output_tokens=out_tok,
            total_tokens=int(usage_raw.get("totalTokens", in_tok + out_tok)),
            cache_read_tokens=int(usage_raw.get("cacheReadInputTokens", 0)),
            cache_creation_tokens=int(usage_raw.get("cacheWriteInputTokens", 0)),
        )
        return ModelResponse(
            content="\n".join(text_parts),
            tool_calls=tool_calls,
            usage=usage,
            model=model_id,
            finish_reason=str(raw_resp.get("stopReason") or "end_turn"),
        )

    async def complete(
        self,
        messages: list[Any],
        tools: list[Any] | None = None,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> ModelResponse:
        """Execute complete for ``BedrockAdapter``.

        Args:
            messages: Input value for messages.
            tools: Input value for tools.
            temperature: Input value for temperature.
            max_tokens: Input value for max tokens.
            kwargs: Input value for kwargs.

        Returns:
            ModelResponse: Computed result of ``complete``.
        """
        from product_value_system.feature_flags.client import resolve_adapter_flags

        explicit_model = kwargs.pop("model", None)
        flag_res = resolve_adapter_flags(
            self.feature_flag_client,
            default_model=self.default_model,
            explicit_model=str(explicit_model) if explicit_model else None,
            messages=list(messages),
            model_flag_key=self.FLAG_MODEL_KEY,
            flag_model_override=self.FLAG_MODEL_OVERRIDE,
            kwargs=kwargs,
            prompt_variant_prefixes=self.prompt_variant_prefixes,
        )
        model_id = flag_res.model
        max_attempts = self.max_retries if flag_res.enable_retry_logic else 1
        system_blocks, converse_msgs = self._normalize_messages(flag_res.messages)
        inference_cfg: dict[str, Any] = {"temperature": float(temperature)}
        if max_tokens is not None:
            inference_cfg["maxTokens"] = int(max_tokens)

        req: dict[str, Any] = {
            "modelId": model_id,
            "messages": converse_msgs,
            "inferenceConfig": inference_cfg,
        }
        if system_blocks:
            req["system"] = system_blocks
        tool_cfg = self._format_tools(tools)
        if tool_cfg is not None:
            req["toolConfig"] = tool_cfg

        raw_resp = await self._invoke_converse_with_retry(req, max_attempts)
        return self._parse_converse_response(raw_resp, model_id)

    async def invoke(
        self,
        messages: list[Any],
        tools: list[Any] | None = None,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> ModelResponse:
        """Alias for ``complete()`` matching other PVS model adapters."""
        return await self.complete(
            messages,
            tools=tools,
            temperature=temperature,
            max_tokens=max_tokens,
            **kwargs,
        )

    async def stream(
        self,
        messages: list[Any],
        tools: list[Any] | None = None,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ModelChunk]:
        """Execute stream for ``BedrockAdapter``.

        Args:
            messages: Input value for messages.
            tools: Input value for tools.
            temperature: Input value for temperature.
            max_tokens: Input value for max tokens.
            kwargs: Input value for kwargs.

        Returns:
            AsyncIterator[ModelChunk]: Computed result of ``stream``.
        """
        model_id = str(kwargs.pop("model", None) or self.default_model)
        system_blocks, converse_msgs = self._normalize_messages(messages)
        inference_cfg: dict[str, Any] = {"temperature": float(temperature)}
        if max_tokens is not None:
            inference_cfg["maxTokens"] = int(max_tokens)

        req: dict[str, Any] = {
            "modelId": model_id,
            "messages": converse_msgs,
            "inferenceConfig": inference_cfg,
        }
        if system_blocks:
            req["system"] = system_blocks
        tool_cfg = self._format_tools(tools)
        if tool_cfg is not None:
            req["toolConfig"] = tool_cfg

        client = self._get_client()
        try:
            resp = await asyncio.to_thread(client.converse_stream, **req)
        except Exception as exc:
            raise self._classify_error(exc) from exc

        for event in resp.get("stream") or ():
            if "contentBlockDelta" in event:
                delta = event["contentBlockDelta"].get("delta") or {}
                if "text" in delta:
                    yield ModelChunk(delta=str(delta["text"]))
            elif "messageStop" in event:
                yield ModelChunk(
                    delta="",
                    finish_reason=str(event["messageStop"].get("stopReason") or "end_turn"),
                )

    def calculate_cost(self, usage: Usage, model: str | None = None) -> float:
        """Calculate Bedrock USD cost accounting for 90% prompt cache-read discount."""
        model_id = model or self.default_model
        rates = self.PRICING.get(model_id)
        if rates is None:
            # Prefix match for cross-region inference profiles (e.g., us.anthropic.claude-...)
            for known_id, known_rates in self.PRICING.items():
                if known_id in model_id:
                    rates = known_rates
                    break
        if rates is None:
            rates = {"input": 3.00, "output": 15.00}

        input_cost = (usage.input_tokens / 1_000_000.0) * rates["input"]
        cache_read_cost = (usage.cache_read_tokens / 1_000_000.0) * rates["input"] * 0.10
        cache_write_cost = (usage.cache_creation_tokens / 1_000_000.0) * rates["input"] * 1.25
        output_cost = (usage.output_tokens / 1_000_000.0) * rates["output"]
        return round(input_cost + cache_read_cost + cache_write_cost + output_cost, 8)

    def __repr__(self) -> str:
        endpoint = json.dumps(self.endpoint_url) if self.endpoint_url else "default"
        return (
            f"BedrockAdapter(model={self.default_model!r}, region={self.region_name!r}, "
            f"endpoint={endpoint})"
        )


BedrockModelAdapter = BedrockAdapter
