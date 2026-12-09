"""Pact v3 consumer contract tests for GeminiModelAdapter & GeminiEmbeddingAdapter (W2-03)."""

from __future__ import annotations

import pytest

from product_value_system.adapters.embedding_adapter import GeminiEmbeddingAdapter
from product_value_system.adapters.gemini_adapter import GeminiAdapter
from product_value_system.adapters.model_adapter import ModelError, RateLimitError
from tests.contracts.pact_dsl import EachLike, Like, PactBuilder, PactHttpTransport
from tests.fixtures.sample_prompts import ROI_TOOL

pytestmark = [pytest.mark.contract, pytest.mark.contract_consumer, pytest.mark.gemini]

_HEADERS = {"Content-Type": "application/json", "x-goog-api-key": "dummy"}


class TestGeminiConsumerContract:
    """Consumer-driven Pact v3 contracts for Google Gemini v1beta REST API."""

    async def test_generate_content_contract(self, gemini_pact: PactBuilder) -> None:
        interaction = (
            gemini_pact.given("Gemini API is available")
            .upon_receiving("a generateContent request")
            .with_request(
                "POST",
                "/v1beta/models/gemini-1.5-flash:generateContent",
                headers=_HEADERS,
                body={
                    "contents": EachLike(
                        {"role": Like("user"), "parts": EachLike({"text": Like("Hello")})}
                    ),
                    "generationConfig": {"temperature": Like(0.0)},
                },
            )
            .will_respond_with(
                200,
                headers={"Content-Type": "application/json"},
                body={
                    "candidates": EachLike(
                        {
                            "content": {
                                "role": "model",
                                "parts": EachLike({"text": Like("Hello from Gemini.")}),
                            },
                            "finishReason": Like("STOP"),
                        }
                    ),
                    "usageMetadata": {
                        "promptTokenCount": Like(9),
                        "candidatesTokenCount": Like(4),
                        "totalTokenCount": Like(13),
                    },
                    "modelVersion": Like("gemini-1.5-flash-002"),
                },
            )
        )
        transport = PactHttpTransport(interaction)
        adapter = GeminiAdapter(
            api_key="dummy-gemini", model="gemini-1.5-flash", transport=transport
        )
        try:
            resp = await adapter.invoke([{"role": "user", "content": "Hello"}], temperature=0.0)
            assert transport.verified
            assert resp.content == "Hello from Gemini."
            assert resp.finish_reason == "stop"
        finally:
            await adapter.close()

    async def test_stream_generate_content_contract(self, gemini_pact: PactBuilder) -> None:
        sse = (
            'data: {"candidates":[{"content":{"role":"model","parts":[{"text":"One "}]}}]}\n\n'
            'data: {"candidates":[{"content":{"role":"model","parts":[{"text":"two"}]},'
            '"finishReason":"STOP"}],'
            '"usageMetadata":{"promptTokenCount":6,"candidatesTokenCount":2,"totalTokenCount":8}}\n'
        )
        interaction = (
            gemini_pact.given("Gemini streaming SSE endpoint is available")
            .upon_receiving("a streamGenerateContent SSE request")
            .with_request(
                "POST",
                "/v1beta/models/gemini-1.5-flash:streamGenerateContent",
                query={"alt": "sse"},
                headers=_HEADERS,
                body={
                    "contents": EachLike(
                        {"role": Like("user"), "parts": EachLike({"text": Like("Count")})}
                    )
                },
            )
            .will_respond_with(
                200,
                headers={"Content-Type": "text/event-stream; charset=utf-8"},
                body=sse,
            )
        )
        transport = PactHttpTransport(interaction)
        adapter = GeminiAdapter(
            api_key="dummy-gemini", model="gemini-1.5-flash", transport=transport
        )
        try:
            chunks = [c async for c in adapter.stream([{"role": "user", "content": "Count"}])]
            assert transport.verified
            assert "".join(c.delta for c in chunks) == "One two"
        finally:
            await adapter.close()

    async def test_function_calling_contract(self, gemini_pact: PactBuilder) -> None:
        interaction = (
            gemini_pact.given("Gemini function calling is enabled")
            .upon_receiving("a generateContent request with functionDeclarations")
            .with_request(
                "POST",
                "/v1beta/models/gemini-1.5-flash:generateContent",
                headers=_HEADERS,
                body={
                    "contents": EachLike(
                        {"role": Like("user"), "parts": EachLike({"text": Like("x")})}
                    ),
                    "tools": EachLike({"functionDeclarations": EachLike({"name": Like("fn")})}),
                },
            )
            .will_respond_with(
                200,
                headers={"Content-Type": "application/json"},
                body={
                    "candidates": EachLike(
                        {
                            "content": {
                                "role": "model",
                                "parts": EachLike(
                                    {
                                        "functionCall": {
                                            "name": Like("calculate_roi"),
                                            "args": Like({"feature_name": "Feature A"}),
                                        }
                                    }
                                ),
                            },
                            "finishReason": "STOP",
                        }
                    ),
                    "usageMetadata": {
                        "promptTokenCount": Like(45),
                        "candidatesTokenCount": Like(18),
                        "totalTokenCount": Like(63),
                    },
                },
            )
        )
        transport = PactHttpTransport(interaction)
        adapter = GeminiAdapter(
            api_key="dummy-gemini", model="gemini-1.5-flash", transport=transport
        )
        try:
            resp = await adapter.invoke([{"role": "user", "content": "ROI"}], tools=[ROI_TOOL])
            assert transport.verified
            assert resp.finish_reason == "tool_calls"
            assert resp.tool_calls and resp.tool_calls[0].name == "calculate_roi"
        finally:
            await adapter.close()

    async def test_safety_block_contract(self, gemini_pact: PactBuilder) -> None:
        interaction = (
            gemini_pact.given("Gemini safety filter blocks a candidate")
            .upon_receiving("a generateContent request triggering safety filter")
            .with_request(
                "POST",
                "/v1beta/models/gemini-1.5-flash:generateContent",
                headers=_HEADERS,
                body={
                    "contents": EachLike(
                        {"role": Like("user"), "parts": EachLike({"text": Like("x")})}
                    )
                },
            )
            .will_respond_with(
                200,
                headers={"Content-Type": "application/json"},
                body={
                    "candidates": EachLike(
                        {"content": {"role": "model", "parts": []}, "finishReason": "SAFETY"}
                    ),
                    "usageMetadata": {
                        "promptTokenCount": Like(10),
                        "candidatesTokenCount": Like(0),
                        "totalTokenCount": Like(10),
                    },
                },
            )
        )
        transport = PactHttpTransport(interaction)
        adapter = GeminiAdapter(
            api_key="dummy-gemini", model="gemini-1.5-flash", transport=transport
        )
        try:
            resp = await adapter.invoke([{"role": "user", "content": "probe"}])
            assert transport.verified
            assert resp.finish_reason == "content_filter"
        finally:
            await adapter.close()

    async def test_embed_content_contract(self, gemini_pact: PactBuilder) -> None:
        interaction = (
            gemini_pact.given("Gemini embedding endpoint is available")
            .upon_receiving("an embedContent request")
            .with_request(
                "POST",
                "/v1beta/models/text-embedding-004:embedContent",
                headers=_HEADERS,
                body={"content": {"parts": EachLike({"text": Like("Hello world")})}},
            )
            .will_respond_with(
                200,
                headers={"Content-Type": "application/json"},
                body={"embedding": {"values": EachLike(Like(0.25))}},
            )
        )
        transport = PactHttpTransport(interaction)
        embedder = GeminiEmbeddingAdapter(
            api_key="dummy-gemini", model="text-embedding-004", transport=transport
        )
        try:
            vec = await embedder.embed("Hello world")
            assert transport.verified
            assert vec == [0.25]
        finally:
            await embedder.close()

    async def test_rate_limit_and_not_found_contracts(self, gemini_pact: PactBuilder) -> None:
        rl = (
            gemini_pact.given("Gemini quota is exhausted")
            .upon_receiving("a generateContent request when rate limited")
            .with_request(
                "POST",
                "/v1beta/models/gemini-1.5-flash:generateContent",
                headers=_HEADERS,
                body={
                    "contents": EachLike(
                        {"role": Like("user"), "parts": EachLike({"text": Like("x")})}
                    )
                },
            )
            .will_respond_with(
                429,
                headers={"Content-Type": "application/json", "Retry-After": "0.01"},
                body={
                    "error": {
                        "code": 429,
                        "message": Like("Quota exceeded"),
                        "status": "RESOURCE_EXHAUSTED",
                    }
                },
            )
        )
        t429 = PactHttpTransport(rl)
        a429 = GeminiAdapter(
            api_key="dummy-gemini", model="gemini-1.5-flash", max_retries=1, transport=t429
        )
        try:
            with pytest.raises(RateLimitError):
                await a429.invoke([{"role": "user", "content": "hi"}])
            assert t429.verified
        finally:
            await a429.close()

        nf = (
            gemini_pact.given("Requested Gemini model does not exist")
            .upon_receiving("a generateContent request with invalid model")
            .with_request(
                "POST",
                "/v1beta/models/gemini-999-nonexistent:generateContent",
                headers=_HEADERS,
                body={
                    "contents": EachLike(
                        {"role": Like("user"), "parts": EachLike({"text": Like("x")})}
                    )
                },
            )
            .will_respond_with(
                404,
                headers={"Content-Type": "application/json"},
                body={"error": {"code": 404, "message": Like("Not found"), "status": "NOT_FOUND"}},
            )
        )
        t404 = PactHttpTransport(nf)
        a404 = GeminiAdapter(api_key="dummy-gemini", model="gemini-999-nonexistent", transport=t404)
        try:
            with pytest.raises(ModelError, match="404"):
                await a404.invoke([{"role": "user", "content": "hi"}])
            assert t404.verified
        finally:
            await a404.close()
