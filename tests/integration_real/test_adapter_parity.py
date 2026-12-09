"""Cross-adapter behavioral parity tests across OpenAI, Anthropic, and Gemini (W2-02)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from product_value_system.adapters.anthropic_adapter import AnthropicAdapter
from product_value_system.adapters.embedding_adapter import (
    GeminiEmbeddingAdapter,
    OpenAIEmbeddingAdapter,
)
from product_value_system.adapters.gemini_adapter import GeminiAdapter
from product_value_system.adapters.model_adapter import (
    ModelError,
    ModelResponse,
    NetworkError,
    RateLimitError,
)
from product_value_system.adapters.openai_adapter import OpenAIAdapter
from tests.fixtures.sample_prompts import (
    EMBEDDING_SAMPLE_TEXT,
    PARITY_TEST_MESSAGES,
    ROI_TOOL,
    SIMPLE_ECHO_MESSAGES,
    STREAM_COUNT_MESSAGES,
    SYSTEM_AND_USER_MESSAGES,
    TOOL_CALL_MESSAGES,
)
from tests.integration_real.vcr_transport import (
    DEFAULT_CASSETTE_DIR,
    REPLAY_API_KEYS,
    TimeoutInjectingTransport,
    VCRCassetteTransport,
    get_record_mode,
    resolve_provider_api_key,
)

pytestmark = [pytest.mark.integration_real, pytest.mark.parity]


def _build_trio(cassettes: dict[str, str], *, max_retries: int = 1) -> dict[str, Any]:
    mode = get_record_mode("none")
    adapters: dict[str, Any] = {}
    constructors: dict[str, tuple[Any, str]] = {
        "openai": (OpenAIAdapter, "gpt-3.5-turbo"),
        "anthropic": (AnthropicAdapter, "claude-3-5-haiku-20241022"),
        "gemini": (GeminiAdapter, "gemini-1.5-flash"),
    }
    for name, (cls, model) in constructors.items():
        path = DEFAULT_CASSETTE_DIR / cassettes[name]
        try:
            key = resolve_provider_api_key(name, mode=mode, cassette_exists=path.is_file())
        except LookupError:
            continue
        transport = VCRCassetteTransport(path, record_mode=mode)
        adapters[name] = cls(
            api_key=key, model=model, timeout=30.0, max_retries=max_retries, transport=transport
        )
    if not adapters:
        pytest.skip("No API keys available for live adapter parity recording")
    return adapters


async def _close_all(adapters: dict[str, Any]) -> None:
    for adapter in adapters.values():
        await adapter.close()


async def test_parity_simple_query_response_contract() -> None:
    """All 3 adapters return a non-empty ModelResponse containing the expected reply."""
    adapters = _build_trio(
        {
            "openai": "openai_chat_success.yaml",
            "anthropic": "anthropic_messages_success.yaml",
            "gemini": "gemini_generate_success.yaml",
        }
    )
    try:
        for name, adapter in adapters.items():
            resp = await adapter.invoke(SIMPLE_ECHO_MESSAGES, temperature=0.0)
            assert isinstance(resp, ModelResponse), f"{name}: expected ModelResponse"
            assert isinstance(resp.content, str) and "test" in resp.content.lower()
            assert resp.model, f"{name}: expected populated model metadata"
    finally:
        await _close_all(adapters)


async def test_parity_streaming_multiple_chunks() -> None:
    """All 3 adapters yield multiple incremental ModelChunk deltas assembling '1 2 3'."""
    adapters = _build_trio(
        {
            "openai": "openai_chat_streaming.yaml",
            "anthropic": "anthropic_stream_success.yaml",
            "gemini": "gemini_stream_success.yaml",
        }
    )
    try:
        for name, adapter in adapters.items():
            chunks = [c async for c in adapter.stream(STREAM_COUNT_MESSAGES, temperature=0.0)]
            assert len(chunks) > 1, f"{name}: expected >1 chunk"
            combined = "".join(c.delta for c in chunks)
            for digit in ("1", "2", "3"):
                assert digit in combined, f"{name}: missing digit {digit} in {combined!r}"
    finally:
        await _close_all(adapters)


async def test_parity_system_message_support() -> None:
    """All 3 adapters accept role='system' + role='user' without provider-specific wiring."""
    adapters = _build_trio(
        {
            "openai": "openai_chat_system_message.yaml",
            "anthropic": "anthropic_messages_system.yaml",
            "gemini": "gemini_generate_system.yaml",
        }
    )
    try:
        for name, adapter in adapters.items():
            resp = await adapter.invoke(SYSTEM_AND_USER_MESSAGES, temperature=0.0)
            assert "feature a" in resp.content.lower(), f"{name}: unexpected reply {resp.content!r}"
    finally:
        await _close_all(adapters)


async def test_parity_temperature_zero_acceptance() -> None:
    """All 3 adapters accept deterministic temperature=0.0 cleanly."""
    adapters = _build_trio(
        {
            "openai": "openai_chat_temperature.yaml",
            "anthropic": "anthropic_messages_temperature.yaml",
            "gemini": "gemini_generate_temperature.yaml",
        }
    )
    try:
        for name, adapter in adapters.items():
            resp = await adapter.invoke(PARITY_TEST_MESSAGES, temperature=0.0)
            assert "test" in resp.content.lower(), f"{name}: unexpected reply"
    finally:
        await _close_all(adapters)


async def test_parity_max_tokens_acceptance() -> None:
    """All 3 adapters enforce bounded output when max_tokens=8 is supplied."""
    adapters = _build_trio(
        {
            "openai": "openai_chat_max_tokens.yaml",
            "anthropic": "anthropic_messages_max_tokens.yaml",
            "gemini": "gemini_generate_max_tokens.yaml",
        }
    )
    try:
        for name, adapter in adapters.items():
            resp = await adapter.invoke([{"role": "user", "content": "Explain ROI"}], max_tokens=8)
            assert resp.usage is not None and resp.usage.output_tokens <= 8, f"{name}: over limit"
    finally:
        await _close_all(adapters)


async def test_parity_tool_calling_schema() -> None:
    """All 3 adapters translate Tool dataclass and return unified ToolCall metadata."""
    adapters = _build_trio(
        {
            "openai": "openai_chat_tool_call.yaml",
            "anthropic": "anthropic_messages_tool_use.yaml",
            "gemini": "gemini_generate_tool_call.yaml",
        }
    )
    try:
        for name, adapter in adapters.items():
            resp = await adapter.invoke(TOOL_CALL_MESSAGES, tools=[ROI_TOOL], temperature=0.0)
            assert resp.tool_calls and len(resp.tool_calls) == 1, f"{name}: missing tool call"
            tc = resp.tool_calls[0]
            assert tc.name == "calculate_roi", f"{name}: wrong tool name"
            parsed = json.loads(tc.arguments) if isinstance(tc.arguments, str) else tc.arguments
            assert parsed["annual_revenue_usd"] == 50000, f"{name}: mismatched tool arguments"
    finally:
        await _close_all(adapters)


async def test_parity_usage_and_cost_accounting() -> None:
    """All 3 adapters expose consistent Usage fields and positive USD calculate_cost()."""
    adapters = _build_trio(
        {
            "openai": "openai_chat_success.yaml",
            "anthropic": "anthropic_messages_success.yaml",
            "gemini": "gemini_generate_success.yaml",
        }
    )
    try:
        for name, adapter in adapters.items():
            resp = await adapter.invoke(SIMPLE_ECHO_MESSAGES)
            assert resp.usage is not None, f"{name}: missing usage"
            assert resp.usage.input_tokens > 0 and resp.usage.output_tokens > 0
            assert resp.usage.total_tokens == resp.usage.input_tokens + resp.usage.output_tokens
            cost = adapter.calculate_cost(resp.usage)
            assert 0.0 < cost < 0.01, f"{name}: implausible micro-call cost {cost}"
    finally:
        await _close_all(adapters)


@pytest.mark.error
async def test_parity_rate_limit_raises_unified_exception() -> None:
    """All 3 adapters translate HTTP 429 to product_value_system's RateLimitError."""
    adapters = _build_trio(
        {
            "openai": "openai_rate_limit_error.yaml",
            "anthropic": "anthropic_rate_limit_error.yaml",
            "gemini": "gemini_rate_limit_error.yaml",
        },
        max_retries=1,
    )
    try:
        for name, adapter in adapters.items():
            with pytest.raises(RateLimitError):
                await adapter.invoke(SIMPLE_ECHO_MESSAGES)
    finally:
        await _close_all(adapters)


