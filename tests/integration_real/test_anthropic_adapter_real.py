"""Real integration & VCR.py HTTP replay tests for AnthropicModelAdapter (W2-02)."""

from __future__ import annotations

import asyncio
import json
import time

import pytest

from product_value_system.adapters.anthropic_adapter import AnthropicAdapter
from product_value_system.adapters.model_adapter import (
    ModelError,
    NetworkError,
    RateLimitError,
)
from tests.fixtures.sample_prompts import (
    LARGE_SYSTEM_PROMPT,
    ROI_TOOL,
    SIMPLE_ECHO_MESSAGES,
    STREAM_COUNT_MESSAGES,
    SYSTEM_AND_USER_MESSAGES,
    TOOL_CALL_MESSAGES,
    VISION_OPENAI_STYLE_MESSAGES,
)
from tests.integration_real.conftest import RealIntegrationCostTracker
from tests.integration_real.vcr_transport import (
    DEFAULT_CASSETTE_DIR,
    TimeoutInjectingTransport,
    VCRCassetteTransport,
    get_record_mode,
    resolve_provider_api_key,
)

pytestmark = [pytest.mark.integration_real, pytest.mark.anthropic]


def _make_anthropic(
    cassette_name: str,
    *,
    model: str = "claude-3-5-haiku-20241022",
    max_retries: int = 1,
    repeat_last: bool = False,
    enable_caching: bool = True,
    strict_model_validation: bool = False,
) -> tuple[AnthropicAdapter, VCRCassetteTransport]:
    path = DEFAULT_CASSETTE_DIR / cassette_name
    mode = get_record_mode("none")
    try:
        api_key = resolve_provider_api_key("anthropic", mode=mode, cassette_exists=path.is_file())
    except LookupError as exc:
        pytest.skip(str(exc))
    transport = VCRCassetteTransport(path, record_mode=mode, repeat_last=repeat_last)
    adapter = AnthropicAdapter(
        api_key=api_key,
        model=model,
        timeout=30.0,
        max_retries=max_retries,
        transport=transport,
        enable_caching=enable_caching,
        strict_model_validation=strict_model_validation,
    )
    return adapter, transport


async def test_anthropic_invoke_success(cost_tracker: RealIntegrationCostTracker) -> None:
    """Validate Anthropic /v1/messages invoke() round-trip and required headers."""
    adapter, transport = _make_anthropic("anthropic_messages_success.yaml")
    async with adapter:
        t0 = time.perf_counter()
        response = await adapter.invoke(SIMPLE_ECHO_MESSAGES, temperature=0.0, max_tokens=64)
        assert "test passed" in response.content.lower()
        assert response.usage is not None and response.usage.input_tokens == 18
        assert (time.perf_counter() - t0) < 5.0
        headers = transport.recorded_requests[0]["headers"]
        assert headers["anthropic-version"] == "2023-06-01"
        assert "x-api-key" in headers
        if transport.is_live_recording:
            cost_tracker.track(adapter.calculate_cost(response.usage))


async def test_anthropic_chat_helper_returns_string() -> None:
    """Validate W1-03 chat() convenience wrapper returning plain response text."""
    adapter, _ = _make_anthropic("anthropic_messages_success.yaml")
    async with adapter:
        text = await adapter.chat(SIMPLE_ECHO_MESSAGES, temperature=0.0, max_tokens=64)
        assert isinstance(text, str)
        assert "test passed" in text.lower()


async def test_anthropic_stream_success() -> None:
    """Validate Anthropic SSE streaming across text_delta and message_delta frames."""
    adapter, transport = _make_anthropic("anthropic_stream_success.yaml")
    async with adapter:
        chunks = [c async for c in adapter.stream(STREAM_COUNT_MESSAGES, temperature=0.0)]
        full = "".join(c.delta for c in chunks)
        assert len(chunks) > 1
        assert "1" in full and "2" in full and "3" in full
        assert chunks[-1].usage is not None and chunks[-1].usage.output_tokens == 5
        sent = json.loads(transport.recorded_requests[0]["body"])
        assert sent["stream"] is True


