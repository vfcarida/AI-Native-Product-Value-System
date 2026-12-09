"""Pact v3 consumer contract tests for AWS BedrockAdapter (Converse API, W2-03)."""

from __future__ import annotations

import pytest

from product_value_system.adapters.bedrock_adapter import BedrockAdapter
from product_value_system.adapters.model_adapter import (
    Message,
    ModelError,
    NetworkError,
    RateLimitError,
    Role,
)
from tests.contracts.pact_dsl import EachLike, Like, PactBedrockClient, PactBuilder
from tests.fixtures.sample_prompts import ROI_TOOL

pytestmark = [pytest.mark.contract, pytest.mark.contract_consumer, pytest.mark.bedrock]

_MODEL_ID = "anthropic.claude-3-5-sonnet-20241022-v2:0"
_CONVERSE_PATH = f"/model/{_MODEL_ID}/converse"
_STREAM_PATH = f"/model/{_MODEL_ID}/converse-stream"


class TestBedrockConsumerContract:
    """Consumer-driven Pact v3 contracts for Amazon Bedrock Runtime Converse API."""

    async def test_converse_completion_contract(self, bedrock_pact: PactBuilder) -> None:
        interaction = (
            bedrock_pact.given("AWS Bedrock Runtime Converse API is available")
            .upon_receiving("a Bedrock converse completion request")
            .with_request(
                "POST",
                _CONVERSE_PATH,
                body={
                    "modelId": Like(_MODEL_ID),
                    "messages": EachLike(
                        {"role": Like("user"), "content": EachLike({"text": Like("Hello")})}
                    ),
                    "inferenceConfig": {"temperature": Like(0.0), "maxTokens": Like(64)},
                },
            )
            .will_respond_with(
                200,
                body={
                    "output": {
                        "message": {
                            "role": "assistant",
                            "content": EachLike({"text": Like("Hello from Bedrock.")}),
                        }
                    },
                    "stopReason": Like("end_turn"),
                    "usage": {
                        "inputTokens": Like(14),
                        "outputTokens": Like(6),
                        "totalTokens": Like(20),
                    },
                },
            )
        )
        client = PactBedrockClient(interaction)
        adapter = BedrockAdapter(model=_MODEL_ID, region_name="us-east-1", client=client)
        resp = await adapter.invoke(
            [{"role": "user", "content": "Hello"}], temperature=0.0, max_tokens=64
        )
        assert client.verified
        assert resp.content == "Hello from Bedrock."
        assert resp.usage is not None and resp.usage.total_tokens == 20

    async def test_converse_stream_contract(self, bedrock_pact: PactBuilder) -> None:
        interaction = (
            bedrock_pact.given("AWS Bedrock Runtime streaming is available")
            .upon_receiving("a Bedrock converse_stream request")
            .with_request(
                "POST",
                _STREAM_PATH,
                body={
                    "modelId": Like(_MODEL_ID),
                    "messages": EachLike(
                        {"role": Like("user"), "content": EachLike({"text": Like("Count")})}
                    ),
                },
            )
            .will_respond_with(
                200,
                body={
                    "stream": [
                        {"contentBlockDelta": {"delta": {"text": Like("Alpha ")}}},
                        {"contentBlockDelta": {"delta": {"text": Like("Beta")}}},
                        {"messageStop": {"stopReason": Like("end_turn")}},
                    ]
                },
            )
        )
        client = PactBedrockClient(interaction)
        adapter = BedrockAdapter(model=_MODEL_ID, client=client)
        chunks = [c async for c in adapter.stream([{"role": "user", "content": "Count"}])]
        assert client.verified
        assert "".join(c.delta for c in chunks) == "Alpha Beta"
        assert chunks[-1].finish_reason == "end_turn"

    async def test_converse_prompt_caching_contract(self, bedrock_pact: PactBuilder) -> None:
        interaction = (
            bedrock_pact.given("AWS Bedrock prompt caching cachePoint is enabled")
            .upon_receiving("a Bedrock converse request with cachePoint")
            .with_request(
                "POST",
                _CONVERSE_PATH,
                body={
                    "modelId": Like(_MODEL_ID),
                    "system": [
                        {"text": Like("System instructions")},
                        {"cachePoint": {"type": "default"}},
                    ],
                    "messages": EachLike(
                        {"role": Like("user"), "content": EachLike({"text": Like("Evaluate")})}
                    ),
                },
            )
            .will_respond_with(
                200,
                body={
                    "output": {"message": {"role": "assistant", "content": [{"text": "Cached"}]}},
                    "stopReason": "end_turn",
                    "usage": {
                        "inputTokens": Like(20),
                        "outputTokens": Like(5),
                        "totalTokens": Like(25),
                        "cacheReadInputTokens": Like(2000),
                        "cacheWriteInputTokens": Like(0),
                    },
                },
            )
        )
        client = PactBedrockClient(interaction)
        adapter = BedrockAdapter(model=_MODEL_ID, client=client)
        resp = await adapter.invoke(
            [
                Message(role=Role.SYSTEM, content="System instructions", cache_control=True),
                Message(role=Role.USER, content="Evaluate"),
            ]
        )
        assert client.verified
        assert resp.usage is not None and resp.usage.cache_read_tokens == 2000
        assert adapter.calculate_cost(resp.usage) > 0.0

    async def test_converse_tool_use_contract(self, bedrock_pact: PactBuilder) -> None:
        interaction = (
            bedrock_pact.given("AWS Bedrock Converse tool use is enabled")
            .upon_receiving("a Bedrock converse request with toolConfig")
            .with_request(
                "POST",
                _CONVERSE_PATH,
                body={
                    "modelId": Like(_MODEL_ID),
                    "messages": EachLike(
                        {"role": Like("user"), "content": EachLike({"text": Like("ROI")})}
                    ),
                    "toolConfig": {
                        "tools": EachLike(
                            {
                                "toolSpec": {
                                    "name": Like("calculate_roi"),
                                    "inputSchema": {"json": Like({})},
                                }
                            }
                        )
                    },
                },
            )
            .will_respond_with(
                200,
                body={
                    "output": {
                        "message": {
                            "role": "assistant",
                            "content": EachLike(
                                {
                                    "toolUse": {
                                        "toolUseId": Like("tu_001"),
                                        "name": Like("calculate_roi"),
                                        "input": Like({"feature_name": "Feature A"}),
                                    }
                                }
                            ),
                        }
                    },
                    "stopReason": "tool_use",
                    "usage": {
                        "inputTokens": Like(50),
                        "outputTokens": Like(18),
                        "totalTokens": Like(68),
                    },
                },
            )
        )
        client = PactBedrockClient(interaction)
        adapter = BedrockAdapter(model=_MODEL_ID, client=client)
        resp = await adapter.invoke([{"role": "user", "content": "ROI"}], tools=[ROI_TOOL])
        assert client.verified
        assert resp.tool_calls and resp.tool_calls[0].name == "calculate_roi"

    async def test_converse_throttling_error_contract(self, bedrock_pact: PactBuilder) -> None:
        interaction = (
            bedrock_pact.given("AWS Bedrock rate limit throttles requests")
            .upon_receiving("a Bedrock converse request when throttled")
            .with_request(
                "POST",
                _CONVERSE_PATH,
                body={
                    "modelId": Like(_MODEL_ID),
                    "messages": EachLike(
                        {"role": Like("user"), "content": EachLike({"text": Like("test")})}
                    ),
                },
            )
            .will_respond_with(
                429,
                body={"Error": {"Code": "ThrottlingException", "Message": "Too many requests"}},
            )
        )
        client = PactBedrockClient(interaction)
        adapter = BedrockAdapter(model=_MODEL_ID, max_retries=1, client=client)
        with pytest.raises(RateLimitError):
            await adapter.invoke([{"role": "user", "content": "test"}])
        assert client.verified

    async def test_converse_service_unavailable_and_validation_contracts(
        self, bedrock_pact: PactBuilder
    ) -> None:
        unavail = (
            bedrock_pact.given("AWS Bedrock service is temporarily unavailable")
            .upon_receiving("a Bedrock converse request during outage")
            .with_request(
                "POST",
                _CONVERSE_PATH,
                body={
                    "modelId": Like(_MODEL_ID),
                    "messages": EachLike(
                        {"role": Like("user"), "content": EachLike({"text": Like("test")})}
                    ),
                },
            )
            .will_respond_with(
                503,
                body={
                    "Error": {
                        "Code": "ServiceUnavailableException",
                        "Message": "Service temporarily unavailable",
                    }
                },
            )
        )
        c503 = PactBedrockClient(unavail)
        a503 = BedrockAdapter(model=_MODEL_ID, max_retries=1, client=c503)
        with pytest.raises(NetworkError):
            await a503.invoke([{"role": "user", "content": "test"}])
        assert c503.verified

        invalid = (
            bedrock_pact.given("AWS Bedrock rejects invalid model parameters")
            .upon_receiving("a Bedrock converse request with validation error")
            .with_request(
                "POST",
                _CONVERSE_PATH,
                body={
                    "modelId": Like(_MODEL_ID),
                    "messages": EachLike(
                        {"role": Like("user"), "content": EachLike({"text": Like("bad")})}
                    ),
                },
            )
            .will_respond_with(
                400,
                body={"Error": {"Code": "ValidationException", "Message": "Invalid input payload"}},
            )
        )
        c400 = PactBedrockClient(invalid)
        a400 = BedrockAdapter(model=_MODEL_ID, max_retries=1, client=c400)
        with pytest.raises(ModelError, match="ValidationException"):
            await a400.invoke([{"role": "user", "content": "bad"}])
        assert c400.verified
