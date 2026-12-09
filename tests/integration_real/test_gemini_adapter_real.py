"""Real integration & VCR.py HTTP replay tests for GeminiModelAdapter & GeminiEmbeddingAdapter."""

from __future__ import annotations

import asyncio
import json
import time

import pytest

from product_value_system.adapters.embedding_adapter import GeminiEmbeddingAdapter
from product_value_system.adapters.gemini_adapter import GeminiAdapter
from product_value_system.adapters.model_adapter import (
    ModelError,
    NetworkError,
    RateLimitError,
)
from tests.fixtures.sample_prompts import (
    EMBEDDING_BATCH_TEXTS,
    EMBEDDING_SAMPLE_TEXT,
    ROI_TOOL,
    SAFETY_PROBE_MESSAGES,
    SIMPLE_ECHO_MESSAGES,
    STREAM_COUNT_MESSAGES,
    SYSTEM_AND_USER_MESSAGES,
    TOOL_CALL_MESSAGES,
)
from tests.integration_real.conftest import RealIntegrationCostTracker
from tests.integration_real.vcr_transport import (
    DEFAULT_CASSETTE_DIR,
    TimeoutInjectingTransport,
    VCRCassetteTransport,
    get_record_mode,
    resolve_provider_api_key,
)

pytestmark = [pytest.mark.integration_real, pytest.mark.gemini]


def _make_gemini(
    cassette_name: str,
    *,
    model: str = "gemini-1.5-flash",
    max_retries: int = 1,
    repeat_last: bool = False,
) -> tuple[GeminiAdapter, VCRCassetteTransport]:
    path = DEFAULT_CASSETTE_DIR / cassette_name
    mode = get_record_mode("none")
    try:
        api_key = resolve_provider_api_key("gemini", mode=mode, cassette_exists=path.is_file())
    except LookupError as exc:
        pytest.skip(str(exc))
    transport = VCRCassetteTransport(path, record_mode=mode, repeat_last=repeat_last)
    adapter = GeminiAdapter(
        api_key=api_key,
        model=model,
        timeout=30.0,
        max_retries=max_retries,
        transport=transport,
    )
    return adapter, transport


async def test_gemini_generate_success(cost_tracker: RealIntegrationCostTracker) -> None:
    """Validate Gemini :generateContent round-trip and header-only API key transmission."""
    adapter, transport = _make_gemini("gemini_generate_success.yaml")
    try:
        t0 = time.perf_counter()
        response = await adapter.invoke(SIMPLE_ECHO_MESSAGES, temperature=0.0)
        assert "test passed" in response.content.lower()
        assert response.finish_reason == "stop"
        assert response.usage is not None and response.usage.total_tokens == 16
        assert (time.perf_counter() - t0) < 5.0
        req = transport.recorded_requests[0]
        assert "x-goog-api-key" in req["headers"]
        assert "key=" not in req["query"]
        if transport.is_live_recording:
            cost_tracker.track(adapter.calculate_cost(response.usage))
    finally:
        await adapter.close()


async def test_gemini_stream_success() -> None:
    """Validate Gemini :streamGenerateContent?alt=sse chunk assembly and usage metadata."""
    adapter, transport = _make_gemini("gemini_stream_success.yaml")
    try:
        chunks = [c async for c in adapter.stream(STREAM_COUNT_MESSAGES, temperature=0.0)]
        full = "".join(c.delta for c in chunks)
        assert len(chunks) > 1
        assert "1" in full and "2" in full and "3" in full
        assert chunks[-1].finish_reason == "stop"
        assert chunks[-1].usage is not None and chunks[-1].usage.total_tokens == 18
        assert "alt=sse" in transport.recorded_requests[0]["query"]
    finally:
        await adapter.close()


async def test_gemini_stream_early_termination() -> None:
    """Verify early exit from Gemini async stream yields cleanly."""
    adapter, _ = _make_gemini("gemini_stream_success.yaml")
    try:
        first = None
        async for chunk in adapter.stream(STREAM_COUNT_MESSAGES):
            first = chunk.delta
            break
        assert first is not None and first.strip() == "1"
    finally:
        await adapter.close()


