"""
Unit tests for AnthropicAdapter (EVO-001).
"""

import json
import os
from typing import Any

import httpx
import pytest

from product_value_system.adapters.anthropic_adapter import (
    AnthropicAdapter,
    ModelError,
    ModelUsage,
    NetworkError,
    RateLimitError,
)
from product_value_system.adapters.model_adapter import (
    Message,
    ModelAdapter,
    Role,
    Tool,
)
from tests.fixtures.mock_sse_server import (
    MockSSEResponse,
    create_anthropic_sse_chunks,
)


class TestAnthropicAdapterInit:
    """Test adapter initialization and protocol compliance."""

    def test_init_with_api_key(self) -> None:
        adapter = AnthropicAdapter(api_key="sk-ant-test123")
        assert adapter.api_key == "sk-ant-test123"
        assert adapter.model == "claude-3-5-sonnet-20241022"
        assert adapter.base_url == "https://api.anthropic.com"

    def test_init_from_env_var(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-env123")
        monkeypatch.setenv("ANTHROPIC_DEFAULT_MODEL", "claude-3-haiku-20240307")
        adapter = AnthropicAdapter()
        assert adapter.api_key == "sk-ant-env123"
        assert adapter.model == "claude-3-haiku-20240307"

    def test_init_missing_key_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        with pytest.raises(ValueError, match="API key required"):
            AnthropicAdapter()

    def test_implements_model_adapter_protocol(self) -> None:
        adapter = AnthropicAdapter(api_key="sk-ant-test123")
        assert isinstance(adapter, ModelAdapter)


class TestAnthropicAdapterInvoke:
    """Test invoke method, retries, tool conversion, and error handling."""

    @pytest.mark.asyncio
    async def test_invoke_success(self) -> None:
        mock_response_data = {
            "id": "msg_123",
            "type": "message",
            "role": "assistant",
            "content": [{"type": "text", "text": "Hello! How can I help?"}],
            "model": "claude-3-5-sonnet-20241022",
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 10, "output_tokens": 8},
        }

        def mock_transport(request: httpx.Request) -> httpx.Response:
            assert request.url.path == "/v1/messages"
            assert request.headers.get("anthropic-version") == "2023-06-01"
            return httpx.Response(200, json=mock_response_data)

        adapter = AnthropicAdapter(
            api_key="sk-ant-test",
            transport=httpx.MockTransport(mock_transport),
        )

        response = await adapter.invoke([{"role": "user", "content": "Hi"}])

        assert response.content == "Hello! How can I help?"
        assert response.finish_reason == "stop"
        assert response.usage is not None
        assert response.usage.prompt_tokens == 10
        assert response.usage.completion_tokens == 8
        assert response.usage.input_tokens == 10
        assert response.usage.output_tokens == 8
        assert response.usage.total_tokens == 18
        assert response.model == "claude-3-5-sonnet-20241022"
        await adapter.close()

    @pytest.mark.asyncio
    async def test_invoke_with_message_dataclasses(self) -> None:
        """Test invoke accepts standard Message dataclasses used by Harness."""
        captured_payload: dict[str, Any] = {}

        def mock_transport(request: httpx.Request) -> httpx.Response:
            nonlocal captured_payload
            captured_payload = json.loads(request.content)
            return httpx.Response(
                200,
                json={
                    "content": [{"type": "text", "text": "Analyzed"}],
                    "stop_reason": "max_tokens",
                    "usage": {"input_tokens": 12, "output_tokens": 4},
                },
            )

        adapter = AnthropicAdapter(
            api_key="sk-ant-test",
            transport=httpx.MockTransport(mock_transport),
        )

        response = await adapter.invoke(
            [
                Message(role=Role.SYSTEM, content="Be concise"),
                Message(role=Role.USER, content="Analyze problem"),
            ],
            max_tokens=512,
        )

        assert captured_payload["system"] == "Be concise"
        assert captured_payload["max_tokens"] == 512
        assert captured_payload["messages"] == [{"role": "user", "content": "Analyze problem"}]
        assert response.finish_reason == "length"
        await adapter.close()

    @pytest.mark.asyncio
    async def test_invoke_with_system_message(self) -> None:
        """Test that system messages are extracted into top-level system field."""
        captured_payload: dict[str, Any] = {}

        def mock_transport(request: httpx.Request) -> httpx.Response:
            nonlocal captured_payload
            captured_payload = json.loads(request.content)
            return httpx.Response(
                200,
                json={
                    "content": [{"type": "text", "text": "Ok"}],
                    "stop_reason": "end_turn",
                    "usage": {"input_tokens": 5, "output_tokens": 2},
                },
            )

        adapter = AnthropicAdapter(
            api_key="sk-ant-test",
            transport=httpx.MockTransport(mock_transport),
        )

        await adapter.invoke(
            [
                {"role": "system", "content": "You are helpful"},
                {"role": "user", "content": "Hi"},
            ]
        )

        assert captured_payload["system"] == "You are helpful"
        assert len(captured_payload["messages"]) == 1
        assert captured_payload["messages"][0]["role"] == "user"
        await adapter.close()

    @pytest.mark.asyncio
    async def test_invoke_rejects_empty_and_invalid_messages(self) -> None:
        """Test input validation rejects empty list or invalid role."""
        adapter = AnthropicAdapter(api_key="sk-ant-test")

        with pytest.raises(ValueError, match="cannot be empty"):
            await adapter.invoke([])

        with pytest.raises(ValueError, match="Invalid message role"):
            await adapter.invoke([{"role": "admin", "content": "nope"}])

        await adapter.close()

    @pytest.mark.asyncio
    async def test_invoke_rate_limit_retry(self) -> None:
        """Test 429 rate limit retries and succeeds on next attempt."""
        attempts: list[int] = []

        def mock_transport(request: httpx.Request) -> httpx.Response:
            attempts.append(1)
            if len(attempts) < 2:
                return httpx.Response(429, headers={"Retry-After": "0.01"})
            return httpx.Response(
                200,
                json={
                    "content": [{"type": "text", "text": "Success"}],
                    "stop_reason": "end_turn",
                    "usage": {"input_tokens": 5, "output_tokens": 3},
                },
            )

        adapter = AnthropicAdapter(
            api_key="sk-ant-test",
            transport=httpx.MockTransport(mock_transport),
            max_retries=3,
        )

        response = await adapter.invoke([{"role": "user", "content": "Test"}])

        assert len(attempts) == 2
        assert response.content == "Success"
        await adapter.close()

    @pytest.mark.asyncio
    async def test_invoke_rate_limit_exhausted(self) -> None:
        """Test 429 eventually raises RateLimitError."""

        def mock_transport(request: httpx.Request) -> httpx.Response:
            return httpx.Response(429, headers={"Retry-After": "0.01"})

        adapter = AnthropicAdapter(
            api_key="sk-ant-test",
            transport=httpx.MockTransport(mock_transport),
            max_retries=2,
        )

        with pytest.raises(RateLimitError) as exc_info:
            await adapter.invoke([{"role": "user", "content": "Test"}])
        assert exc_info.value.retry_after_seconds == 0.01
        await adapter.close()

    @pytest.mark.asyncio
    async def test_invoke_api_error_raises_model_error(self) -> None:
        """Test 4xx/5xx API errors raise ModelError with API message."""

        def mock_transport(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                400,
                json={"error": {"type": "invalid_request_error", "message": "Invalid model"}},
            )

        adapter = AnthropicAdapter(
            api_key="sk-ant-test",
            transport=httpx.MockTransport(mock_transport),
            max_retries=1,
        )

        with pytest.raises(ModelError, match="Invalid model"):
            await adapter.invoke([{"role": "user", "content": "Test"}])
        await adapter.close()

    @pytest.mark.asyncio
    async def test_invoke_network_error_raises_network_error(self) -> None:
        """Test persistent httpx.RequestError raises NetworkError."""

        def mock_transport(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("Connection refused", request=request)

        adapter = AnthropicAdapter(
            api_key="sk-ant-test",
            transport=httpx.MockTransport(mock_transport),
            max_retries=1,
        )

        with pytest.raises(NetworkError, match="Request failed after 1 attempts"):
            await adapter.invoke([{"role": "user", "content": "Test"}])
        await adapter.close()

    @pytest.mark.asyncio
    async def test_invoke_with_tools_openai_and_dataclass(self) -> None:
        """Test tool/function calling conversion and tool_use parsing."""
        captured_payload: dict[str, Any] = {}

        def mock_transport(request: httpx.Request) -> httpx.Response:
            nonlocal captured_payload
            captured_payload = json.loads(request.content)
            return httpx.Response(
                200,
                json={
                    "content": [
                        {
                            "type": "tool_use",
                            "id": "tool_123",
                            "name": "get_weather",
                            "input": {"location": "SF"},
                        }
                    ],
                    "stop_reason": "tool_use",
                    "usage": {"input_tokens": 20, "output_tokens": 10},
                },
            )

        adapter = AnthropicAdapter(
            api_key="sk-ant-test",
            transport=httpx.MockTransport(mock_transport),
        )

        response = await adapter.invoke(
            messages=[{"role": "user", "content": "Weather in SF?"}],
            tools=[
                {
                    "type": "function",
                    "function": {
                        "name": "get_weather",
                        "description": "Get weather",
                        "parameters": {
                            "type": "object",
                            "properties": {"location": {"type": "string"}},
                        },
                    },
                },
                Tool(
                    name="knowledge.query",
                    description="Query KB",
                    parameters={"type": "object", "properties": {}},
                ),
            ],
        )

        assert "tools" in captured_payload
        assert len(captured_payload["tools"]) == 2
        assert captured_payload["tools"][0]["name"] == "get_weather"
        assert "input_schema" in captured_payload["tools"][0]
        assert captured_payload["tools"][1]["name"] == "knowledge.query"
        assert "input_schema" in captured_payload["tools"][1]

        assert response.finish_reason == "tool_calls"
        assert response.tool_calls is not None
        assert response.tool_calls[0]["name"] == "get_weather"
        assert response.tool_calls[0]["arguments"] == {"location": "SF"}
        assert response.tool_calls[0].name == "get_weather"
        await adapter.close()

    @pytest.mark.asyncio
    async def test_stream_yields_chunk(self) -> None:
        """Test stream() yields incremental ModelChunk items via real SSE parsing."""
        sse_events = create_anthropic_sse_chunks("Streamed response text", "end_turn")

        adapter = AnthropicAdapter(
            api_key="sk-ant-test",
            transport=httpx.MockTransport(lambda _: MockSSEResponse(sse_events)),
        )

        chunks = [c async for c in adapter.stream([{"role": "user", "content": "Hi"}])]
        assert len(chunks) == 4  # 3 word deltas + final message_stop chunk
        assert "".join(c.delta for c in chunks) == "Streamed response text"
        assert "".join(c.content for c in chunks) == "Streamed response text"
        assert chunks[-1].finish_reason == "stop"
        assert chunks[-1].usage is not None
        assert chunks[-1].usage.prompt_tokens == 10
        assert chunks[-1].usage.completion_tokens == 3
        assert chunks[-1].usage.total_tokens == 13
        await adapter.close()

    @pytest.mark.asyncio
    async def test_output_sanitizes_leaked_secrets(self) -> None:
        """Test response content redacts leaked API keys before returning."""
        leaked_key = "sk-ant-" + ("a" * 32)

        def mock_transport(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "content": [{"type": "text", "text": f"Here is a key: {leaked_key}"}],
                    "stop_reason": "end_turn",
                    "usage": {"input_tokens": 5, "output_tokens": 8},
                },
            )

        adapter = AnthropicAdapter(
            api_key="sk-ant-test",
            transport=httpx.MockTransport(mock_transport),
        )

        response = await adapter.invoke([{"role": "user", "content": "Echo"}])
        assert response.content != ""
        assert leaked_key not in response.content
        assert "[REDACTED]:ANTHROPIC_API_KEY" in response.content
        await adapter.close()

    @pytest.mark.asyncio
    async def test_discovery_agent_works_unmodified_with_anthropic_adapter(self) -> None:
        """Verify DiscoveryAgent runs end-to-end via Harness using AnthropicAdapter."""
        from datetime import UTC, datetime
        from pathlib import Path

        from product_value_system.agents.discovery_agent import DiscoveryAgent
        from product_value_system.contracts.validation import SchemaValidator
        from product_value_system.harness.context import ExecutionContext
        from product_value_system.harness.harness import Harness

        outcome_json = json.dumps(
            {
                "hypothesis": "Instant push alerts reduce payment support tickets by 30%",
                "success_criteria": {
                    "primary_metric": {
                        "name": "Payment support ticket rate",
                        "unit": "percentage",
                        "measurement_method": "Tickets per 1000 transactions",
                    },
                    "baseline": 12.0,
                    "target": 8.4,
                    "guardrails": [
                        {"metric": "Notification latency", "threshold": 5.0, "direction": "below"}
                    ],
                },
                "evidence_requirements": [
                    {
                        "type": "quantitative",
                        "description": "Measure ticket deflection over 30 days",
                        "mandatory": True,
                    }
                ],
            }
        )

        def mock_transport(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "content": [{"type": "text", "text": outcome_json}],
                    "stop_reason": "end_turn",
                    "usage": {"input_tokens": 120, "output_tokens": 80},
                },
            )

        adapter = AnthropicAdapter(
            api_key="sk-ant-test",
            transport=httpx.MockTransport(mock_transport),
        )
        schema_dir = Path(__file__).parent.parent.parent / "schemas"
        agent = DiscoveryAgent(schema_validator=SchemaValidator(schema_dir))
        harness = Harness(model_adapter=adapter)
        context = ExecutionContext(run_id="anthropic-agent-compat-001")

        problem = {
            "id": "problem-instant-alerts-001",
            "version": 1,
            "created": datetime.now(UTC).isoformat(),
            "statement": "Users call support because payment alerts arrive too late",
            "context": {
                "user_segment": "Mobile banking users",
                "business_context": "Reduce support cost",
            },
            "constraints": {
                "no_pii": True,
                "synthetic_only": True,
                "max_cost_usd": 5.0,
            },
        }

        outcome = await agent.execute(problem, harness, context)
        assert outcome["id"] == "outcome-instant-alerts-001"
        assert "hypothesis" in outcome
        await adapter.close()


