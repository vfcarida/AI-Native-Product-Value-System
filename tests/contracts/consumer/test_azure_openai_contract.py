"""Pact v3 consumer contract tests for AzureOpenAIModelAdapter (W2-03)."""

from __future__ import annotations

import json

import pytest

from product_value_system.adapters.azure_openai_adapter import AzureOpenAIAdapter
from product_value_system.adapters.model_adapter import ModelError, RateLimitError
from tests.contracts.pact_dsl import EachLike, Like, PactBuilder, PactHttpTransport, Term
from tests.fixtures.sample_prompts import ROI_TOOL

pytestmark = [pytest.mark.contract, pytest.mark.contract_consumer, pytest.mark.azure_openai]

_ENDPOINT = "https://pvs-demo.openai.azure.com"
_DEPLOYMENT = "gpt-4o-deploy"
_API_VERSION = "2024-10-21"
_CHAT_PATH = f"/openai/deployments/{_DEPLOYMENT}/chat/completions"


class TestAzureOpenAIConsumerContract:
    """Consumer-driven Pact v3 contracts for Azure OpenAI deployment REST API."""

    async def test_deployment_chat_completion_api_key_contract(
        self, azure_openai_pact: PactBuilder
    ) -> None:
        interaction = (
            azure_openai_pact.given("Azure OpenAI deployment is available")
            .upon_receiving("a deployment chat completion request with api-key header")
            .with_request(
                "POST",
                _CHAT_PATH,
                query={"api-version": _API_VERSION},
                headers={"Content-Type": "application/json", "api-key": "dummy"},
                body={
                    "messages": EachLike({"role": Like("user"), "content": Like("Hello")}),
                    "temperature": Like(0.0),
                },
            )
            .will_respond_with(
                200,
                headers={"Content-Type": "application/json"},
                body={
                    "id": Term(r"^chatcmpl-[A-Za-z0-9_-]+$", "chatcmpl-az001"),
                    "object": "chat.completion",
                    "model": Like("gpt-4o"),
                    "choices": EachLike(
                        {
                            "index": Like(0),
                            "message": {
                                "role": "assistant",
                                "content": Like("Hello from Azure OpenAI."),
                            },
                            "finish_reason": Like("stop"),
                        }
                    ),
                    "usage": {
                        "prompt_tokens": Like(11),
                        "completion_tokens": Like(6),
                        "total_tokens": Like(17),
                    },
                },
            )
        )
        transport = PactHttpTransport(interaction)
        adapter = AzureOpenAIAdapter(
            endpoint=_ENDPOINT,
            deployment=_DEPLOYMENT,
            api_key="dummy-azure",
            api_version=_API_VERSION,
            transport=transport,
        )
        try:
            resp = await adapter.invoke([{"role": "user", "content": "Hello"}], temperature=0.0)
            assert transport.verified
            assert resp.content == "Hello from Azure OpenAI."
        finally:
            await adapter.close()

    async def test_deployment_chat_entra_id_bearer_contract(
        self, azure_openai_pact: PactBuilder
    ) -> None:
        interaction = (
            azure_openai_pact.given("Azure OpenAI accepts Microsoft Entra ID bearer tokens")
            .upon_receiving("a deployment chat completion request with Entra ID token")
            .with_request(
                "POST",
                _CHAT_PATH,
                query={"api-version": _API_VERSION},
                headers={"Content-Type": "application/json", "Authorization": "Bearer dummy"},
                body={"messages": EachLike({"role": Like("user"), "content": Like("Hello")})},
            )
            .will_respond_with(
                200,
                headers={"Content-Type": "application/json"},
                body={
                    "id": Term(r"^chatcmpl-[A-Za-z0-9_-]+$", "chatcmpl-azad01"),
                    "model": Like("gpt-4o"),
                    "choices": EachLike(
                        {
                            "index": Like(0),
                            "message": {"role": "assistant", "content": Like("Entra OK")},
                            "finish_reason": "stop",
                        }
                    ),
                    "usage": {
                        "prompt_tokens": Like(8),
                        "completion_tokens": Like(2),
                        "total_tokens": Like(10),
                    },
                },
            )
        )
        transport = PactHttpTransport(interaction)
        adapter = AzureOpenAIAdapter(
            endpoint=_ENDPOINT,
            deployment=_DEPLOYMENT,
            azure_ad_token="dummy-entra-token",
            api_version=_API_VERSION,
            transport=transport,
        )
        try:
            resp = await adapter.invoke([{"role": "user", "content": "Hello"}])
            assert transport.verified
            assert resp.content == "Entra OK"
        finally:
            await adapter.close()

    async def test_deployment_streaming_contract(self, azure_openai_pact: PactBuilder) -> None:
        sse = (
            'data: {"id":"chatcmpl-azs","choices":[{"delta":{"content":"Az "},'
            '"finish_reason":null}]}\n\n'
            'data: {"id":"chatcmpl-azs","choices":[{"delta":{"content":"stream"},'
            '"finish_reason":"stop"}],'
            '"usage":{"prompt_tokens":6,"completion_tokens":2,"total_tokens":8}}\n\n'
            "data: [DONE]\n"
        )
        interaction = (
            azure_openai_pact.given("Azure OpenAI streaming is enabled")
            .upon_receiving("a streaming deployment chat completion request")
            .with_request(
                "POST",
                _CHAT_PATH,
                query={"api-version": _API_VERSION},
                headers={"Content-Type": "application/json", "api-key": "dummy"},
                body={
                    "messages": EachLike({"role": Like("user"), "content": Like("Stream")}),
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
        adapter = AzureOpenAIAdapter(
            endpoint=_ENDPOINT,
            deployment=_DEPLOYMENT,
            api_key="dummy-azure",
            api_version=_API_VERSION,
            transport=transport,
        )
        try:
            chunks = [c async for c in adapter.stream([{"role": "user", "content": "Stream"}])]
            assert transport.verified
            assert "".join(c.delta for c in chunks) == "Az stream"
        finally:
            await adapter.close()

    async def test_deployment_tool_calling_contract(self, azure_openai_pact: PactBuilder) -> None:
        interaction = (
            azure_openai_pact.given("Azure OpenAI deployment supports function calling")
            .upon_receiving("a deployment chat request with tools")
            .with_request(
                "POST",
                _CHAT_PATH,
                query={"api-version": _API_VERSION},
                headers={"Content-Type": "application/json", "api-key": "dummy"},
                body={
                    "messages": EachLike({"role": Like("user"), "content": Like("ROI")}),
                    "tools": EachLike({"type": "function", "function": {"name": Like("fn")}}),
                },
            )
            .will_respond_with(
                200,
                headers={"Content-Type": "application/json"},
                body={
                    "id": Term(r"^chatcmpl-[A-Za-z0-9_-]+$", "chatcmpl-azt01"),
                    "model": Like("gpt-4o"),
                    "choices": EachLike(
                        {
                            "index": Like(0),
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": EachLike(
                                    {
                                        "id": Like("call_az_1"),
                                        "type": "function",
                                        "function": {
                                            "name": Like("calculate_roi"),
                                            "arguments": Like(json.dumps({"cost_usd": 10000})),
                                        },
                                    }
                                ),
                            },
                            "finish_reason": "tool_calls",
                        }
                    ),
                    "usage": {
                        "prompt_tokens": Like(40),
                        "completion_tokens": Like(15),
                        "total_tokens": Like(55),
                    },
                },
            )
        )
        transport = PactHttpTransport(interaction)
        adapter = AzureOpenAIAdapter(
            endpoint=_ENDPOINT,
            deployment=_DEPLOYMENT,
            api_key="dummy-azure",
            api_version=_API_VERSION,
            transport=transport,
        )
        try:
            resp = await adapter.invoke([{"role": "user", "content": "ROI"}], tools=[ROI_TOOL])
            assert transport.verified
            assert resp.tool_calls and resp.tool_calls[0].name == "calculate_roi"
        finally:
            await adapter.close()

    async def test_deployment_rate_limit_error_contract(
        self, azure_openai_pact: PactBuilder
    ) -> None:
        interaction = (
            azure_openai_pact.given("Azure OpenAI deployment quota is exceeded")
            .upon_receiving("a deployment chat request when rate limited")
            .with_request(
                "POST",
                _CHAT_PATH,
                query={"api-version": _API_VERSION},
                headers={"Content-Type": "application/json", "api-key": "dummy"},
                body={"messages": EachLike({"role": Like("user"), "content": Like("test")})},
            )
            .will_respond_with(
                429,
                headers={"Content-Type": "application/json", "Retry-After": "0.01"},
                body={"error": {"code": "429", "message": Like("Requests throttled")}},
            )
        )
        transport = PactHttpTransport(interaction)
        adapter = AzureOpenAIAdapter(
            endpoint=_ENDPOINT,
            deployment=_DEPLOYMENT,
            api_key="dummy-azure",
            api_version=_API_VERSION,
            max_retries=1,
            transport=transport,
        )
        try:
            with pytest.raises(RateLimitError):
                await adapter.invoke([{"role": "user", "content": "test"}])
            assert transport.verified
        finally:
            await adapter.close()

    async def test_deployment_not_found_error_contract(
        self, azure_openai_pact: PactBuilder
    ) -> None:
        missing_path = "/openai/deployments/missing-deploy/chat/completions"
        interaction = (
            azure_openai_pact.given("Azure OpenAI deployment does not exist")
            .upon_receiving("a chat request for a missing deployment")
            .with_request(
                "POST",
                missing_path,
                query={"api-version": _API_VERSION},
                headers={"Content-Type": "application/json", "api-key": "dummy"},
                body={"messages": EachLike({"role": Like("user"), "content": Like("test")})},
            )
            .will_respond_with(
                404,
                headers={"Content-Type": "application/json"},
                body={
                    "error": {
                        "code": "DeploymentNotFound",
                        "message": Like("The API deployment for this resource does not exist."),
                    }
                },
            )
        )
        transport = PactHttpTransport(interaction)
        adapter = AzureOpenAIAdapter(
            endpoint=_ENDPOINT,
            deployment="missing-deploy",
            api_key="dummy-azure",
            api_version=_API_VERSION,
            transport=transport,
        )
        try:
            with pytest.raises(ModelError, match="404|DeploymentNotFound"):
                await adapter.invoke([{"role": "user", "content": "test"}])
            assert transport.verified
        finally:
            await adapter.close()