async def test_gemini_embed_success() -> None:
    """Validate 768-dimensional dense embedding via GeminiEmbeddingAdapter."""
    path = DEFAULT_CASSETTE_DIR / "gemini_embed_success.yaml"
    mode = get_record_mode("none")
    try:
        api_key = resolve_provider_api_key("gemini", mode=mode, cassette_exists=path.is_file())
    except LookupError as exc:
        pytest.skip(str(exc))
    transport = VCRCassetteTransport(path, record_mode=mode)
    embedder = GeminiEmbeddingAdapter(
        api_key=api_key, model="text-embedding-004", transport=transport
    )
    try:
        vector = await embedder.embed(EMBEDDING_SAMPLE_TEXT)
        assert len(vector) == 768
        assert all(isinstance(v, float) for v in vector)
        assert "x-goog-api-key" in transport.recorded_requests[0]["headers"]
    finally:
        await embedder.close()


async def test_gemini_embed_batch_success() -> None:
    """Validate Gemini :batchEmbedContents returns aligned vectors."""
    path = DEFAULT_CASSETTE_DIR / "gemini_embed_batch_success.yaml"
    mode = get_record_mode("none")
    try:
        api_key = resolve_provider_api_key("gemini", mode=mode, cassette_exists=path.is_file())
    except LookupError as exc:
        pytest.skip(str(exc))
    transport = VCRCassetteTransport(path, record_mode=mode)
    embedder = GeminiEmbeddingAdapter(
        api_key=api_key, model="text-embedding-004", transport=transport
    )
    try:
        vectors = await embedder.embed_batch(EMBEDDING_BATCH_TEXTS)
        assert len(vectors) == 2
        assert len(vectors[0]) == 768 and len(vectors[1]) == 768
        assert vectors[0] != vectors[1]
    finally:
        await embedder.close()


async def test_gemini_system_instruction_and_cache_tokens() -> None:
    """Verify system messages map to systemInstruction and cachedContentTokenCount parses."""
    adapter, transport = _make_gemini("gemini_generate_system.yaml")
    try:
        response = await adapter.invoke(SYSTEM_AND_USER_MESSAGES, temperature=0.0)
        assert "feature a" in response.content.lower()
        sent = json.loads(transport.recorded_requests[0]["body"])
        assert "systemInstruction" in sent
        assert response.usage is not None and response.usage.cache_read_tokens == 16
        assert adapter.calculate_cost(response.usage) > 0.0
    finally:
        await adapter.close()


async def test_gemini_max_tokens_maps_to_length() -> None:
    """Verify maxOutputTokens forwarding and MAX_TOKENS -> length normalization."""
    adapter, transport = _make_gemini("gemini_generate_max_tokens.yaml")
    try:
        response = await adapter.invoke([{"role": "user", "content": "Explain ROI"}], max_tokens=8)
        sent = json.loads(transport.recorded_requests[0]["body"])
        assert sent["generationConfig"]["maxOutputTokens"] == 8
        assert response.finish_reason == "length"
    finally:
        await adapter.close()


async def test_gemini_temperature_forwarding() -> None:
    """Verify generationConfig.temperature propagation."""
    adapter, transport = _make_gemini("gemini_generate_temperature.yaml")
    try:
        response = await adapter.invoke([{"role": "user", "content": "Say test"}], temperature=0.0)
        sent = json.loads(transport.recorded_requests[0]["body"])
        assert sent["generationConfig"]["temperature"] == 0.0
        assert "test" in response.content.lower()
    finally:
        await adapter.close()


