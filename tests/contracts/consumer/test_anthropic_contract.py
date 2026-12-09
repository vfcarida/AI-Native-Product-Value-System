"""Pact v3 consumer contract tests for AnthropicModelAdapter (W2-03)."""

from __future__ import annotations

import pytest

from product_value_system.adapters.anthropic_adapter import AnthropicAdapter
from product_value_system.adapters.model_adapter import ModelError, RateLimitError
from tests.contracts.pact_dsl import EachLike, Like, PactBuilder, PactHttpTransport, Term
from tests.fixtures.sample_prompts import LARGE_SYSTEM_PROMPT, ROI_TOOL

pytestmark = [pytest.mark.contract, pytest.mark.contract_consumer, pytest.mark.anthropic]

_BASE_HEADERS = {
    "Content-Type": "application/json",
    "anthropic-version": "2023-06-01",
    "x-api-key": "dummy",
}


class TestAnthropicConsumerContract:
    """Consumer-driven Pact v3 contracts for Anthropic Messages API (2023-06-01)."""

    async def test_messages_completion_contract(self, anthropic_pact: PactBuilder) -> None:
        interaction = (
            anthropic_pact.given("Anthropic Messages API is available")
            .upon_receiving("a messages completion request")
            .with_request(
                "POST",
                "/v1/messages",
                headers=_BASE_HEADERS,
                body={
                    "model": Like("claude-3-5-haiku-20241022"),
                    "max_tokens": Like(64),
                    "messages": EachLike({"role": Like("user"), "content": Like("Hello")}),
                },
            )
            .will_respond_with(
                200,
                headers={"Content-Type": "application/json"},
                body={
                    "id": Term(r"^msg_[A-Za-z0-9_-]+$", "msg_pact001"),
                    "type": "message",
                    "role": "assistant",
                    "model": Like("claude-3-5-haiku-20241022"),
                    "content": EachLike({"type": "text", "text": Like("Hello from Claude.")}),
                    "stop_reason": Like("end_turn"),
                    "usage": {"input_tokens": Like(12), "output_tokens": Like(5)},
                },
            )
        )
        transport = PactHttpTransport(interaction)
        async with AnthropicAdapter(
            api_key="dummy-anthropic", model="claude-3-5-haiku-20241022", transport=transport
        ) as adapter:
            text = await adapter.chat([{"role": "user", "content": "Hello"}], max_tokens=64)
            assert transport.verified
            assert text == "Hello from Claude."

    async def test_messages_streaming_contract(self, anthropic_pact: PactBuilder) -> None:
        sse = (
            "event: message_start\n"
            'data: {"type":"message_start","message":{"id":"msg_s1",'
            '"usage":{"input_tokens":8,"output_tokens":0}}}\n\n'
            "event: content_block_delta\n"
            'data: {"type":"content_block_delta","index":0,'
            '"delta":{"type":"text_delta","text":"Hi "}}\n\n'
            "event: content_block_delta\n"
            'data: {"type":"content_block_delta","index":0,'
            '"delta":{"type":"text_delta","text":"there"}}\n\n'
            "event: message_delta\n"
            'data: {"type":"message_delta","delta":{"stop_reason":"end_turn"},'
            '"usage":{"output_tokens":2}}\n\n'
            "event: message_stop\n"
            'data: {"type":"message_stop"}\n'
        )
        interaction = (
            anthropic_pact.given("Anthropic streaming API is available")
            .upon_receiving("a streaming messages request")
            .with_request(
                "POST",
                "/v1/messages",
                headers=_BASE_HEADERS,
                body={
                    "model": Like("claude-3-5-haiku-20241022"),
                    "stream": True,
                    "messages": EachLike({"role": Like("user"), "content": Like("Hi")}),
                },
            )
            .will_respond_with(
                200,
                headers={"Content-Type": "text/event-stream; charset=utf-8"},
                body=sse,
            )
        )
        transport = PactHttpTransport(interaction)
        async with AnthropicAdapter(
            api_key="dummy-anthropic", model="claude-3-5-haiku-20241022", transport=transport
        ) as adapter:
            chunks = [c async for c in adapter.stream([{"role": "user", "content": "Hi"}])]
            assert transport.verified
            assert "".join(c.delta for c in chunks) == "Hi there"

    async def test_messages_tool_use_contract(self, anthropic_pact: PactBuilder) -> None:
        interaction = (
            anthropic_pact.given("Anthropic tool use is enabled")
            .upon_receiving("a messages request with tools")
            .with_request(
                "POST",
                "/v1/messages",
                headers=_BASE_HEADERS,
                body={
                    "model": Like("claude-3-5-haiku-20241022"),
                    "tools": EachLike({"name": Like("calculate_roi"), "input_schema": Like({})}),
                    "messages": EachLike({"role": Like("user"), "content": Like("Calc ROI")}),
                },
            )
            .will_respond_with(
                200,
                headers={"Content-Type": "application/json"},
                body={
                    "id": Term(r"^msg_[A-Za-z0-9_-]+$", "msg_tool01"),
                    "type": "message",
                    "role": "assistant",
                    "model": Like("claude-3-5-haiku-20241022"),
                    "content": EachLike(
                        {
                            "type": "tool_use",
                            "id": Like("toolu_001"),
                            "name": Like("calculate_roi"),
                            "input": Like({"feature_name": "Feature A"}),
                        }
                    ),
                    "stop_reason": "tool_use",
                    "usage": {"input_tokens": Like(55), "output_tokens": Like(20)},
                },
            )
        )
        transport = PactHttpTransport(interaction)
        async with AnthropicAdapter(
            api_key="dummy-anthropic", model="claude-3-5-haiku-20241022", transport=transport
        ) as adapter:
            resp = await adapter.invoke([{"role": "user", "content": "Calc ROI"}], tools=[ROI_TOOL])
            assert transport.verified
            assert resp.tool_calls and resp.tool_calls[0].name == "calculate_roi"

    async def test_messages_prompt_caching_contract(self, anthropic_pact: PactBuilder) -> None:
        interaction = (
            anthropic_pact.given("Anthropic ephemeral prompt caching is enabled")
            .upon_receiving("a messages request with cache_control breakpoints")
            .with_request(
                "POST",
                "/v1/messages",
                headers={**_BASE_HEADERS, "anthropic-beta": "prompt-caching-2024-07-31"},
                body={
                    "model": Like("claude-3-5-haiku-20241022"),
                    "system": EachLike(
                        {
                            "type": "text",
                            "text": Like("rubric"),
                            "cache_control": {"type": "ephemeral"},
                        }
                    ),
                    "messages": EachLike({"role": Like("user"), "content": Like("Evaluate")}),
                },
            )
            .will_respond_with(
                200,
                headers={"Content-Type": "application/json"},
                body={
                    "id": Term(r"^msg_[A-Za-z0-9_-]+$", "msg_cache01"),
                    "type": "message",
                    "role": "assistant",
                    "model": Like("claude-3-5-haiku-20241022"),
                    "content": EachLike({"type": "text", "text": Like("Cached ok")}),
                    "stop_reason": "end_turn",
                    "usage": {
                        "input_tokens": Like(30),
                        "cache_creation_input_tokens": Like(0),
                        "cache_read_input_tokens": Like(5200),
                        "output_tokens": Like(4),
                    },
                },
            )
        )
        transport = PactHttpTransport(interaction)
        async with AnthropicAdapter(
            api_key="dummy-anthropic",
            model="claude-3-5-haiku-20241022",
            enable_caching=True,
            transport=transport,
        ) as adapter:
            resp = await adapter.invoke(
                [
                    {"role": "system", "content": LARGE_SYSTEM_PROMPT},
                    {"role": "user", "content": "Evaluate"},
                ]
            )
            assert transport.verified
            assert resp.usage is not None and resp.usage.cache_read_tokens == 5200

    async def test_messages_rate_limit_error_contract(self, anthropic_pact: PactBuilder) -> None:
        interaction = (
            anthropic_pact.given("Anthropic API rate limit is exceeded")
            .upon_receiving("a messages request when rate limited")
            .with_request(
                "POST",
                "/v1/messages",
                headers=_BASE_HEADERS,
                body={
                    "model": Like("claude-3-5-haiku-20241022"),
                    "messages": EachLike({"role": Like("user"), "content": Like("test")}),
                },
            )
            .will_respond_with(
                429,
                headers={"Content-Type": "application/json", "retry-after": "0.01"},
                body={
                    "type": "error",
                    "error": {
                        "type": "rate_limit_error",
                        "message": Like("Rate limit exceeded"),
                    },
                },
            )
        )
        transport = PactHttpTransport(interaction)
        async with AnthropicAdapter(
            api_key="dummy-anthropic",
            model="claude-3-5-haiku-20241022",
            max_retries=1,
            transport=transport,
        ) as adapter:
            with pytest.raises(RateLimitError):
                await adapter.invoke([{"role": "user", "content": "test"}])
            assert transport.verified

    async def test_messages_invalid_model_and_auth_contracts(
        self, anthropic_pact: PactBuilder
    ) -> None:
        not_found = (
            anthropic_pact.given("Requested Anthropic model does not exist")
            .upon_receiving("a messages request with invalid model")
            .with_request(
                "POST",
                "/v1/messages",
                headers=_BASE_HEADERS,
                body={
                    "model": "claude-999-nonexistent",
                    "messages": EachLike({"role": Like("user"), "content": Like("test")}),
                },
            )
            .will_respond_with(
                404,
                headers={"Content-Type": "application/json"},
                body={
                    "type": "error",
                    "error": {"type": "not_found_error", "message": Like("model not found")},
                },
            )
        )
        t404 = PactHttpTransport(not_found)
        async with AnthropicAdapter(
            api_key="dummy-anthropic", model="claude-999-nonexistent", transport=t404
        ) as adapter:
            with pytest.raises(ModelError, match="not found"):
                await adapter.invoke([{"role": "user", "content": "test"}])
            assert t404.verified

    async def test_messages_auth_error_and_embed_unsupported(
        self, anthropic_pact: PactBuilder
    ) -> None:
        unauth = (
            anthropic_pact.given("Anthropic rejects invalid x-api-key header")
            .upon_receiving("a messages request with invalid credentials")
            .with_request(
                "POST",
                "/v1/messages",
                headers=_BASE_HEADERS,
                body={
                    "model": Like("claude-3-5-haiku-20241022"),
                    "messages": EachLike({"role": Like("user"), "content": Like("test")}),
                },
            )
            .will_respond_with(
                401,
                headers={"Content-Type": "application/json"},
                body={
                    "type": "error",
                    "error": {
                        "type": "authentication_error",
                        "message": Like("invalid x-api-key"),
                    },
                },
            )
        )
        t401 = PactHttpTransport(unauth)
        async with AnthropicAdapter(
            api_key="dummy-anthropic", model="claude-3-5-haiku-20241022", transport=t401
        ) as adapter:
            with pytest.raises(ModelError, match="x-api-key|authentication"):
                await adapter.invoke([{"role": "user", "content": "test"}])
            assert t401.verified
            with pytest.raises(NotImplementedError):
                await adapter.embed("Hello")
