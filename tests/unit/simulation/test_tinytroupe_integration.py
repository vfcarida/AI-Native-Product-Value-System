"""Unit tests for TinyTroupeIntegration wrapper, retries, timeouts, and telemetry (W6-01)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest

from product_value_system.orchestrator.trajectory_recorder import TrajectoryRecorder
from product_value_system.simulation.persona_manager import Persona, PersonaManager
from product_value_system.simulation.tinytroupe_integration import (
    TinyTroupeIntegration,
    TinyTroupeUnavailableError,
    get_tinytroupe_version,
)


async def _load_sample_personas(count: int = 3) -> list[Persona]:
    pm = PersonaManager()
    ids = [
        "tech_savvy_millennial",
        "retired_civil_engineer",
        "startup_product_manager",
    ]
    return [await pm.load_persona(pid) for pid in ids[:count]]


class _AsyncChatAdapter:
    def __init__(self, reply: str = "I find this helpful and clear for daily work.") -> None:
        self.reply = reply
        self.calls = 0

    async def chat(self, messages: list[dict[str, str]]) -> dict[str, str]:
        self.calls += 1
        assert len(messages) == 2
        return {"content": f"{self.reply} (call {self.calls})"}


class _GenerateMessagesAdapter:
    async def generate(
        self,
        *,
        messages: list[Any],
        temperature: float = 0.7,
        max_tokens: int = 220,
    ) -> Any:
        assert len(messages) == 2
        return SimpleNamespace(content="Valuable concept; I suggest clearer onboarding steps.")


class _GeneratePromptAdapter:
    def generate(self, prompt: str) -> str:
        assert "Scenario task:" in prompt
        return "Good structure, though my concern is pricing clarity for small teams."


class _FlakyAdapter:
    def __init__(self, fail_times: int) -> None:
        self.fail_times = fail_times
        self.attempts = 0

    async def chat(self, messages: list[dict[str, str]]) -> str:
        self.attempts += 1
        if self.attempts <= self.fail_times:
            raise RuntimeError(f"Transient upstream failure #{self.attempts}")
        return "Recovered response: useful workflow once retry succeeds."


class _SlowAdapter:
    async def chat(self, messages: list[dict[str, str]]) -> str:
        await asyncio.sleep(0.25)
        return "Slow response"


class TestTinyTroupeIntegrationSetup:
    def test_get_tinytroupe_version_returns_string(self) -> None:
        version = get_tinytroupe_version()
        assert isinstance(version, str)
        assert len(version) > 0

    def test_require_external_raises_when_unavailable(self) -> None:
        with (
            patch(
                "product_value_system.simulation.tinytroupe_integration.TINYTROUPE_AVAILABLE",
                False,
            ),
            pytest.raises(TinyTroupeUnavailableError, match="tinytroupe_version"),
        ):
            TinyTroupeIntegration(require_external=True)

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"max_retries": 0},
            {"retry_base_delay": -0.1},
            {"timeout_seconds": 0.0},
        ],
    )
    def test_invalid_init_parameters_rejected(self, kwargs: dict[str, Any]) -> None:
        with pytest.raises(ValueError):
            TinyTroupeIntegration(**kwargs)

    @pytest.mark.asyncio
    async def test_create_agent_and_simplified_retry(self) -> None:
        personas = await _load_sample_personas(2)
        integration = TinyTroupeIntegration()
        agent = await integration.create_agent(personas[1])
        assert agent.persona.id == "retired_civil_engineer"
        assert "High-contrast" in agent.describe()
        assert agent.simplified_init is False

        # Trigger simplified prompt fallback on first build failure
        original = __import__(
            "product_value_system.simulation.tinytroupe_integration",
            fromlist=["_build_persona_prompt"],
        )._build_persona_prompt

        def _fail_full(persona: Persona, *, simplified: bool = False) -> str:
            if not simplified:
                raise RuntimeError("prompt serialization error")
            return original(persona, simplified=True)

        with patch(
            "product_value_system.simulation.tinytroupe_integration._build_persona_prompt",
            side_effect=_fail_full,
        ):
            retry_agent = await integration.create_agent(personas[0])
            assert retry_agent.simplified_init is True
            assert personas[0].name in retry_agent.system_prompt


class TestTinyTroupeConversations:
    @pytest.mark.asyncio
    async def test_offline_multi_turn_conversation_and_memory(self) -> None:
        personas = await _load_sample_personas(3)
        integration = TinyTroupeIntegration()
        agents = [await integration.create_agent(p) for p in personas]
        transcript = await integration.run_conversation(
            agents,
            task="Evaluate an AI product planning assistant",
            max_turns=6,
            scenario_id="unit_multi_turn",
        )
        assert len(transcript) == 6
        assert {t["persona_id"] for t in transcript} == {p.id for p in personas}
        assert all(len(a.memory) == 2 for a in agents)
        assert any("Building on" in t["content"] for t in transcript[3:])

    @pytest.mark.asyncio
    async def test_empty_agents_or_zero_turns_returns_empty(self) -> None:
        integration = TinyTroupeIntegration()
        assert await integration.run_conversation([], task="test", max_turns=4) == []
        personas = await _load_sample_personas(1)
        agent = await integration.create_agent(personas[0])
        assert await integration.run_conversation([agent], task="test", max_turns=0) == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "adapter_factory",
        [
            lambda: _AsyncChatAdapter(),
            lambda: _GenerateMessagesAdapter(),
            lambda: _GeneratePromptAdapter(),
            lambda: lambda msgs: "Callable adapter reply: valuable and clear.",
        ],
    )
    async def test_supports_multiple_llm_adapter_interfaces(self, adapter_factory: Any) -> None:
        personas = await _load_sample_personas(1)
        integration = TinyTroupeIntegration(llm_adapter=adapter_factory(), retry_base_delay=0.0)
        agent = await integration.create_agent(personas[0])
        transcript = await integration.run_conversation(
            [agent], task="Review onboarding", max_turns=2
        )
        assert len(transcript) == 2
        assert all(t["fallback_used"] is False for t in transcript)

    @pytest.mark.asyncio
    async def test_retries_transient_llm_failure_and_recovers(self) -> None:
        personas = await _load_sample_personas(1)
        flaky = _FlakyAdapter(fail_times=2)
        integration = TinyTroupeIntegration(
            llm_adapter=flaky,
            max_retries=3,
            retry_base_delay=0.005,
        )
        agent = await integration.create_agent(personas[0])
        transcript = await integration.run_conversation([agent], task="Retry test", max_turns=1)
        assert flaky.attempts == 3
        assert len(transcript) == 1
        assert "Recovered response" in transcript[0]["content"]
        assert agent.unavailable is False

    @pytest.mark.asyncio
    async def test_persistent_failure_marks_unavailable_and_falls_back(self) -> None:
        personas = await _load_sample_personas(1)
        broken = _FlakyAdapter(fail_times=10)
        integration = TinyTroupeIntegration(
            llm_adapter=broken,
            max_retries=2,
            retry_base_delay=0.0,
            fallback_on_failure=True,
        )
        agent = await integration.create_agent(personas[0])
        transcript = await integration.run_conversation([agent], task="Fallback test", max_turns=2)
        assert agent.unavailable is True
        # First turn falls back, second turn sees unavailable=True and skips
        assert len(transcript) == 1
        assert transcript[0]["fallback_used"] is True

    @pytest.mark.asyncio
    async def test_persistent_failure_without_fallback_skips_persona(self) -> None:
        personas = await _load_sample_personas(1)
        integration = TinyTroupeIntegration(
            llm_adapter=object(),  # Unsupported adapter type triggers TypeError
            max_retries=1,
            retry_base_delay=0.0,
            fallback_on_failure=False,
        )
        agent = await integration.create_agent(personas[0])
        transcript = await integration.run_conversation([agent], task="No fallback", max_turns=2)
        assert agent.unavailable is True
        assert transcript == []

    @pytest.mark.asyncio
    async def test_timeout_returns_partial_transcript(self) -> None:
        personas = await _load_sample_personas(2)
        integration = TinyTroupeIntegration(
            llm_adapter=_SlowAdapter(),
            timeout_seconds=0.05,
            retry_base_delay=0.0,
        )
        agents = [await integration.create_agent(p) for p in personas]
        transcript = await integration.run_conversation(agents, task="Slow task", max_turns=4)
        assert integration.last_timed_out is True
        assert len(transcript) < 4

    @pytest.mark.asyncio
    async def test_extract_feedback_metrics_and_empty_case(self) -> None:
        integration = TinyTroupeIntegration()
        empty = await integration.extract_feedback([])
        assert empty["rating"] == 0.0
        assert empty["turn_count"] == 0

        feedback = await integration.extract_feedback(
            [
                {
                    "speaker": "Alex",
                    "persona_id": "p1",
                    "content": (
                        "This is valuable and intuitive. I suggest adding keyboard shortcuts."
                    ),
                    "fallback_used": False,
                },
                {
                    "speaker": "Arthur",
                    "persona_id": "p2",
                    "content": "My main concern is confusing pricing risk. Please improve clarity.",
                    "fallback_used": True,
                },
                {
                    "speaker": "Hannah",
                    "persona_id": "p3",
                    "content": "We would pilot this with five colleagues next quarter.",
                    "fallback_used": False,
                },
            ]
        )
        assert 1.0 <= feedback["rating"] <= 5.0
        assert feedback["sentiment_counts"] == {"positive": 1, "neutral": 1, "negative": 1}
        assert len(feedback["suggestions"]) >= 1
        assert feedback["unavailable_personas"] == ["p2"]

    @pytest.mark.asyncio
    async def test_records_steps_into_active_trajectory_recorder(self) -> None:
        personas = await _load_sample_personas(2)
        integration = TinyTroupeIntegration()
        agents = [await integration.create_agent(p) for p in personas]
        recorder = TrajectoryRecorder(enabled=True)
        async with recorder.capture_trajectory(task="simulation_trace", agent_type="validation"):
            await integration.run_conversation(
                agents,
                task="Evaluate analytics dashboard",
                max_turns=3,
                scenario_id="trace_scenario",
            )
        traj = recorder.last_trajectory
        assert traj is not None
        assert len(traj.steps) == 3
        assert all(step.action == "simulation.persona_turn" for step in traj.steps)