@pytest.mark.error
async def test_parity_auth_error_raises_model_error() -> None:
    """All 3 adapters raise ModelError on HTTP 401/403 authentication rejections."""
    adapters = _build_trio(
        {
            "openai": "openai_auth_error.yaml",
            "anthropic": "anthropic_auth_error.yaml",
            "gemini": "gemini_auth_error.yaml",
        }
    )
    try:
        for name, adapter in adapters.items():
            with pytest.raises(ModelError) as exc_info:
                await adapter.invoke(SIMPLE_ECHO_MESSAGES)
            assert exc_info.value, f"{name}: empty error message"
    finally:
        await _close_all(adapters)


@pytest.mark.error
async def test_parity_timeout_raises_network_error() -> None:
    """All 3 adapters raise NetworkError when upstream reads exceed timeout."""
    adapters: dict[str, Any] = {
        "openai": OpenAIAdapter(
            api_key=REPLAY_API_KEYS["openai"],
            model="gpt-3.5-turbo",
            timeout=0.01,
            max_retries=1,
            transport=TimeoutInjectingTransport(),
        ),
        "anthropic": AnthropicAdapter(
            api_key=REPLAY_API_KEYS["anthropic"],
            model="claude-3-5-haiku-20241022",
            timeout=0.01,
            max_retries=1,
            transport=TimeoutInjectingTransport(),
        ),
        "gemini": GeminiAdapter(
            api_key=REPLAY_API_KEYS["gemini"],
            model="gemini-1.5-flash",
            timeout=0.01,
            max_retries=1,
            transport=TimeoutInjectingTransport(),
        ),
    }
    try:
        for name, adapter in adapters.items():
            with pytest.raises(NetworkError, match="timed out"):
                await adapter.invoke(SIMPLE_ECHO_MESSAGES)
    finally:
        await _close_all(adapters)


