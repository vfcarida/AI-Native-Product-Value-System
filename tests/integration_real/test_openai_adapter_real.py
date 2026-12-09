"""Real integration & VCR.py HTTP replay tests for OpenAIModelAdapter & OpenAIEmbeddingAdapter."""

from __future__ import annotations

import asyncio
import json
import time

import pytest

from product_value_system.adapters.embedding_adapter import OpenAIEmbeddingAdapter
from product_value_system.adapters.model_adapter import (
    ModelError,
    NetworkError,
    RateLimitError,
)
from product_value_system.adapters.openai_adapter import OpenAIAdapter
from tests.fixtures.sample_prompts import (
    EMBEDDING_BATCH_TEXTS,
    EMBEDDING_SAMPLE_TEXT,
    ROI_RESPONSE_SCHEMA,
    ROI_TOOL,
    SIMPLE_ECHO_MESSAGES,
    STREAM_COUNT_MESSAGES,
    SYSTEM_AND_USER_MESSAGES,
    TOOL_CALL_MESSAGES,
)
from tests.integration_real.conftest import RealIntegrationCostTracker
from tests.integration_real.vcr_transport import (
    DEFAULT_CASSETTE_DIR,
    AsyncTokenBucketRateLimiter,
    TimeoutInjectingTransport,
    VCRCassetteTransport,
    call_with_rate_limit_retry,
    get_record_mode,
    resolve_provider_api_key,
)

pytestmark = [pytest.mark.integration_real, pytest.mark.openai]


def _make_openai(
    cassette_name: str,
    *,
    model: str = "gpt-3.5-turbo",
    max_retries: int = 1,
    repeat_last: bool = False,
    rate_limiter: AsyncTokenBucketRateLimiter | None = None,
) -> tuple[OpenAIAdapter, VCRCassetteTransport]:
    path = DEFAULT_CASSETTE_DIR / cassette_name
    mode = get_record_mode("none")
    try:
        api_key = resolve_provider_api_key("openai", mode=mode, cassette_exists=path.is_file())
    except LookupError as exc:
        pytest.skip(str(exc))
    transport = VCRCassetteTransport(
        path,
        record_mode=mode,
        repeat_last=repeat_last,
        rate_limiter=rate_limiter if mode != "none" else None,
    )
    adapter = OpenAIAdapter(
        api_key=api_key,
        model=model,
        timeout=30.0,
        max_retries=max_retries,
        transport=transport,
    )
    return adapter, transport


def _track_if_live(
    tracker: RealIntegrationCostTracker,
    transport: VCRCassetteTransport,
    adapter: OpenAIAdapter,
    usage: object,
) -> None:
    if transport.is_live_recording and usage is not None:
        tracker.track(adapter.calculate_cost(usage))  # type: ignore[arg-type]


async def test_openai_chat_success(cost_tracker: RealIntegrationCostTracker) -> None:
    """Validate basic OpenAI /v1/chat/completions round-trip and latency."""
    adapter, transport = _make_openai("openai_chat_success.yaml")
    try:
        t0 = time.perf_counter()
        response = await adapter.invoke(SIMPLE_ECHO_MESSAGES, temperature=0.0, max_tokens=16)
        elapsed = time.perf_counter() - t0
        assert isinstance(response.content, str)
        assert "test passed" in response.content.lower()
        assert response.finish_reason == "stop"
        assert response.usage is not None and response.usage.total_tokens == 18
        assert elapsed < 5.0
        assert transport.recorded_requests[0]["headers"]["authorization"].startswith("Bearer ")
        _track_if_live(cost_tracker, transport, adapter, response.usage)
    finally:
        await adapter.close()


async def test_openai_stream_success(cost_tracker: RealIntegrationCostTracker) -> None:
    """Validate incremental SSE chunk delivery and terminal usage frame."""
    adapter, transport = _make_openai("openai_chat_streaming.yaml")
    try:
        chunks = [c async for c in adapter.stream(STREAM_COUNT_MESSAGES, temperature=0.0)]
        text = "".join(c.delta for c in chunks)
        assert len(chunks) > 1
        assert "1" in text and "2" in text and "3" in text
        assert chunks[-1].finish_reason == "stop"
        assert chunks[-1].usage is not None and chunks[-1].usage.total_tokens > 0
        payload = json.loads(transport.recorded_requests[0]["body"])
        assert payload["stream"] is True
        _track_if_live(cost_tracker, transport, adapter, chunks[-1].usage)
    finally:
        await adapter.close()