class TestAnthropicAdapterCost:
    """Test cost calculation for Anthropic models."""

    def test_calculate_cost_sonnet(self) -> None:
        adapter = AnthropicAdapter(api_key="sk-ant-test")
        usage = ModelUsage(prompt_tokens=1000, completion_tokens=500, total_tokens=1500)
        cost = adapter.calculate_cost(usage, "claude-3-5-sonnet-20241022")
        # (1000 / 1M) * $3 + (500 / 1M) * $15 = $0.003 + $0.0075 = $0.0105
        assert abs(cost - 0.0105) < 0.0001

    def test_calculate_cost_opus(self) -> None:
        adapter = AnthropicAdapter(api_key="sk-ant-test")
        usage = ModelUsage(prompt_tokens=1000, completion_tokens=500, total_tokens=1500)
        cost = adapter.calculate_cost(usage, "claude-3-opus-20240229")
        # (1000 / 1M) * $15 + (500 / 1M) * $75 = $0.015 + $0.0375 = $0.0525
        assert abs(cost - 0.0525) < 0.0001

    def test_calculate_cost_haiku(self) -> None:
        adapter = AnthropicAdapter(api_key="sk-ant-test")
        usage = ModelUsage(
            prompt_tokens=1_000_000,
            completion_tokens=1_000_000,
            total_tokens=2_000_000,
        )
        cost = adapter.calculate_cost(usage, "claude-3-haiku-20240307")
        assert abs(cost - 1.50) < 0.0001