@pytest.mark.error
async def test_parity_empty_messages_and_embeddings_contract() -> None:
    """All 3 adapters reject empty message lists; embedding adapters return expected dimensions."""
    adapters = _build_trio(
        {
            "openai": "openai_malformed_request_error.yaml",
            "anthropic": "anthropic_messages_success.yaml",
            "gemini": "gemini_malformed_request_error.yaml",
        }
    )
    try:
        for name, adapter in adapters.items():
            with pytest.raises((ValueError, ModelError)) as exc_info:
                await adapter.invoke([])
            msg = str(exc_info.value).lower()
            assert any(tok in msg for tok in ("message", "empty", "invalid", "contents")), (
                f"{name}: unclear empty-message error {msg!r}"
            )
    finally:
        await _close_all(adapters)

    oa_emb = OpenAIEmbeddingAdapter(
        api_key=REPLAY_API_KEYS["openai"],
        transport=VCRCassetteTransport(DEFAULT_CASSETTE_DIR / "openai_embed_success.yaml"),
    )
    gm_emb = GeminiEmbeddingAdapter(
        api_key=REPLAY_API_KEYS["gemini"],
        transport=VCRCassetteTransport(DEFAULT_CASSETTE_DIR / "gemini_embed_success.yaml"),
    )
    an_adapter = AnthropicAdapter(
        api_key=REPLAY_API_KEYS["anthropic"],
        transport=VCRCassetteTransport(DEFAULT_CASSETTE_DIR / "anthropic_messages_success.yaml"),
    )
    try:
        assert len(await oa_emb.embed(EMBEDDING_SAMPLE_TEXT)) == 1536
        assert len(await gm_emb.embed(EMBEDDING_SAMPLE_TEXT)) == 768
        with pytest.raises(NotImplementedError):
            await an_adapter.embed(EMBEDDING_SAMPLE_TEXT)
    finally:
        await oa_emb.close()
        await gm_emb.close()
        await an_adapter.close()