async def test_openai_stream_early_termination() -> None:
    """Verify callers can cleanly break out of OpenAI async streaming mid-response."""
    adapter, _ = _make_openai("openai_chat_streaming.yaml")
    try:
        collected: list[str] = []
        stream = adapter.stream(STREAM_COUNT_MESSAGES)
        async for chunk in stream:
            collected.append(chunk.delta)
            break
        assert len(collected) == 1
        assert collected[0].strip() == "1"
    finally:
        await adapter.close()


async def test_openai_embed_success() -> None:
    """Validate 1536-dimensional embedding vector via OpenAIEmbeddingAdapter."""
    path = DEFAULT_CASSETTE_DIR / "openai_embed_success.yaml"
    mode = get_record_mode("none")
    try:
        api_key = resolve_provider_api_key("openai", mode=mode, cassette_exists=path.is_file())
    except LookupError as exc:
        pytest.skip(str(exc))
    transport = VCRCassetteTransport(path, record_mode=mode)
    embedder = OpenAIEmbeddingAdapter(
        api_key=api_key, model="text-embedding-3-small", transport=transport
    )
    try:
        vector = await embedder.embed(EMBEDDING_SAMPLE_TEXT)
        assert len(vector) == 1536
        assert all(isinstance(v, float) for v in vector)
        assert embedder.dimension == 1536
    finally:
        await embedder.close()


async def test_openai_embed_batch_preserves_index_order() -> None:
    """Validate batch embeddings are sorted back into caller input index order."""
    path = DEFAULT_CASSETTE_DIR / "openai_embed_batch_success.yaml"
    mode = get_record_mode("none")
    try:
        api_key = resolve_provider_api_key("openai", mode=mode, cassette_exists=path.is_file())
    except LookupError as exc:
        pytest.skip(str(exc))
    transport = VCRCassetteTransport(path, record_mode=mode)
    embedder = OpenAIEmbeddingAdapter(
        api_key=api_key, model="text-embedding-3-small", transport=transport
    )
    try:
        vectors = await embedder.embed_batch(EMBEDDING_BATCH_TEXTS)
        assert len(vectors) == 2
        assert len(vectors[0]) == 1536 and len(vectors[1]) == 1536
        assert vectors[0] != vectors[1]
    finally:
        await embedder.close()


async def test_openai_chat_with_system_message() -> None:
    """Verify system + user role serialization and analytical response parsing."""
    adapter, transport = _make_openai("openai_chat_system_message.yaml")
    try:
        response = await adapter.invoke(SYSTEM_AND_USER_MESSAGES, temperature=0.0)
        assert "feature a" in response.content.lower()
        sent = json.loads(transport.recorded_requests[0]["body"])
        assert [m["role"] for m in sent["messages"]] == ["system", "user"]
    finally:
        await adapter.close()


async def test_openai_chat_with_max_tokens() -> None:
    """Verify max_tokens forwarding and truncation finish_reason handling."""
    adapter, transport = _make_openai("openai_chat_max_tokens.yaml")
    try:
        response = await adapter.invoke([{"role": "user", "content": "Explain ROI."}], max_tokens=8)
        sent = json.loads(transport.recorded_requests[0]["body"])
        assert sent["max_tokens"] == 8
        assert response.finish_reason == "length"
        assert response.usage is not None and response.usage.output_tokens <= 8
    finally:
        await adapter.close()


async def test_openai_chat_with_temperature() -> None:
    """Verify deterministic temperature=0.0 parameter propagation."""
    adapter, transport = _make_openai("openai_chat_temperature.yaml")
    try:
        response = await adapter.invoke([{"role": "user", "content": "Say test"}], temperature=0.0)
        sent = json.loads(transport.recorded_requests[0]["body"])
        assert sent["temperature"] == 0.0
        assert "test" in response.content.lower()
    finally:
        await adapter.close()


async def test_openai_tool_calling() -> None:
    """Verify tool schema translation and parsed ToolCall extraction."""
    adapter, transport = _make_openai("openai_chat_tool_call.yaml", model="gpt-4o-mini")
    try:
        response = await adapter.invoke(TOOL_CALL_MESSAGES, tools=[ROI_TOOL], temperature=0.0)
        assert response.finish_reason == "tool_calls"
        assert response.tool_calls is not None and len(response.tool_calls) == 1
        call = response.tool_calls[0]
        assert call.name == "calculate_roi"
        args = json.loads(call.arguments) if isinstance(call.arguments, str) else call.arguments
        assert args["cost_usd"] == 10000
        sent = json.loads(transport.recorded_requests[0]["body"])
        assert sent["tools"][0]["function"]["name"] == "calculate_roi"
    finally:
        await adapter.close()