async def test_anthropic_stream_early_termination() -> None:
    """Verify early exit from Anthropic async stream generator yields cleanly."""
    adapter, _ = _make_anthropic("anthropic_stream_success.yaml")
    async with adapter:
        first_chunk: str | None = None
        async for chunk in adapter.stream(STREAM_COUNT_MESSAGES):
            first_chunk = chunk.delta
            break
        assert first_chunk is not None and first_chunk.strip() == "1"


async def test_anthropic_embed_raises_not_implemented() -> None:
    """Verify embed() contract explicitly raises NotImplementedError."""
    adapter, _ = _make_anthropic("anthropic_messages_success.yaml")
    async with adapter:
        with pytest.raises(NotImplementedError, match="embeddings"):
            await adapter.embed("Hello world")


async def test_anthropic_system_prompt_extracted_top_level() -> None:
    """Verify system messages are hoisted to Anthropic's top-level system field."""
    adapter, transport = _make_anthropic("anthropic_messages_system.yaml")
    async with adapter:
        response = await adapter.invoke(SYSTEM_AND_USER_MESSAGES, temperature=0.0)
        assert "feature a" in response.content.lower()
        sent = json.loads(transport.recorded_requests[0]["body"])
        assert "system" in sent
        assert all(m["role"] != "system" for m in sent["messages"])


async def test_anthropic_max_tokens_forwarding() -> None:
    """Verify max_tokens forwarding and stop_reason mapping."""
    adapter, transport = _make_anthropic("anthropic_messages_max_tokens.yaml")
    async with adapter:
        response = await adapter.invoke([{"role": "user", "content": "Explain ROI"}], max_tokens=8)
        sent = json.loads(transport.recorded_requests[0]["body"])
        assert sent["max_tokens"] == 8
        assert response.usage is not None and response.usage.output_tokens == 8


async def test_anthropic_temperature_forwarding() -> None:
    """Verify temperature=0.0 parameter reaches /v1/messages payload."""
    adapter, transport = _make_anthropic("anthropic_messages_temperature.yaml")
    async with adapter:
        response = await adapter.invoke([{"role": "user", "content": "Say test"}], temperature=0.0)
        sent = json.loads(transport.recorded_requests[0]["body"])
        assert sent["temperature"] == 0.0
        assert "test" in response.content.lower()


async def test_anthropic_tool_use_round_trip() -> None:
    """Verify tool definition conversion and native tool_use block extraction."""
    adapter, transport = _make_anthropic("anthropic_messages_tool_use.yaml")
    async with adapter:
        response = await adapter.invoke(TOOL_CALL_MESSAGES, tools=[ROI_TOOL], temperature=0.0)
        assert response.tool_calls is not None and len(response.tool_calls) == 1
        assert response.tool_calls[0].name == "calculate_roi"
        sent = json.loads(transport.recorded_requests[0]["body"])
        assert sent["tools"][0]["name"] == "calculate_roi"
        assert "input_schema" in sent["tools"][0]


async def test_anthropic_extended_context_prompt_caching() -> None:
    """Verify automatic ephemeral cache_control injection and cache-hit stats accounting."""
    adapter, transport = _make_anthropic("anthropic_prompt_caching.yaml", enable_caching=True)
    messages = [
        {"role": "system", "content": LARGE_SYSTEM_PROMPT},
        {"role": "user", "content": "Evaluate Feature A."},
    ]
    async with adapter:
        r1 = await adapter.invoke(messages, temperature=0.0)
        r2 = await adapter.invoke(messages, temperature=0.0)
        assert "cache write" in r1.content.lower()
        assert "cache hit" in r2.content.lower()
        assert transport.recorded_requests[0]["headers"].get("anthropic-beta") == (
            "prompt-caching-2024-07-31"
        )
        assert adapter.cache_stats.cache_creation_tokens == 5200
        assert adapter.cache_stats.cache_read_tokens == 5200
        assert adapter.cache_stats.estimated_savings_usd > 0.0


