"""Consumer-driven Pact v3 contract verification for OpenAI, Anthropic, and Gemini (W2-02).

Consumer tests (``@pytest.mark.contract``) execute unmodified adapter implementations
against a strict HTTP verifier loaded from ``tests/contracts/*_contract.json``:
- Validates HTTP method, path, query string parameters, required headers, and JSON body shape.
- Enforces security invariants (e.g., Gemini sends ``x-goog-api-key`` header, never ``?key=``).
- Confirms every adapter decodes the contract response into the unified ``ModelResponse``,
  ``ModelChunk``, embedding vector, ``RateLimitError``, or ``ModelError`` domain contract.

Opt-in live provider verification (``@pytest.mark.contract`` + ``@pytest.mark.integration_real``)
run only when ``RUN_REAL_INTEGRATION_TESTS=1`` and the matching provider API key are present.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import httpx
import pytest

from product_value_system.adapters.anthropic_adapter import AnthropicAdapter
from product_value_system.adapters.embedding_adapter import (
    GeminiEmbeddingAdapter,
    OpenAIEmbeddingAdapter,
)
from product_value_system.adapters.gemini_adapter import GeminiAdapter
from product_value_system.adapters.model_adapter import ModelError, RateLimitError
from product_value_system.adapters.openai_adapter import OpenAIAdapter
from tests.fixtures.sample_prompts import LARGE_SYSTEM_PROMPT, ROI_TOOL

CONTRACTS_DIR = Path(__file__).resolve().parent
CONTRACT_FILES: tuple[str, ...] = (
    "openai_contract.json",
    "anthropic_contract.json",
    "gemini_contract.json",
)


def _load_contract(filename: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((CONTRACTS_DIR / filename).read_text(encoding="utf-8"))
    return data


def _find_interaction(contract: dict[str, Any], description: str) -> dict[str, Any]:
    for interaction in contract["interactions"]:
        if interaction["description"] == description:
            return dict(interaction)
    raise KeyError(f"Interaction {description!r} not found in {contract['provider']['name']}")


def _assert_body_shape(expected: Any, actual: Any, path: str = "$") -> None:
    """Assert every required top-level / nested key and scalar type in ``expected`` matches."""
    if isinstance(expected, dict):
        assert isinstance(actual, dict), f"{path}: expected object, got {type(actual).__name__}"
        for key, exp_val in expected.items():
            assert key in actual, f"{path}: missing required key {key!r}"
            _assert_body_shape(exp_val, actual[key], f"{path}.{key}")
    elif isinstance(expected, list):
        assert isinstance(actual, list), f"{path}: expected array, got {type(actual).__name__}"
        if expected:
            assert len(actual) >= 1, f"{path}: expected non-empty array"
            _assert_body_shape(expected[0], actual[0], f"{path}[0]")
    elif isinstance(expected, bool):
        assert actual is expected, f"{path}: expected bool {expected!r}, got {actual!r}"
    elif isinstance(expected, (int, float)):
        assert isinstance(actual, (int, float)) and not isinstance(actual, bool), (
            f"{path}: expected number, got {actual!r}"
        )
    elif isinstance(expected, str):
        assert isinstance(actual, str) and len(actual) > 0, f"{path}: expected non-empty string"


class _PactV3MockTransport(httpx.AsyncBaseTransport):
    """Strict consumer-side Pact v3 HTTP verifier over ``httpx.AsyncBaseTransport``."""

    def __init__(self, interaction: dict[str, Any], *, exact_model: bool = False) -> None:
        self.interaction = interaction
        self.exact_model = exact_model
        self.verified = False

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        exp_req = self.interaction["request"]
        assert request.method.upper() == exp_req["method"].upper(), (
            f"Method mismatch: got {request.method}, expected {exp_req['method']}"
        )
        assert request.url.path == exp_req["path"], (
            f"Path mismatch: got {request.url.path}, expected {exp_req['path']}"
        )

        # Query string parameters
        exp_query: dict[str, list[str]] = exp_req.get("query") or {}
        actual_query = parse_qs(request.url.query.decode("utf-8"))
        for qk, qvals in exp_query.items():
            assert actual_query.get(qk) == qvals, (
                f"Query param {qk!r}: got {actual_query.get(qk)}, expected {qvals}"
            )
        # Never expose API keys via URL query strings
        assert "key" not in actual_query and "api_key" not in actual_query

        # Headers (REDACTED sentinel asserts non-empty presence & optional prefix)
        actual_headers = {k.lower(): v for k, v in request.headers.items()}
        for hk, hval in (exp_req.get("headers") or {}).items():
            key_l = hk.lower()
            assert key_l in actual_headers, f"Missing required header {hk!r}"
            if hval == "REDACTED":
                assert actual_headers[key_l].strip(), f"Empty credential header {hk!r}"
            elif str(hval).endswith("REDACTED"):
                prefix = str(hval)[: -len("REDACTED")]
                assert actual_headers[key_l].startswith(prefix), (
                    f"Header {hk!r} missing prefix {prefix!r}"
                )
            else:
                assert actual_headers[key_l].lower().startswith(str(hval).lower()), (
                    f"Header {hk!r}: got {actual_headers[key_l]!r}, expected {hval!r}"
                )

        # JSON body schema
        if "body" in exp_req:
            raw_body = (await request.aread()).decode("utf-8")
            actual_body = json.loads(raw_body)
            _assert_body_shape(exp_req["body"], actual_body)
            if self.exact_model and "model" in exp_req["body"]:
                assert actual_body["model"] == exp_req["body"]["model"]

        self.verified = True
        exp_resp = self.interaction["response"]
        resp_body = exp_resp.get("body", "")
        content = (
            json.dumps(resp_body).encode("utf-8")
            if isinstance(resp_body, (dict, list))
            else str(resp_body).encode("utf-8")
        )
        return httpx.Response(
            status_code=int(exp_resp["status"]),
            headers=exp_resp.get("headers") or {},
            content=content,
            request=request,
        )


@pytest.mark.contract
@pytest.mark.parametrize("filename", CONTRACT_FILES)
def test_pact_v3_contract_schema_validity(filename: str) -> None:
    """Every provider contract strictly conforms to Pact Specification v3.0.0 structure."""
    contract = _load_contract(filename)
    assert contract["consumer"]["name"] == "ProductValueSystem"
    assert contract["provider"]["name"]
    assert contract["metadata"]["pactSpecification"]["version"] == "3.0.0"
    assert len(contract["interactions"]) >= 5
    compat = contract["metadata"]["apiVersionCompatibility"]
    assert compat["baseUrl"].startswith("https://")
    assert compat["supportedModels"]


@pytest.mark.contract
def test_contract_version_compatibility_matrix() -> None:
    """Verify contract models align with adapter PRICING / SUPPORTED_MODELS registries."""
    oa = _load_contract("openai_contract.json")["metadata"]["apiVersionCompatibility"]
    an = _load_contract("anthropic_contract.json")["metadata"]["apiVersionCompatibility"]
    gm = _load_contract("gemini_contract.json")["metadata"]["apiVersionCompatibility"]

    assert set(oa["supportedModels"]).issubset(set(OpenAIAdapter.PRICING.keys()))
    assert set(oa["embeddingModels"]).issubset(set(OpenAIEmbeddingAdapter.MODEL_DIMENSIONS.keys()))
    assert set(an["supportedModels"]).issubset(set(AnthropicAdapter.SUPPORTED_MODELS))
    assert an["embeddingsSupported"] is False
    assert set(gm["supportedModels"]).issubset(set(GeminiAdapter.PRICING.keys()))


@pytest.mark.contract
async def test_openai_chat_contract() -> None:
    interaction = _find_interaction(
        _load_contract("openai_contract.json"), "a chat completion request"
    )
    transport = _PactV3MockTransport(interaction)
    adapter = OpenAIAdapter(
        api_key="contract-openai-key", model="gpt-3.5-turbo", transport=transport
    )
    try:
        resp = await adapter.invoke([{"role": "user", "content": "Hello"}])
        assert transport.verified
        assert resp.content == "Hello! How can I help you?"
    finally:
        await adapter.close()


@pytest.mark.contract
async def test_openai_streaming_contract() -> None:
    interaction = _find_interaction(
        _load_contract("openai_contract.json"), "a streaming chat completion request"
    )
    transport = _PactV3MockTransport(interaction)
    adapter = OpenAIAdapter(
        api_key="contract-openai-key", model="gpt-3.5-turbo", transport=transport
    )
    try:
        chunks = [c async for c in adapter.stream([{"role": "user", "content": "Count"}])]
        assert transport.verified
        assert "".join(c.delta for c in chunks) == "1 2"
    finally:
        await adapter.close()


@pytest.mark.contract
async def test_openai_embeddings_contract() -> None:
    interaction = _find_interaction(_load_contract("openai_contract.json"), "an embeddings request")
    transport = _PactV3MockTransport(interaction)
    embedder = OpenAIEmbeddingAdapter(
        api_key="contract-openai-key", model="text-embedding-3-small", transport=transport
    )
    try:
        vec = await embedder.embed("Hello world")
        assert transport.verified
        assert vec == [0.1, 0.2, 0.3, 0.4]
    finally:
        await embedder.close()


@pytest.mark.contract
async def test_openai_rate_limit_and_not_found_contracts() -> None:
    contract = _load_contract("openai_contract.json")
    t429 = _PactV3MockTransport(
        _find_interaction(contract, "a rate-limited chat completion request")
    )
    a429 = OpenAIAdapter(
        api_key="contract-openai-key", model="gpt-3.5-turbo", max_retries=1, transport=t429
    )
    try:
        with pytest.raises(RateLimitError):
            await a429.invoke([{"role": "user", "content": "Hello"}])
        assert t429.verified
    finally:
        await a429.close()

    t404 = _PactV3MockTransport(
        _find_interaction(contract, "a chat completion request for a nonexistent model"),
        exact_model=True,
    )
    a404 = OpenAIAdapter(api_key="contract-openai-key", model="gpt-999-nonexistent", transport=t404)
    try:
        with pytest.raises(ModelError, match="404"):
            await a404.invoke([{"role": "user", "content": "Hello"}])
        assert t404.verified
    finally:
        await a404.close()


@pytest.mark.contract
async def test_anthropic_messages_contract() -> None:
    interaction = _find_interaction(
        _load_contract("anthropic_contract.json"), "a messages completion request"
    )
    transport = _PactV3MockTransport(interaction)
    adapter = AnthropicAdapter(
        api_key="dummy-anthropic", model="claude-3-5-haiku-20241022", transport=transport
    )
    async with adapter:
        resp = await adapter.invoke([{"role": "user", "content": "Hello"}], max_tokens=64)
        assert transport.verified
        assert resp.content == "Hello from Claude."


@pytest.mark.contract
async def test_anthropic_streaming_contract() -> None:
    interaction = _find_interaction(
        _load_contract("anthropic_contract.json"), "a streaming messages request"
    )
    transport = _PactV3MockTransport(interaction)
    adapter = AnthropicAdapter(
        api_key="dummy-anthropic", model="claude-3-5-haiku-20241022", transport=transport
    )
    async with adapter:
        chunks = [c async for c in adapter.stream([{"role": "user", "content": "Count"}])]
        assert transport.verified
        assert "".join(c.delta for c in chunks) == "1 2"


@pytest.mark.contract
async def test_anthropic_tool_use_contract() -> None:
    interaction = _find_interaction(
        _load_contract("anthropic_contract.json"), "a messages request with tool use"
    )
    transport = _PactV3MockTransport(interaction)
    adapter = AnthropicAdapter(
        api_key="dummy-anthropic", model="claude-3-5-haiku-20241022", transport=transport
    )
    async with adapter:
        resp = await adapter.invoke(
            [{"role": "user", "content": "Calculate ROI"}], tools=[ROI_TOOL]
        )
        assert transport.verified
        assert resp.tool_calls and resp.tool_calls[0].name == "calculate_roi"


@pytest.mark.contract
async def test_anthropic_prompt_caching_and_rate_limit_contracts() -> None:
    contract = _load_contract("anthropic_contract.json")
    t_cache = _PactV3MockTransport(
        _find_interaction(contract, "a messages request with extended context prompt caching")
    )
    a_cache = AnthropicAdapter(
        api_key="dummy-anthropic",
        model="claude-3-5-haiku-20241022",
        enable_caching=True,
        transport=t_cache,
    )
    async with a_cache:
        resp = await a_cache.invoke(
            [{"role": "system", "content": LARGE_SYSTEM_PROMPT}, {"role": "user", "content": "Go"}]
        )
        assert t_cache.verified
        assert resp.usage is not None and resp.usage.cache_read_tokens == 5200

    t429 = _PactV3MockTransport(_find_interaction(contract, "a rate-limited messages request"))
    a429 = AnthropicAdapter(
        api_key="dummy-anthropic",
        model="claude-3-5-haiku-20241022",
        max_retries=1,
        transport=t429,
    )
    async with a429:
        with pytest.raises(RateLimitError):
            await a429.invoke([{"role": "user", "content": "Hello"}])
        assert t429.verified


@pytest.mark.contract
async def test_gemini_generate_contract() -> None:
    interaction = _find_interaction(
        _load_contract("gemini_contract.json"), "a generateContent completion request"
    )
    transport = _PactV3MockTransport(interaction)
    adapter = GeminiAdapter(
        api_key="contract-gemini-key", model="gemini-1.5-flash", transport=transport
    )
    try:
        resp = await adapter.invoke([{"role": "user", "content": "Hello"}])
        assert transport.verified
        assert resp.content == "Hello from Gemini."
    finally:
        await adapter.close()


@pytest.mark.contract
async def test_gemini_streaming_contract() -> None:
    interaction = _find_interaction(
        _load_contract("gemini_contract.json"), "a streamGenerateContent SSE request"
    )
    transport = _PactV3MockTransport(interaction)
    adapter = GeminiAdapter(
        api_key="contract-gemini-key", model="gemini-1.5-flash", transport=transport
    )
    try:
        chunks = [c async for c in adapter.stream([{"role": "user", "content": "Count"}])]
        assert transport.verified
        assert "".join(c.delta for c in chunks) == "1 2"
    finally:
        await adapter.close()


@pytest.mark.contract
async def test_gemini_embeddings_tool_and_safety_contracts() -> None:
    contract = _load_contract("gemini_contract.json")

    t_emb = _PactV3MockTransport(
        _find_interaction(contract, "an embedContent dense vector request")
    )
    emb = GeminiEmbeddingAdapter(
        api_key="contract-gemini-key", model="text-embedding-004", transport=t_emb
    )
    try:
        assert await emb.embed("Hello world") == [0.1, 0.2, 0.3, 0.4]
        assert t_emb.verified
    finally:
        await emb.close()

    t_tool = _PactV3MockTransport(
        _find_interaction(contract, "a generateContent request with function declarations")
    )
    a_tool = GeminiAdapter(
        api_key="contract-gemini-key", model="gemini-1.5-flash", transport=t_tool
    )
    try:
        resp = await a_tool.invoke([{"role": "user", "content": "ROI"}], tools=[ROI_TOOL])
        assert t_tool.verified
        assert resp.tool_calls and resp.tool_calls[0].name == "calculate_roi"
    finally:
        await a_tool.close()

    t_safe = _PactV3MockTransport(
        _find_interaction(contract, "a generateContent response blocked by safety filters")
    )
    a_safe = GeminiAdapter(
        api_key="contract-gemini-key", model="gemini-1.5-flash", transport=t_safe
    )
    try:
        resp_s = await a_safe.invoke([{"role": "user", "content": "Check"}])
        assert t_safe.verified
        assert resp_s.finish_reason == "content_filter"
    finally:
        await a_safe.close()


@pytest.mark.contract
@pytest.mark.integration_real
@pytest.mark.openai
@pytest.mark.skipif(
    os.getenv("RUN_REAL_INTEGRATION_TESTS") != "1" or not os.getenv("OPENAI_API_KEY"),
    reason="Opt-in live OpenAI provider contract verification",
)
async def test_verify_openai_provider_live() -> None:
    """Verify live OpenAI /v1/chat/completions endpoint conforms to consumer contract."""
    adapter = OpenAIAdapter(model="gpt-3.5-turbo", timeout=30.0)
    try:
        resp = await adapter.invoke(
            [{"role": "user", "content": "Say ok"}], max_tokens=5, temperature=0
        )
        assert isinstance(resp.content, str) and resp.content.strip()
        assert resp.usage is not None and resp.usage.total_tokens > 0
    finally:
        await adapter.close()


@pytest.mark.contract
@pytest.mark.integration_real
@pytest.mark.anthropic
@pytest.mark.skipif(
    os.getenv("RUN_REAL_INTEGRATION_TESTS") != "1" or not os.getenv("ANTHROPIC_API_KEY"),
    reason="Opt-in live Anthropic provider contract verification",
)
async def test_verify_anthropic_provider_live() -> None:
    """Verify live Anthropic /v1/messages endpoint conforms to consumer contract."""
    async with AnthropicAdapter(model="claude-3-5-haiku-20241022", timeout=30.0) as adapter:
        resp = await adapter.invoke(
            [{"role": "user", "content": "Say ok"}], max_tokens=5, temperature=0
        )
        assert isinstance(resp.content, str) and resp.content.strip()
        assert resp.usage is not None and resp.usage.total_tokens > 0


@pytest.mark.contract
@pytest.mark.integration_real
@pytest.mark.gemini
@pytest.mark.skipif(
    os.getenv("RUN_REAL_INTEGRATION_TESTS") != "1"
    or not (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")),
    reason="Opt-in live Gemini provider contract verification",
)
async def test_verify_gemini_provider_live() -> None:
    """Verify live Gemini :generateContent endpoint conforms to consumer contract."""
    adapter = GeminiAdapter(model="gemini-1.5-flash", timeout=30.0)
    try:
        resp = await adapter.invoke(
            [{"role": "user", "content": "Say ok"}], max_tokens=5, temperature=0
        )
        assert isinstance(resp.content, str) and resp.content.strip()
        assert resp.usage is not None and resp.usage.total_tokens > 0
    finally:
        await adapter.close()