async def test_openai_structured_output_and_cache_discount() -> None:
    """Verify JSON schema response_format and cached prompt token accounting."""
    adapter, _ = _make_openai("openai_chat_structured_json.yaml", model="gpt-4o-mini")
    try:
        response = await adapter.invoke(
            SYSTEM_AND_USER_MESSAGES,
            temperature=0.0,
            response_schema=ROI_RESPONSE_SCHEMA,
        )
        parsed = json.loads(response.content)
        assert parsed == {"recommendation": "Feature A", "roi": 5.0}
        assert response.usage is not None and response.usage.cache_read_tokens == 64
        cost = adapter.calculate_cost(response.usage, model="gpt-4o-mini")
        assert cost > 0.0
    finally:
        await adapter.close()


@pytest.mark.error
async def test_openai_rate_limit_handling() -> None:
    """Verify HTTP 429 raises RateLimitError once retries are exhausted."""
    adapter, _ = _make_openai("openai_rate_limit_error.yaml", max_retries=1)
    try:
        with pytest.raises(RateLimitError) as exc_info:
            await adapter.invoke(SIMPLE_ECHO_MESSAGES)
        assert "rate" in str(exc_info.value).lower() or "429" in str(exc_info.value)
    finally:
        await adapter.close()


@pytest.mark.error
async def test_openai_rate_limit_retry_recovery() -> None:
    """Verify transient HTTP 429 succeeds automatically on subsequent retry."""
    adapter, transport = _make_openai("openai_rate_limit_recovery.yaml", max_retries=2)
    try:
        response = await call_with_rate_limit_retry(lambda: adapter.invoke(SIMPLE_ECHO_MESSAGES))
        assert response.content == "recovered"
        assert len(transport.recorded_requests) == 2
    finally:
        await adapter.close()


@pytest.mark.error
async def test_openai_timeout_handling() -> None:
    """Verify read timeout maps cleanly to NetworkError without hanging."""
    adapter = OpenAIAdapter(
        api_key="replay-openai-placeholder-key",
        model="gpt-3.5-turbo",
        timeout=0.01,
        max_retries=1,
        transport=TimeoutInjectingTransport(delay_sec=0.05),
    )
    try:
        with pytest.raises(NetworkError) as exc_info:
            await adapter.invoke(SIMPLE_ECHO_MESSAGES)
        assert "timed out" in str(exc_info.value).lower()
    finally:
        await adapter.close()


@pytest.mark.error
async def test_openai_invalid_model_error() -> None:
    """Verify HTTP 404 nonexistent model raises informative ModelError."""
    adapter, _ = _make_openai("openai_invalid_model_error.yaml", model="gpt-999-nonexistent")
    try:
        with pytest.raises(ModelError) as exc_info:
            await adapter.invoke(SIMPLE_ECHO_MESSAGES)
        msg = str(exc_info.value).lower()
        assert "model" in msg or "not found" in msg
    finally:
        await adapter.close()


@pytest.mark.error
async def test_openai_invalid_api_key_error() -> None:
    """Verify HTTP 401 authentication failure raises ModelError."""
    adapter, _ = _make_openai("openai_auth_error.yaml")
    try:
        with pytest.raises(ModelError) as exc_info:
            await adapter.invoke(SIMPLE_ECHO_MESSAGES)
        assert "401" in str(exc_info.value)
    finally:
        await adapter.close()


@pytest.mark.error
async def test_openai_malformed_request_and_concurrent_calls() -> None:
    """Verify HTTP 400 malformed request handling and parallel request safety."""
    bad_adapter, _ = _make_openai("openai_malformed_request_error.yaml")
    try:
        with pytest.raises(ModelError) as exc_info:
            await bad_adapter.invoke([])
        assert "400" in str(exc_info.value)
    finally:
        await bad_adapter.close()

    ok_adapter, transport = _make_openai("openai_chat_success.yaml", repeat_last=True)
    try:
        responses = await asyncio.gather(
            *(ok_adapter.invoke(SIMPLE_ECHO_MESSAGES) for _ in range(5))
        )
        assert len(responses) == 5
        assert all("test passed" in r.content.lower() for r in responses)
        assert len(transport.recorded_requests) == 5
    finally:
        await ok_adapter.close()