@pytest.mark.error
async def test_anthropic_cache_control_http_400_fallback() -> None:
    """Verify graceful degradation strips cache_control on HTTP 400 and retries."""
    adapter, transport = _make_anthropic("anthropic_cache_fallback.yaml", enable_caching=True)
    messages = [
        {"role": "system", "content": LARGE_SYSTEM_PROMPT},
        {"role": "user", "content": "Evaluate Feature A."},
    ]
    async with adapter:
        response = await adapter.invoke(messages, temperature=0.0)
        assert "fallback" in response.content.lower()
        assert adapter.cache_stats.degraded_fallbacks == 1
        assert len(transport.recorded_requests) == 2
        second_body = json.loads(transport.recorded_requests[1]["body"])
        assert "cache_control" not in json.dumps(second_body)


async def test_anthropic_multimodal_vision_normalization() -> None:
    """Verify OpenAI-style base64 image_url converts to Anthropic native image block."""
    adapter, transport = _make_anthropic(
        "anthropic_vision_success.yaml", model="claude-3-5-sonnet-20241022"
    )
    async with adapter:
        response = await adapter.invoke(VISION_OPENAI_STYLE_MESSAGES, temperature=0.0)
        assert "png" in response.content.lower()
        sent = json.loads(transport.recorded_requests[0]["body"])
        blocks = sent["messages"][0]["content"]
        assert blocks[1]["type"] == "image"
        assert blocks[1]["source"]["type"] == "base64"
        assert blocks[1]["source"]["media_type"] == "image/png"


@pytest.mark.error
async def test_anthropic_rate_limit_and_recovery() -> None:
    """Verify HTTP 429 raises RateLimitError on exhaustion and recovers when retried."""
    fail_adapter, _ = _make_anthropic("anthropic_rate_limit_error.yaml", max_retries=1)
    async with fail_adapter:
        with pytest.raises(RateLimitError):
            await fail_adapter.invoke(SIMPLE_ECHO_MESSAGES)

    ok_adapter, transport = _make_anthropic("anthropic_rate_limit_recovery.yaml", max_retries=2)
    async with ok_adapter:
        response = await ok_adapter.invoke(SIMPLE_ECHO_MESSAGES)
        assert response.content == "recovered"
        assert len(transport.recorded_requests) == 2


@pytest.mark.error
async def test_anthropic_timeout_handling() -> None:
    """Verify read timeouts surface cleanly as NetworkError."""
    adapter = AnthropicAdapter(
        api_key="dummy-anthropic",
        model="claude-3-5-haiku-20241022",
        timeout=0.01,
        max_retries=1,
        transport=TimeoutInjectingTransport(delay_sec=0.05),
    )
    async with adapter:
        with pytest.raises(NetworkError, match="timed out"):
            await adapter.invoke(SIMPLE_ECHO_MESSAGES)


@pytest.mark.error
async def test_anthropic_invalid_model_auth_and_overloaded() -> None:
    """Verify HTTP 404, HTTP 401, HTTP 529, and empty-messages validation errors."""
    bad_model, _ = _make_anthropic(
        "anthropic_invalid_model_error.yaml", model="claude-999-nonexistent"
    )
    async with bad_model:
        with pytest.raises(ModelError, match="not found"):
            await bad_model.invoke(SIMPLE_ECHO_MESSAGES)

    bad_auth, _ = _make_anthropic("anthropic_auth_error.yaml")
    async with bad_auth:
        with pytest.raises(ModelError, match="x-api-key|authentication"):
            await bad_auth.invoke(SIMPLE_ECHO_MESSAGES)

    overloaded, _ = _make_anthropic("anthropic_overloaded_error.yaml", max_retries=1)
    async with overloaded:
        with pytest.raises(ModelError, match="Overloaded"):
            await overloaded.invoke(SIMPLE_ECHO_MESSAGES)

    with pytest.raises(ValueError, match="empty"):
        await bad_auth.invoke([])


async def test_anthropic_concurrent_requests() -> None:
    """Verify concurrent async invocations replay deterministically without cross-talk."""
    adapter, transport = _make_anthropic("anthropic_messages_success.yaml", repeat_last=True)
    async with adapter:
        results = await asyncio.gather(*(adapter.chat(SIMPLE_ECHO_MESSAGES) for _ in range(5)))
        assert len(results) == 5
        assert all("test passed" in text.lower() for text in results)
        assert len(transport.recorded_requests) == 5
