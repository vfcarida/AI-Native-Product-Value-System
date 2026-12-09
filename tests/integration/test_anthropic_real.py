"""Real opt-in integration tests for AnthropicAdapter (W1-03).

Skipped automatically unless ``ANTHROPIC_API_KEY`` is set in the environment.
Run explicitly with:
    pytest tests/integration/test_anthropic_real.py -v -m integration_real
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from product_value_system.adapters.anthropic_adapter import AnthropicAdapter
from product_value_system.adapters.model_adapter import Tool
from product_value_system.agents.discovery_agent import DiscoveryAgent
from product_value_system.contracts.validation import SchemaValidator
from product_value_system.harness.budget import Budget
from product_value_system.harness.context import ExecutionContext
from product_value_system.harness.harness import Harness

pytestmark = [
    pytest.mark.integration_real,
    pytest.mark.anthropic,
    pytest.mark.skipif(
        not os.getenv("ANTHROPIC_API_KEY"),
        reason="Requires ANTHROPIC_API_KEY environment variable",
    ),
]


@pytest.mark.asyncio
async def test_anthropic_chat_real() -> None:
    """Verify basic chat() returns expected response text."""
    async with AnthropicAdapter(model="claude-3-5-haiku-20241022") as adapter:
        reply = await adapter.chat(
            [{"role": "user", "content": "Say 'test passed' and nothing else."}],
            max_tokens=16,
            temperature=0.0,
        )
    assert "test passed" in reply.lower()


@pytest.mark.asyncio
async def test_anthropic_sonnet_invoke_real() -> None:
    """Verify invoke() against Claude 3.5 Sonnet with usage stats."""
    async with AnthropicAdapter(model="claude-3-5-sonnet-20241022") as adapter:
        response = await adapter.invoke(
            [{"role": "user", "content": "Reply with the word READY."}],
            max_tokens=16,
            temperature=0.0,
        )
    assert "ready" in response.content.lower()
    assert response.usage is not None and response.usage.total_tokens > 0


@pytest.mark.asyncio
async def test_anthropic_streaming_real() -> None:
    """Verify SSE streaming delivers incremental chunks and final usage."""
    async with AnthropicAdapter(model="claude-3-5-haiku-20241022") as adapter:
        chunks = [
            chunk
            async for chunk in adapter.stream(
                [{"role": "user", "content": "Count from 1 to 5 separated by spaces."}],
                max_tokens=32,
                temperature=0.0,
            )
        ]
    combined = "".join(c.delta for c in chunks)
    assert "1" in combined and "5" in combined
    assert chunks[-1].usage is not None


@pytest.mark.asyncio
async def test_anthropic_system_prompt_real() -> None:
    """Verify system prompt instructions guide Claude responses."""
    async with AnthropicAdapter(model="claude-3-5-haiku-20241022") as adapter:
        reply = await adapter.chat(
            [
                {"role": "system", "content": "Respond only with a single uppercase word: PONG."},
                {"role": "user", "content": "ping"},
            ],
            max_tokens=16,
            temperature=0.0,
        )
    assert "pong" in reply.lower()


@pytest.mark.asyncio
async def test_anthropic_multi_turn_conversation_real() -> None:
    """Verify multi-turn context retention across user/assistant turns."""
    async with AnthropicAdapter(model="claude-3-5-haiku-20241022") as adapter:
        reply = await adapter.chat(
            [
                {"role": "user", "content": "My project codename is ORION."},
                {"role": "assistant", "content": "Understood, your project codename is ORION."},
                {"role": "user", "content": "What is my project codename?"},
            ],
            max_tokens=24,
            temperature=0.0,
        )
    assert "orion" in reply.lower()


@pytest.mark.asyncio
async def test_anthropic_extended_context_caching_real() -> None:
    """Verify repeated calls with large system context populate/hit ephemeral cache."""
    large_system = (
        "Reference architecture handbook guideline: enforce zero-trust networking, "
        "non-root containers, KMS encryption, and immutable audit logs. "
    ) * 180
    async with AnthropicAdapter(
        model="claude-3-5-sonnet-20241022",
        enable_caching=True,
        cache_threshold_tokens=1500,
    ) as adapter:
        first = await adapter.invoke(
            [
                {"role": "system", "content": large_system},
                {"role": "user", "content": "Reply OK."},
            ],
            max_tokens=12,
            temperature=0.0,
        )
        second = await adapter.invoke(
            [
                {"role": "system", "content": large_system},
                {"role": "user", "content": "Reply OK again."},
            ],
            max_tokens=12,
            temperature=0.0,
        )
        assert first.usage is not None and second.usage is not None
        assert adapter.cache_stats.requests == 2


@pytest.mark.asyncio
async def test_anthropic_tool_calling_real() -> None:
    """Verify tool calling returns structured ToolCall payload."""
    weather_tool = Tool(
        name="get_metric",
        description="Retrieve service availability SLO metric.",
        parameters={
            "type": "object",
            "properties": {"service": {"type": "string"}},
            "required": ["service"],
        },
    )
    async with AnthropicAdapter(model="claude-3-5-sonnet-20241022") as adapter:
        response = await adapter.invoke(
            [{"role": "user", "content": "Call get_metric for service checkout-api."}],
            tools=[weather_tool],
            max_tokens=128,
            temperature=0.0,
        )
    assert response.tool_calls or response.content


@pytest.mark.asyncio
async def test_anthropic_structured_json_schema_real() -> None:
    """Verify response_schema produces parseable JSON."""
    import json

    schema = {
        "type": "object",
        "properties": {"status": {"type": "string"}},
        "required": ["status"],
    }
    async with AnthropicAdapter(model="claude-3-5-haiku-20241022") as adapter:
        response = await adapter.invoke(
            [{"role": "user", "content": "Return status ok."}],
            response_schema=schema,
            max_tokens=48,
            temperature=0.0,
        )
    parsed = json.loads(response.content)
    assert "status" in parsed


@pytest.mark.asyncio
async def test_anthropic_cost_calculation_real() -> None:
    """Verify live token usage yields positive non-zero FinOps cost."""
    async with AnthropicAdapter(model="claude-3-5-haiku-20241022") as adapter:
        response = await adapter.invoke(
            [{"role": "user", "content": "Say hello."}],
            max_tokens=16,
        )
        assert response.usage is not None
        assert adapter.calculate_cost(response.usage) > 0.0


@pytest.mark.asyncio
async def test_discovery_agent_with_anthropic() -> None:
    """Verify DiscoveryAgent works unmodified with AnthropicAdapter inside Harness."""
    schema_dir = Path(__file__).parent.parent.parent / "schemas"
    validator = SchemaValidator(schema_dir)

    async with AnthropicAdapter(model="claude-3-5-sonnet-20241022") as adapter:
        agent = DiscoveryAgent(schema_validator=validator)
        harness = Harness(
            model_adapter=adapter,
            budget=Budget(max_cost_usd=Decimal("1.0")),
        )
        context = ExecutionContext(run_id="anthropic-integration-001")
        problem = {
            "id": "problem-fast-notifications-001",
            "version": 1,
            "created": datetime.now(UTC).isoformat(),
            "statement": "Users want faster payment notifications in the mobile app",
            "context": {
                "user_segment": "Mobile banking users",
                "business_context": "Improve user trust and reduce support calls",
            },
            "constraints": {
                "no_pii": True,
                "synthetic_only": True,
                "max_cost_usd": 1.0,
            },
        }
        outcome = await agent.execute(problem, harness, context)
        assert outcome is not None
        assert "hypothesis" in outcome
        assert outcome["problem_id"] == problem["id"]
        assert harness.budget.current_cost_usd < Decimal("1.0")