async def test_gemini_tool_calling() -> None:
    """Verify functionDeclarations upload and functionCall -> ToolCall decoding."""
    adapter, transport = _make_gemini("gemini_generate_tool_call.yaml")
    try:
        response = await adapter.invoke(TOOL_CALL_MESSAGES, tools=[ROI_TOOL], temperature=0.0)
        assert response.finish_reason == "tool_calls"
        assert response.tool_calls is not None and len(response.tool_calls) == 1
        assert response.tool_calls[0].name == "calculate_roi"
        sent = json.loads(transport.recorded_requests[0]["body"])
        decls = sent["tools"][0]["functionDeclarations"]
        assert decls[0]["name"] == "calculate_roi"
    finally:
        await adapter.close()


async def test_gemini_safety_filter_mapping() -> None:
    """Verify Gemini SAFETY finishReason translates to unified content_filter."""
    adapter, _ = _make_gemini("gemini_safety_filter.yaml")
    try:
        response = await adapter.invoke(SAFETY_PROBE_MESSAGES, temperature=0.0)
        assert response.finish_reason == "content_filter"
        assert response.content == ""
    finally:
        await adapter.close()


@pytest.mark.error
async def test_gemini_rate_limit_and_recovery() -> None:
    """Verify RESOURCE_EXHAUSTED HTTP 429 raises RateLimitError and recovers on retry."""
    fail_adapter, _ = _make_gemini("gemini_rate_limit_error.yaml", max_retries=1)
    try:
        with pytest.raises(RateLimitError):
            await fail_adapter.invoke(SIMPLE_ECHO_MESSAGES)
    finally:
        await fail_adapter.close()

    ok_adapter, transport = _make_gemini("gemini_rate_limit_recovery.yaml", max_retries=2)
    try:
        response = await ok_adapter.invoke(SIMPLE_ECHO_MESSAGES)
        assert response.content == "recovered"
        assert len(transport.recorded_requests) == 2
    finally:
        await ok_adapter.close()


@pytest.mark.error
async def test_gemini_timeout_handling() -> None:
    """Verify read timeout translates to NetworkError."""
    adapter = GeminiAdapter(
        api_key="replay-gemini-placeholder-key",
        model="gemini-1.5-flash",
        timeout=0.01,
        max_retries=1,
        transport=TimeoutInjectingTransport(delay_sec=0.05),
    )
    try:
        with pytest.raises(NetworkError, match="timed out"):
            await adapter.invoke(SIMPLE_ECHO_MESSAGES)
    finally:
        await adapter.close()


@pytest.mark.error
async def test_gemini_invalid_model_error() -> None:
    """Verify HTTP 404 model not found raises ModelError."""
    adapter, _ = _make_gemini("gemini_invalid_model_error.yaml", model="gemini-999-nonexistent")
    try:
        with pytest.raises(ModelError, match="404|not found"):
            await adapter.invoke(SIMPLE_ECHO_MESSAGES)
    finally:
        await adapter.close()


@pytest.mark.error
async def test_gemini_auth_and_malformed_request_errors() -> None:
    """Verify HTTP 403 PERMISSION_DENIED and HTTP 400 INVALID_ARGUMENT map to ModelError."""
    auth_adapter, _ = _make_gemini("gemini_auth_error.yaml")
    try:
        with pytest.raises(ModelError, match="403|PERMISSION_DENIED"):
            await auth_adapter.invoke(SIMPLE_ECHO_MESSAGES)
    finally:
        await auth_adapter.close()

    bad_adapter, _ = _make_gemini("gemini_malformed_request_error.yaml")
    try:
        with pytest.raises(ModelError, match="400|INVALID_ARGUMENT"):
            await bad_adapter.invoke([])
    finally:
        await bad_adapter.close()


async def test_gemini_concurrent_requests() -> None:
    """Verify concurrent async Gemini calls complete deterministically."""
    adapter, transport = _make_gemini("gemini_generate_success.yaml", repeat_last=True)
    try:
        results = await asyncio.gather(*(adapter.invoke(SIMPLE_ECHO_MESSAGES) for _ in range(5)))
        assert len(results) == 5
        assert all("test passed" in r.content.lower() for r in results)
        assert len(transport.recorded_requests) == 5
    finally:
        await adapter.close()