@pytest.mark.unit
@pytest.mark.asyncio
async def test_anthropic_stream_parses_events() -> None:
    """Test Anthropic SSE parsing with typed events and stop_reason mapping."""
    sse_events = create_anthropic_sse_chunks("Test response here", "end_turn", input_tokens=15)
    captured_payload: dict[str, Any] = {}

    def mock_transport(request: httpx.Request) -> httpx.Response:
        nonlocal captured_payload
        captured_payload = json.loads(request.content)
        return MockSSEResponse(sse_events)

    adapter = AnthropicAdapter(
        api_key="sk-ant-test",
        transport=httpx.MockTransport(mock_transport),
    )

    chunks = [
        c
        async for c in adapter.stream(
            [
                {"role": "system", "content": "Act concisely"},
                {"role": "user", "content": "Hi"},
            ]
        )
    ]

    assert captured_payload["stream"] is True
    assert captured_payload["system"] == "Act concisely"
    assert len(chunks) == 4
    assert "".join(c.delta for c in chunks if c.delta) == "Test response here"
    assert chunks[-1].finish_reason == "stop"
    assert chunks[-1].usage is not None
    assert chunks[-1].usage.prompt_tokens == 15
    assert chunks[-1].usage.completion_tokens == 3
    assert chunks[-1].usage.total_tokens == 18
    await adapter.close()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_anthropic_stream_handles_malformed_json() -> None:
    """Test Anthropic SSE stream skips malformed JSON lines and continues."""
    sse_events = [
        "event: message_start",
        'data: {"type":"message_start","message":{"id":"msg_1","usage":{"input_tokens":5}}}',
        "event: content_block_delta",
        'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"Hello"}}',
        "event: content_block_delta",
        "data: {malformed json}",
        "event: content_block_delta",
        'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":" Claude"}}',
        "event: message_delta",
        'data: {"type":"message_delta","delta":{"stop_reason":"max_tokens"},'
        '"usage":{"output_tokens":2}}',
        "event: message_stop",
        'data: {"type":"message_stop"}',
    ]

    adapter = AnthropicAdapter(
        api_key="sk-ant-test",
        transport=httpx.MockTransport(lambda _: MockSSEResponse(sse_events)),
    )

    chunks = [c async for c in adapter.stream([{"role": "user", "content": "Hi"}])]
    assert "".join(c.delta for c in chunks) == "Hello Claude"
    assert chunks[-1].finish_reason == "length"
    assert chunks[-1].usage is not None
    assert chunks[-1].usage.total_tokens == 7
    await adapter.close()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_anthropic_stream_handles_api_and_sse_errors() -> None:
    """Test HTTP errors and SSE error events raise ModelError."""
    http_err_adapter = AnthropicAdapter(
        api_key="sk-ant-test",
        max_retries=1,
        transport=httpx.MockTransport(
            lambda _: MockSSEResponse(['{"error":{"message":"Bad request"}}'], status_code=400)
        ),
    )
    with pytest.raises(ModelError, match="Anthropic API error"):
        _ = [c async for c in http_err_adapter.stream([{"role": "user", "content": "Hi"}])]
    await http_err_adapter.close()

    sse_err_events = [
        "event: error",
        'data: {"type":"error","error":{"type":"overloaded_error","message":"Overloaded"}}',
    ]
    sse_err_adapter = AnthropicAdapter(
        api_key="sk-ant-test",
        max_retries=1,
        transport=httpx.MockTransport(lambda _: MockSSEResponse(sse_err_events)),
    )
    with pytest.raises(ModelError, match="Overloaded"):
        _ = [c async for c in sse_err_adapter.stream([{"role": "user", "content": "Hi"}])]
    await sse_err_adapter.close()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_anthropic_stream_handles_rate_limit_and_network_errors() -> None:
    """Test 429 retry and network error translation in Anthropic streaming."""
    attempts: list[int] = []

    def retry_then_ok(request: httpx.Request) -> httpx.Response:
        attempts.append(1)
        if len(attempts) == 1:
            return MockSSEResponse(
                ["rate limited"], status_code=429, headers={"Retry-After": "0.01"}
            )
        return MockSSEResponse(create_anthropic_sse_chunks("Back online"))

    adapter = AnthropicAdapter(
        api_key="sk-ant-test",
        max_retries=2,
        transport=httpx.MockTransport(retry_then_ok),
    )
    chunks = [c async for c in adapter.stream([{"role": "user", "content": "Hi"}])]
    assert len(attempts) == 2
    assert "".join(c.delta for c in chunks) == "Back online"
    await adapter.close()

    def drop_connection(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection reset", request=request)

    net_adapter = AnthropicAdapter(
        api_key="sk-ant-test",
        max_retries=1,
        transport=httpx.MockTransport(drop_connection),
    )
    with pytest.raises(NetworkError, match="Stream connection failed"):
        _ = [c async for c in net_adapter.stream([{"role": "user", "content": "Hi"}])]
    await net_adapter.close()


@pytest.mark.skipif(
    not os.getenv("ANTHROPIC_API_KEY"),
    reason="No Anthropic API key",
)
class TestAnthropicAdapterReal:
    """Integration tests with real Anthropic API."""

    @pytest.mark.asyncio
    async def test_real_invoke(self) -> None:
        """Test real API call."""
        adapter = AnthropicAdapter()

        response = await adapter.invoke(
            [{"role": "user", "content": "Say 'test successful' and nothing else"}],
            max_tokens=10,
        )

        assert "test successful" in response.content.lower()
        assert response.usage is not None
        assert response.usage.total_tokens > 0

        cost = adapter.calculate_cost(response.usage)
        assert cost > 0

        await adapter.close()



class TestAnthropicAdapterW103CachingVisionAndParity:
    """W1-03 tests: extended context caching, vision, models, parity, retries & coverage."""

    def test_supported_models_and_strict_validation(self) -> None:
        for model_id in (
            "claude-3-5-sonnet-20241022",
            "claude-3-5-haiku-20241022",
            "claude-opus-4-20250514",
            "claude-sonnet-4-20250514",
        ):
            assert model_id in AnthropicAdapter.SUPPORTED_MODELS
            assert model_id in AnthropicAdapter.PRICING
            ad = AnthropicAdapter(api_key="sk-ant-ok", model=model_id, strict_model_validation=True)
            assert ad.model == model_id

        with pytest.raises(ValueError, match="Unsupported model"):
            AnthropicAdapter(
                api_key="sk-ant-ok",
                model="claude-nonexistent-99",
                strict_model_validation=True,
            )

        with pytest.raises(ValueError, match="non-negative"):
            AnthropicAdapter(api_key="sk-ant-ok", cache_threshold_tokens=-1)

    def test_non_standard_key_prefix_warns_and_custom_client_used(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        custom_client = httpx.AsyncClient(base_url="https://custom.example")
        with caplog.at_level("WARNING"):
            ad = AnthropicAdapter(api_key="custom-key-format", client=custom_client)
        assert ad.client is custom_client
        assert "sk-ant-" in caplog.text

    @pytest.mark.asyncio
    async def test_chat_convenience_and_async_context_manager(self) -> None:
        def transport(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "content": [{"type": "text", "text": "Concise answer"}],
                    "stop_reason": "end_turn",
                    "usage": {"input_tokens": 15, "output_tokens": 5},
                },
            )

        async with AnthropicAdapter(
            api_key="sk-ant-test",
            transport=httpx.MockTransport(transport),
        ) as adapter:
            reply = await adapter.chat([{"role": "user", "content": "Hello"}])
        assert reply == "Concise answer"

    @pytest.mark.asyncio
    async def test_embed_raises_not_implemented(self) -> None:
        adapter = AnthropicAdapter(api_key="sk-ant-test")
        with pytest.raises(NotImplementedError, match="embeddings API"):
            await adapter.embed("hello world")
        await adapter.close()

    @pytest.mark.asyncio
    async def test_automatic_extended_context_caching_and_beta_header(self) -> None:
        captured: dict[str, Any] = {}
        captured_headers: dict[str, str] = {}

        def transport(request: httpx.Request) -> httpx.Response:
            nonlocal captured, captured_headers
            captured = json.loads(request.content)
            captured_headers = dict(request.headers)
            return httpx.Response(
                200,
                json={
                    "content": [{"type": "text", "text": "Cached reply"}],
                    "stop_reason": "end_turn",
                    "usage": {
                        "input_tokens": 100,
                        "output_tokens": 50,
                        "cache_creation_input_tokens": 6000,
                        "cache_read_input_tokens": 0,
                    },
                },
            )

        large_system = "System policy rule. " * 1200
        large_history = "Historical specification context. " * 800
        adapter = AnthropicAdapter(
            api_key="sk-ant-test",
            enable_caching=True,
            cache_threshold_tokens=5000,
            transport=httpx.MockTransport(transport),
        )
        resp = await adapter.invoke(
            [
                {"role": "system", "content": large_system},
                {"role": "user", "content": large_history},
                {"role": "assistant", "content": "Acknowledged."},
                {"role": "user", "content": "Final short question"},
            ]
        )
        assert captured_headers.get("anthropic-beta") == "prompt-caching-2024-07-31"
        assert isinstance(captured["system"], list)
        assert captured["system"][0]["cache_control"] == {"type": "ephemeral"}
        assert isinstance(captured["messages"][0]["content"], list)
        assert captured["messages"][0]["content"][0]["cache_control"] == {"type": "ephemeral"}
        assert captured["messages"][2]["content"] == "Final short question"
        assert resp.usage is not None
        assert resp.usage.cache_creation_tokens == 6000
        assert adapter.cache_stats.cache_writes == 1
        assert adapter.cache_stats.cache_misses == 1
        await adapter.close()

    def test_caching_disabled_and_max_four_breakpoints_cap(self) -> None:
        big = "x" * 24_000
        msgs = [
            {"role": "system", "content": big},
            {"role": "user", "content": big},
            {"role": "user", "content": big},
            {"role": "user", "content": big},
            {"role": "user", "content": big},
            {"role": "user", "content": "last"},
        ]
        disabled = AnthropicAdapter(api_key="sk-ant-test", enable_caching=False)
        p_off = disabled._build_payload(msgs)
        assert isinstance(p_off["system"], str)

        enabled = AnthropicAdapter(api_key="sk-ant-test", enable_caching=True)
        p_on = enabled._build_payload(msgs)
        bp_count = sum(
            1 for b in p_on["system"] if isinstance(b, dict) and "cache_control" in b
        ) + sum(
            1
            for m in p_on["messages"]
            if isinstance(m["content"], list) and any("cache_control" in b for b in m["content"])
        )
        assert bp_count == 4

    @pytest.mark.asyncio
    async def test_cache_hit_metrics_and_90_percent_cost_reduction(self) -> None:
        def transport(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "model": "claude-3-5-sonnet-20241022",
                    "content": [{"type": "text", "text": "ok"}],
                    "stop_reason": "end_turn",
                    "usage": {
                        "input_tokens": 0,
                        "output_tokens": 0,
                        "cache_read_input_tokens": 1_000_000,
                        "cache_creation_input_tokens": 0,
                    },
                },
            )

        adapter = AnthropicAdapter(
            api_key="sk-ant-test",
            transport=httpx.MockTransport(transport),
        )
        resp = await adapter.invoke([{"role": "user", "content": "hi"}])
        assert resp.usage is not None
        cached_cost = adapter.calculate_cost(resp.usage, "claude-3-5-sonnet-20241022")
        uncached_cost = adapter.calculate_cost(
            ModelUsage(prompt_tokens=1_000_000, completion_tokens=0, total_tokens=1_000_000),
            "claude-3-5-sonnet-20241022",
        )
        assert cached_cost == pytest.approx(uncached_cost * 0.10)
        stats = adapter.cache_stats.to_dict()
        assert stats["cache_hits"] == 1
        assert stats["hit_rate"] == 1.0
        assert stats["estimated_savings_usd"] == pytest.approx(2.70)
        assert stats["cache_ttl_seconds"] == 300
        await adapter.close()

    @pytest.mark.asyncio
    async def test_graceful_caching_degradation_on_400_cache_error(self) -> None:
        calls: list[dict[str, Any]] = []

        def transport(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            calls.append(body)
            if len(calls) == 1:
                return httpx.Response(
                    400,
                    json={"error": {"message": "cache_control is not supported for this tier"}},
                )
            return httpx.Response(
                200,
                json={
                    "content": [{"type": "text", "text": "Recovered without cache"}],
                    "stop_reason": "end_turn",
                    "usage": {"input_tokens": 20, "output_tokens": 4},
                },
            )

        adapter = AnthropicAdapter(
            api_key="sk-ant-test",
            cache_threshold_tokens=10,
            transport=httpx.MockTransport(transport),
        )
        resp = await adapter.invoke(
            [
                {"role": "system", "content": "A" * 100},
                {"role": "user", "content": "B" * 100},
                {"role": "user", "content": "question"},
            ]
        )
        assert resp.content == "Recovered without cache"
        assert len(calls) == 2
        assert adapter.cache_stats.degraded_fallbacks == 1
        assert all("cache_control" not in b for b in calls[1]["system"])
        await adapter.close()

    def test_vision_multimodal_blocks_native_and_openai_format(self) -> None:
        adapter = AnthropicAdapter(api_key="sk-ant-test", cache_threshold_tokens=5000)
        payload = adapter._build_payload(
            [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "Describe these diagrams."},
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": "image/png",
                                "data": "iVBORw0KGgo=",
                            },
                        },
                        {
                            "type": "image_url",
                            "image_url": {"url": "data:image/jpeg;base64,/9j/4AAQ"},
                        },
                        {
                            "type": "image_url",
                            "image_url": {"url": "https://example.com/arch.png"},
                        },
                    ],
                    "cache_control": True,
                }
            ]
        )
        blocks = payload["messages"][0]["content"]
        assert len(blocks) == 4
        assert blocks[1]["source"]["type"] == "base64"
        assert blocks[2] == {
            "type": "image",
            "source": {"type": "base64", "media_type": "image/jpeg", "data": "/9j/4AAQ"},
        }
        assert blocks[3]["source"] == {"type": "url", "url": "https://example.com/arch.png"}
        assert blocks[3]["cache_control"] == {"type": "ephemeral"}

    def test_build_payload_response_schema_and_tool_formats_and_errors(self) -> None:
        adapter = AnthropicAdapter(api_key="sk-ant-test")
        schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}}
        payload = adapter._build_payload(
            [
                Message(role=Role.SYSTEM, content="Sys", cache_control=True),
                {"role": "user", "content": "Go"},
            ],
            tools=[
                {"name": "native_tool", "input_schema": {"type": "object"}},
                {"name": "param_tool", "description": "d", "parameters": {"type": "object"}},
            ],
            response_schema=schema,
        )
        assert isinstance(payload["system"], list) and len(payload["system"]) == 2
        assert "JSON Schema" in payload["system"][1]["text"]
        assert [t["name"] for t in payload["tools"]] == ["native_tool", "param_tool"]

        with pytest.raises(ValueError, match="Unsupported message type"):
            adapter._build_payload(["not-a-dict"])  # type: ignore[list-item]

    @pytest.mark.asyncio
    async def test_transient_529_retry_and_non_json_error_and_prompt_cache(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def _no_sleep(_: float) -> None:
            return None

        monkeypatch.setattr("asyncio.sleep", _no_sleep)
        calls = 0

        def transport(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            if calls == 1:
                return httpx.Response(529, text="Overloaded")
            return httpx.Response(
                200,
                json={
                    "content": [{"type": "text", "text": "Recovered 529"}],
                    "stop_reason": "end_turn",
                    "usage": {"input_tokens": 5, "output_tokens": 3},
                },
            )

        store: dict[str, Any] = {}

        class _FakePromptCache:
            async def get(self, **kwargs: Any) -> Any:
                return store.get("k")

            async def set(self, **kwargs: Any) -> None:
                store["k"] = kwargs["response"]

        adapter = AnthropicAdapter(
            api_key="sk-ant-test",
            max_retries=2,
            cache=_FakePromptCache(),  # type: ignore[arg-type]
            transport=httpx.MockTransport(transport),
        )
        r1 = await adapter.invoke([{"role": "user", "content": "Hi"}], temperature=0.1)
        assert r1.content == "Recovered 529" and calls == 2
        r2 = await adapter.invoke([{"role": "user", "content": "Hi"}], temperature=0.1)
        assert r2.content == "Recovered 529" and calls == 2
        await adapter.close()

        fail_adapter = AnthropicAdapter(
            api_key="sk-ant-test",
            max_retries=1,
            transport=httpx.MockTransport(lambda _: httpx.Response(503, text="Upstream down")),
        )
        with pytest.raises(ModelError, match="Upstream down"):
            await fail_adapter.invoke([{"role": "user", "content": "Hi"}])
        await fail_adapter.close()

    @pytest.mark.asyncio
    async def test_retry_after_invalid_header_and_network_retry(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        sleeps: list[float] = []

        async def _record_sleep(sec: float) -> None:
            sleeps.append(sec)

        monkeypatch.setattr("asyncio.sleep", _record_sleep)
        attempts = 0

        def transport(request: httpx.Request) -> httpx.Response:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                return httpx.Response(429, headers={"Retry-After": "not-a-number"})
            if attempts == 2:
                raise httpx.ConnectTimeout("timeout", request=request)
            return httpx.Response(
                200,
                json={
                    "content": [{"type": "text", "text": "OK"}],
                    "stop_reason": "end_turn",
                    "usage": {"input_tokens": 1, "output_tokens": 1},
                },
            )

        adapter = AnthropicAdapter(
            api_key="sk-ant-test",
            max_retries=3,
            transport=httpx.MockTransport(transport),
        )
        res = await adapter.invoke([{"role": "user", "content": "Hi"}])
        assert res.content == "OK"
        assert len(sleeps) == 2 and sleeps[0] == 1.0
        await adapter.close()

    @pytest.mark.asyncio
    async def test_stream_parses_cache_tokens_and_eof_without_message_stop(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def _no_sleep(_: float) -> None:
            return None

        monkeypatch.setattr("asyncio.sleep", _no_sleep)
        sse_lines = [
            ": keep-alive comment",
            "id: 1",
            "event: message_start",
            'data: {"type":"message_start","message":{"usage":{"input_tokens":10,'
            '"cache_read_input_tokens":4000,"cache_creation_input_tokens":500}}}',
            "event: content_block_delta",
            'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"Hi "}}',
            "event: message_delta",
            'data: {"type":"message_delta","delta":{"stop_reason":"end_turn"},'
            '"usage":{"input_tokens":12,"output_tokens":7}}',
        ]
        stream_attempts = 0

        def transport(request: httpx.Request) -> httpx.Response:
            nonlocal stream_attempts
            stream_attempts += 1
            if stream_attempts == 1:
                raise httpx.ReadTimeout("drop", request=request)
            return MockSSEResponse(sse_lines)

        adapter = AnthropicAdapter(
            api_key="sk-ant-test",
            max_retries=2,
            transport=httpx.MockTransport(transport),
        )
        chunks = [c async for c in adapter.stream([{"role": "user", "content": "Hi"}])]
        assert chunks[0].delta == "Hi "
        final = chunks[-1]
        assert final.finish_reason == "stop"
        assert final.usage is not None
        assert final.usage.cache_read_tokens == 4000
        assert final.usage.cache_creation_tokens == 500
        assert adapter.cache_stats.cache_hits == 1
        await adapter.close()

        rl_adapter = AnthropicAdapter(
            api_key="sk-ant-test",
            max_retries=1,
            transport=httpx.MockTransport(lambda _: httpx.Response(429)),
        )
        with pytest.raises(RateLimitError):
            _ = [c async for c in rl_adapter.stream([{"role": "user", "content": "Hi"}])]
        await rl_adapter.close()

    def test_pricing_for_haiku_35_and_opus_4(self) -> None:
        adapter = AnthropicAdapter(api_key="sk-ant-test")
        usage = ModelUsage(
            prompt_tokens=1_000_000,
            completion_tokens=1_000_000,
            total_tokens=2_000_000,
        )
        assert adapter.calculate_cost(usage, "claude-3-5-haiku-20241022") == pytest.approx(4.80)
        assert adapter.calculate_cost(usage, "claude-opus-4-20250514") == pytest.approx(90.00)
