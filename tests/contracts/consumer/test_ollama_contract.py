"""Pact v3 consumer contract tests for OllamaModelAdapter (/api/chat, W2-03)."""

from __future__ import annotations

import json

import pytest

from product_value_system.adapters.model_adapter import ModelError, RateLimitError
from product_value_system.adapters.ollama_adapter import OllamaAdapter
from tests.contracts.pact_dsl import EachLike, Like, PactBuilder, PactHttpTransport
from tests.fixtures.sample_prompts import ROI_TOOL

pytestmark = [pytest.mark.contract, pytest.mark.contract_consumer, pytest.mark.ollama]

_BASE_URL = "http://localhost:11434"


class TestOllamaConsumerContract:
    """Consumer-driven Pact v3 contracts for Ollama local/self-hosted ``/api/chat`` API."""

    async def test_local_chat_completion_contract(self, ollama_pact: PactBuilder) -> None:
        interaction = (
            ollama_pact.given("Ollama daemon is running with llama3.2 pulled")
            .upon_receiving("a non-streaming Ollama chat request")
            .with_request(
                "POST",
                "/api/chat",
                headers={"Content-Type": "application/json"},
                body={
                    "model": Like("llama3.2"),
                    "messages": EachLike({"role": Like("user"), "content": Like("Hello")}),
                    "stream": False,
                    "options": {"temperature": Like(0.0)},
                },
            )
            .will_respond_with(
                200,
                headers={"Content-Type": "application/json"},
                body={
                    "model": Like("llama3.2"),
                    "message": {"role": "assistant", "content": Like("Hello from Ollama.")},
                    "done": True,
                    "done_reason": Like("stop"),
                    "prompt_eval_count": Like(12),
                    "eval_count": Like(5),
                },
            )
        )
        transport = PactHttpTransport(interaction)
        adapter = OllamaAdapter(model="llama3.2", base_url=_BASE_URL, transport=transport)
        try:
            resp = await adapter.invoke([{"role": "user", "content": "Hello"}], temperature=0.0)
            assert transport.verified
            assert resp.content == "Hello from Ollama."
            assert resp.usage is not None and resp.usage.total_tokens == 17
            assert adapter.calculate_cost(resp.usage) == 0.0
        finally:
            await adapter.close()

    async def test_ndjson_streaming_contract(self, ollama_pact: PactBuilder) -> None:
        ndjson = (
            json.dumps(
                {
                    "model": "llama3.2",
                    "message": {"role": "assistant", "content": "Local "},
                    "done": False,
                }
            )
            + "\n"
            + json.dumps(
                {
                    "model": "llama3.2",
                    "message": {"role": "assistant", "content": "LLM"},
                    "done": True,
                    "done_reason": "stop",
                    "prompt_eval_count": 9,
                    "eval_count": 3,
                }
            )
            + "\n"
        )
        interaction = (
            ollama_pact.given("Ollama daemon supports NDJSON streaming")
            .upon_receiving("a streaming Ollama chat request")
            .with_request(
                "POST",
                "/api/chat",
                headers={"Content-Type": "application/json"},
                body={
                    "model": Like("llama3.2"),
                    "messages": EachLike({"role": Like("user"), "content": Like("Stream")}),
                    "stream": True,
                },
            )
            .will_respond_with(
                200,
                headers={"Content-Type": "application/x-ndjson"},
                body=ndjson,
            )
        )
        transport = PactHttpTransport(interaction)
        adapter = OllamaAdapter(model="llama3.2", base_url=_BASE_URL, transport=transport)
        try:
            chunks = [c async for c in adapter.stream([{"role": "user", "content": "Stream"}])]
            assert transport.verified
            assert "".join(c.delta for c in chunks) == "Local LLM"
            assert chunks[-1].usage is not None and chunks[-1].usage.total_tokens == 12
        finally:
            await adapter.close()

    async def test_tool_calling_contract(self, ollama_pact: PactBuilder) -> None:
        interaction = (
            ollama_pact.given("Ollama model supports native tool calling")
            .upon_receiving("an Ollama chat request with tools")
            .with_request(
                "POST",
                "/api/chat",
                headers={"Content-Type": "application/json"},
                body={
                    "model": Like("llama3.2"),
                    "messages": EachLike({"role": Like("user"), "content": Like("ROI")}),
                    "stream": False,
                    "tools": EachLike({"type": "function", "function": {"name": Like("fn")}}),
                },
            )
            .will_respond_with(
                200,
                headers={"Content-Type": "application/json"},
                body={
                    "model": Like("llama3.2"),
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": EachLike(
                            {
                                "function": {
                                    "name": Like("calculate_roi"),
                                    "arguments": Like({"feature_name": "Feature A"}),
                                }
                            }
                        ),
                    },
                    "done": True,
                    "prompt_eval_count": Like(35),
                    "eval_count": Like(14),
                },
            )
        )
        transport = PactHttpTransport(interaction)
        adapter = OllamaAdapter(model="llama3.2", base_url=_BASE_URL, transport=transport)
        try:
            resp = await adapter.invoke([{"role": "user", "content": "ROI"}], tools=[ROI_TOOL])
            assert transport.verified
            assert resp.tool_calls and resp.tool_calls[0].name == "calculate_roi"
        finally:
            await adapter.close()

    async def test_authenticated_gateway_bearer_contract(self, ollama_pact: PactBuilder) -> None:
        interaction = (
            ollama_pact.given("Self-hosted Ollama gateway requires bearer authentication")
            .upon_receiving("an authenticated Ollama chat request")
            .with_request(
                "POST",
                "/api/chat",
                headers={"Content-Type": "application/json", "Authorization": "Bearer dummy"},
                body={
                    "model": Like("mistral"),
                    "messages": EachLike({"role": Like("user"), "content": Like("Ping")}),
                    "stream": False,
                },
            )
            .will_respond_with(
                200,
                headers={"Content-Type": "application/json"},
                body={
                    "model": Like("mistral"),
                    "message": {"role": "assistant", "content": Like("Pong")},
                    "done": True,
                    "prompt_eval_count": Like(5),
                    "eval_count": Like(2),
                },
            )
        )
        transport = PactHttpTransport(interaction)
        adapter = OllamaAdapter(
            model="mistral", base_url=_BASE_URL, api_key="dummy-ollama", transport=transport
        )
        try:
            resp = await adapter.invoke([{"role": "user", "content": "Ping"}])
            assert transport.verified
            assert resp.content == "Pong"
        finally:
            await adapter.close()

    async def test_rate_limit_error_contract(self, ollama_pact: PactBuilder) -> None:
        interaction = (
            ollama_pact.given("Ollama proxy rate limit is exceeded")
            .upon_receiving("an Ollama chat request when rate limited")
            .with_request(
                "POST",
                "/api/chat",
                headers={"Content-Type": "application/json"},
                body={
                    "model": Like("llama3.2"),
                    "messages": EachLike({"role": Like("user"), "content": Like("test")}),
                    "stream": False,
                },
            )
            .will_respond_with(
                429,
                headers={"Content-Type": "application/json", "Retry-After": "0.01"},
                body={"error": Like("rate limit exceeded")},
            )
        )
        transport = PactHttpTransport(interaction)
        adapter = OllamaAdapter(
            model="llama3.2", base_url=_BASE_URL, max_retries=1, transport=transport
        )
        try:
            with pytest.raises(RateLimitError):
                await adapter.invoke([{"role": "user", "content": "test"}])
            assert transport.verified
        finally:
            await adapter.close()

    async def test_model_not_found_error_contract(self, ollama_pact: PactBuilder) -> None:
        interaction = (
            ollama_pact.given("Requested Ollama model is not pulled locally")
            .upon_receiving("an Ollama chat request for missing model")
            .with_request(
                "POST",
                "/api/chat",
                headers={"Content-Type": "application/json"},
                body={
                    "model": "nonexistent-model:latest",
                    "messages": EachLike({"role": Like("user"), "content": Like("test")}),
                    "stream": False,
                },
            )
            .will_respond_with(
                404,
                headers={"Content-Type": "application/json"},
                body={"error": Like("model 'nonexistent-model:latest' not found")},
            )
        )
        transport = PactHttpTransport(interaction)
        adapter = OllamaAdapter(
            model="nonexistent-model:latest", base_url=_BASE_URL, transport=transport
        )
        try:
            with pytest.raises(ModelError, match="404|not found"):
                await adapter.invoke([{"role": "user", "content": "test"}])
            assert transport.verified
        finally:
            await adapter.close()
