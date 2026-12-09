"""Pact v3 consumer contract tests for OpenAIModelAdapter & OpenAIEmbeddingAdapter (W2-03)."""

from __future__ import annotations

import json

import httpx
import pytest

from product_value_system.adapters.embedding_adapter import OpenAIEmbeddingAdapter
from product_value_system.adapters.model_adapter import ModelError, RateLimitError
from product_value_system.adapters.openai_adapter import OpenAIAdapter
from tests.contracts.pact_dsl import EachLike, Like, PactBuilder, PactHttpTransport, Term
from tests.fixtures.sample_prompts import ROI_TOOL

pytestmark = [pytest.mark.contract, pytest.mark.contract_consumer, pytest.mark.openai]


class TestOpenAIConsumerContract:
    """Consumer-driven Pact v3 contracts for OpenAI v1 REST endpoints."""

    async def test_chat_completion_contract(self, openai_pact: PactBuilder) -> None:
        interaction = (
            openai_pact.given("OpenAI API is available and accepting requests")
            .upon_receiving("a chat completion request")
            .with_request(
                "POST",
                "/v1/chat/completions",
                headers={"Content-Type": "application/json", "Authorization": "Bearer dummy"},
                body={
                    "model": Like("gpt-3.5-turbo"),
                    "messages": EachLike({"role": Like("user"), "content": Like("Hello")}),
                    "temperature": Like(0.0),
                },
            )
            .will_respond_with(
                200,
                headers={"Content-Type": "application/json"},
                body={
                    "id": Term(r"^chatcmpl-[A-Za-z0-9_-]+$", "chatcmpl-pact001"),
                    "object": "chat.completion",
                    "created": Like(1733700000),
                    "model": Like("gpt-3.5-turbo-0125"),
                    "choices": EachLike(
                        {
                            "index": Like(0),
                            "message": {
                                "role": "assistant",
                                "content": Like("Hello! How can I help you?"),
                            },
                            "finish_reason": Like("stop"),
                        }
                    ),
                    "usage": {
                        "prompt_tokens": Like(10),
                        "completion_tokens": Like(8),
                        "total_tokens": Like(18),
                    },
                },
            )
        )
        transport = PactHttpTransport(interaction)
        adapter = OpenAIAdapter(api_key="dummy-openai", model="gpt-3.5-turbo", transport=transport)
        try:
            resp = await adapter.invoke([{"role": "user", "content": "Hello"}], temperature=0.0)
            assert transport.verified
            assert resp.content == "Hello! How can I help you?"
            assert resp.usage is not None and resp.usage.total_tokens == 18
        finally:
            await adapter.close()

    async def test_chat_completion_streaming_contract(self, openai_pact: PactBuilder) -> None:
        sse = (
            'data: {"id":"chatcmpl-s1","object":"chat.completion.chunk",'
            '"choices":[{"index":0,"delta":{"content":"Hello "},"finish_reason":null}]}\n\n'
            'data: {"id":"chatcmpl-s1","object":"chat.completion.chunk",'
            '"choices":[{"index":0,"delta":{"content":"world"},"finish_reason":"stop"}],'
            '"usage":{"prompt_tokens":8,"completion_tokens":2,"total_tokens":10}}\n\n'
            "data: [DONE]\n"
        )
        interaction = (
            openai_pact.given("OpenAI streaming API is available")
            .upon_receiving("a streaming chat completion request")
            .with_request(
                "POST",
                "/v1/chat/completions",
                headers={"Content-Type": "application/json", "Authorization": "Bearer dummy"},
                body={
                    "model": Like("gpt-3.5-turbo"),
                    "messages": EachLike({"role": Like("user"), "content": Like("Hello")}),
                    "stream": True,
                },
            )
            .will_respond_with(
                200,
                headers={"Content-Type": "text/event-stream; charset=utf-8"},
                body=sse,
            )
        )
        transport = PactHttpTransport(interaction)
        adapter = OpenAIAdapter(api_key="dummy-openai", model="gpt-3.5-turbo", transport=transport)
        try:
            chunks = [c async for c in adapter.stream([{"role": "user", "content": "Hello"}])]
            assert transport.verified
            assert "".join(c.delta for c in chunks) == "Hello world"
        finally:
            await adapter.close()

    async def test_chat_completion_tool_calling_contract(self, openai_pact: PactBuilder) -> None:
        interaction = (
            openai_pact.given("OpenAI tool calling is enabled")
            .upon_receiving("a chat completion request with tools")
            .with_request(
                "POST",
                "/v1/chat/completions",
                headers={"Content-Type": "application/json", "Authorization": "Bearer dummy"},
                body={
                    "model": Like("gpt-4o-mini"),
                    "messages": EachLike({"role": Like("user"), "content": Like("Calc ROI")}),
                    "tools": EachLike({"type": "function", "function": {"name": Like("fn")}}),
                },
            )
            .will_respond_with(
                200,
                headers={"Content-Type": "application/json"},
                body={
                    "id": Term(r"^chatcmpl-[A-Za-z0-9_-]+$", "chatcmpl-tool01"),
                    "object": "chat.completion",
                    "model": Like("gpt-4o-mini-2024-07-18"),
                    "choices": EachLike(
                        {
                            "index": Like(0),
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": EachLike(
                                    {
                                        "id": Like("call_001"),
                                        "type": "function",
                                        "function": {
                                            "name": Like("calculate_roi"),
                                            "arguments": Like(
                                                json.dumps({"feature_name": "Feature A"})
                                            ),
                                        },
                                    }
                                ),
                            },
                            "finish_reason": "tool_calls",
                        }
                    ),
                    "usage": {
                        "prompt_tokens": Like(40),
                        "completion_tokens": Like(16),
                        "total_tokens": Like(56),
                    },
                },
            )
        )
        transport = PactHttpTransport(interaction)
        adapter = OpenAIAdapter(api_key="dummy-openai", model="gpt-4o-mini", transport=transport)
        try:
            resp = await adapter.invoke([{"role": "user", "content": "Calc ROI"}], tools=[ROI_TOOL])
            assert transport.verified
            assert resp.tool_calls and resp.tool_calls[0].name == "calculate_roi"
        finally:
            await adapter.close()

    async def test_chat_completion_rate_limit_error_contract(
        self, openai_pact: PactBuilder
    ) -> None:
        interaction = (
            openai_pact.given("OpenAI API rate limit is exceeded")
            .upon_receiving("a chat completion request when rate limited")
            .with_request(
                "POST",
                "/v1/chat/completions",
                headers={"Content-Type": "application/json", "Authorization": "Bearer dummy"},
                body={
                    "model": Like("gpt-3.5-turbo"),
                    "messages": EachLike({"role": Like("user"), "content": Like("test")}),
                },
            )
            .will_respond_with(
                429,
                headers={"Content-Type": "application/json", "Retry-After": "0.01"},
                body={
                    "error": {
                        "message": Like("Rate limit exceeded"),
                        "type": Like("rate_limit_error"),
                        "code": Like("rate_limit_exceeded"),
                    }
                },
            )
        )
        transport = PactHttpTransport(interaction)
        adapter = OpenAIAdapter(
            api_key="dummy-openai", model="gpt-3.5-turbo", max_retries=1, transport=transport
        )
        try:
            with pytest.raises(RateLimitError):
                await adapter.invoke([{"role": "user", "content": "test"}])
            assert transport.verified
        finally:
            await adapter.close()

    async def test_chat_completion_invalid_model_error_contract(
        self, openai_pact: PactBuilder
    ) -> None:
        interaction = (
            openai_pact.given("Requested OpenAI model does not exist")
            .upon_receiving("a chat completion request with invalid model")
            .with_request(
                "POST",
                "/v1/chat/completions",
                headers={"Content-Type": "application/json", "Authorization": "Bearer dummy"},
                body={
                    "model": "gpt-999-nonexistent",
                    "messages": EachLike({"role": Like("user"), "content": Like("test")}),
                },
            )
            .will_respond_with(
                404,
                headers={"Content-Type": "application/json"},
                body={
                    "error": {
                        "message": Like("The model `gpt-999-nonexistent` does not exist"),
                        "type": "invalid_request_error",
                        "code": "model_not_found",
                    }
                },
            )
        )
        transport = PactHttpTransport(interaction)
        adapter = OpenAIAdapter(
            api_key="dummy-openai", model="gpt-999-nonexistent", transport=transport
        )
        try:
            with pytest.raises(ModelError, match="404"):
                await adapter.invoke([{"role": "user", "content": "test"}])
            assert transport.verified
        finally:
            await adapter.close()

    async def test_chat_completion_auth_error_contract(self, openai_pact: PactBuilder) -> None:
        interaction = (
            openai_pact.given("OpenAI rejects invalid bearer credentials")
            .upon_receiving("a chat completion request with invalid credentials")
            .with_request(
                "POST",
                "/v1/chat/completions",
                headers={"Content-Type": "application/json", "Authorization": "Bearer dummy"},
                body={
                    "model": Like("gpt-3.5-turbo"),
                    "messages": EachLike({"role": Like("user"), "content": Like("test")}),
                },
            )
            .will_respond_with(
                401,
                headers={"Content-Type": "application/json"},
                body={
                    "error": {
                        "message": Like("Incorrect API key provided"),
                        "type": "invalid_request_error",
                        "code": "invalid_api_key",
                    }
                },
            )
        )
        transport = PactHttpTransport(interaction)
        adapter = OpenAIAdapter(api_key="dummy-openai", model="gpt-3.5-turbo", transport=transport)
        try:
            with pytest.raises(ModelError, match="401"):
                await adapter.invoke([{"role": "user", "content": "test"}])
            assert transport.verified
        finally:
            await adapter.close()

    async def test_embeddings_contract_and_error(self, openai_pact: PactBuilder) -> None:
        interaction = (
            openai_pact.given("OpenAI embeddings endpoint is available")
            .upon_receiving("an embeddings generation request")
            .with_request(
                "POST",
                "/v1/embeddings",
                headers={"Content-Type": "application/json", "Authorization": "Bearer dummy"},
                body={
                    "model": Like("text-embedding-3-small"),
                    "input": EachLike(Like("Hello world")),
                },
            )
            .will_respond_with(
                200,
                headers={"Content-Type": "application/json"},
                body={
                    "object": "list",
                    "model": Like("text-embedding-3-small"),
                    "data": EachLike(
                        {
                            "object": "embedding",
                            "index": Like(0),
                            "embedding": EachLike(Like(0.125)),
                        }
                    ),
                    "usage": {"prompt_tokens": Like(2), "total_tokens": Like(2)},
                },
            )
        )
        transport = PactHttpTransport(interaction)
        embedder = OpenAIEmbeddingAdapter(api_key="dummy-openai", transport=transport)
        try:
            vec = await embedder.embed("Hello world")
            assert transport.verified
            assert vec == [0.125]
        finally:
            await embedder.close()

        err_interaction = (
            openai_pact.given("OpenAI embeddings rejects oversized input")
            .upon_receiving("an embeddings request with invalid input")
            .with_request(
                "POST",
                "/v1/embeddings",
                headers={"Content-Type": "application/json", "Authorization": "Bearer dummy"},
                body={"model": Like("text-embedding-3-small"), "input": EachLike(Like("bad"))},
            )
            .will_respond_with(
                400,
                headers={"Content-Type": "application/json"},
                body={"error": {"message": Like("Invalid input"), "type": "invalid_request_error"}},
            )
        )
        bad_transport = PactHttpTransport(err_interaction)
        bad_embedder = OpenAIEmbeddingAdapter(api_key="dummy-openai", transport=bad_transport)
        try:
            with pytest.raises(httpx.HTTPStatusError):
                await bad_embedder.embed("bad")
            assert bad_transport.verified
        finally:
            await bad_embedder.close()
