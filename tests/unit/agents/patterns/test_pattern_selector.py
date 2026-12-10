"""Unit tests for PatternSelector, PatternConfig/BasePattern, and PatternOrchestrator (W4-02)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from product_value_system.agents.patterns.base_pattern import (
    BasePattern,
    PatternConfig,
    PatternResult,
    load_prompt_template,
)
from product_value_system.agents.patterns.pattern_selector import (
    PatternRecommendation,
    PatternSelector,
    normalize_pattern_name,
)
from product_value_system.evaluation.trajectory import Trajectory
from product_value_system.orchestrator.pattern_orchestrator import PatternOrchestrator
from product_value_system.orchestrator.trajectory_recorder import TrajectoryRecorder

pytestmark = pytest.mark.unit


class DummyPattern(BasePattern):
    """Configurable test double for orchestrator routing, timeout, and fallback specs."""

    def __init__(
        self,
        canonical: str = "dummy",
        *,
        output: str = "ok",
        delay_seconds: float = 0.0,
        error: Exception | None = None,
        config: PatternConfig | None = None,
    ) -> None:
        super().__init__(llm_adapter=object(), config=config)
        self._canonical = canonical
        self._output = output
        self._delay = delay_seconds
        self._error = error
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def name(self) -> str:
        return self._canonical

    async def execute(self, task: str, context: dict[str, Any] | None = None) -> PatternResult:
        self.calls.append((task, dict(context or {})))
        if self._delay > 0:
            await asyncio.sleep(self._delay)
        if self._error is not None:
            raise self._error
        return PatternResult(
            output=self._output,
            success=True,
            trajectory=Trajectory(steps=[], metadata={"task": task, "success": True}),
            metadata={"steps_taken": 1, "tokens_used": 10},
            pattern_name=self._canonical,
        )


@dataclass
class FakeToolCall:
    tool_name: str
    parameters: dict[str, Any]
    result: Any
    authorized: bool
    error: str | None = None


class SimpleEchoLLM:
    async def generate(self, prompt: str, **_kwargs: Any) -> dict[str, Any]:
        if "is_solution" in prompt.lower():
            return {"text": '{"score": 9.0, "is_solution": true}', "tokens_used": 10}
        if "# expand" in prompt.lower() or "candidate" in prompt.lower():
            return {"text": "1. SOLUTION: explored-answer", "tokens_used": 15}
        return {"text": "Thought: Answering.\nFinal Answer: echo-answer", "tokens_used": 12}


# --- PatternSelector tests (20+ cases) ---


def test_normalize_pattern_name_aliases() -> None:
    assert normalize_pattern_name("tot") == "tree_of_thoughts"
    assert normalize_pattern_name("  TOT ") == "tree_of_thoughts"
    assert normalize_pattern_name("ReAct") == "react"
    assert normalize_pattern_name("reflexion") == "reflexion"
    assert normalize_pattern_name("custom") == "custom"


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"default_pattern": "unknown"}, "Unsupported default_pattern"),
        ({"confidence_threshold": 1.5}, "confidence_threshold"),
        ({"low_confidence_warn_threshold": -0.1}, "low_confidence_warn_threshold"),
    ],
)
def test_selector_validates_init_params(kwargs: dict[str, Any], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        PatternSelector(**kwargs)


def test_recommendation_to_dict() -> None:
    rec = PatternRecommendation("react", 0.87654, "direct question", {"token_count": 5}, False)
    assert rec.to_dict() == {
        "pattern_name": "react",
        "confidence": 0.8765,
        "reasoning": "direct question",
        "features": {"token_count": 5},
        "defaulted": False,
    }


async def test_selector_routes_simple_question_to_react() -> None:
    rec = await PatternSelector().select("What is the current churn rate in the KPI catalog?")
    assert rec.pattern_name == "react"
    assert rec.confidence >= 0.85
    assert rec.defaulted is False


async def test_selector_routes_multistep_retrieval_with_tools_to_react() -> None:
    rec = await PatternSelector().select(
        "Fetch Q3 ARR from the ledger, then calculate percentage growth.",
        {"tools_available": ["ledger_query", "calc"]},
    )
    assert rec.pattern_name == "react"
    assert rec.confidence >= 0.90


async def test_selector_routes_artifact_statement_without_question_starter_to_react() -> None:
    rec = await PatternSelector().select("Quarterly invoice dashboard reconciliation record check")
    assert rec.pattern_name == "react"
    assert rec.defaulted is False


async def test_selector_routes_long_question_to_react() -> None:
    long_q = "Could you clarify " + " ".join(["detail"] * 30) + "?"
    rec = await PatternSelector().select(long_q)
    assert rec.pattern_name == "react"
    assert rec.confidence == pytest.approx(0.72)


@pytest.mark.parametrize(
    "context",
    [
        {"failure_history": ["timeout on db"]},
        {"failure_history": "single failure message"},
        {"prior_errors": ["schema mismatch"]},
        {"prior_errors": "validation rejected"},
        {"previous_attempt_failed": True},
        {"critical_recovery": True},
        {"retry_count": 2},
    ],
)
async def test_selector_routes_failure_contexts_to_reflexion(context: dict[str, Any]) -> None:
    rec = await PatternSelector().select("Produce the summary report.", context)
    assert rec.pattern_name == "reflexion"
    assert rec.confidence >= 0.90


async def test_selector_handles_non_numeric_retry_count() -> None:
    rec = await PatternSelector().select("What is today's revenue?", {"retry_count": "n/a"})
    assert rec.pattern_name == "react"


async def test_selector_routes_lexical_recovery_to_reflexion() -> None:
    rec = await PatternSelector().select(
        "Our previous attempt failed; debug the failure traceback and retry."
    )
    assert rec.pattern_name == "reflexion"
    assert rec.confidence >= 0.90


async def test_selector_routes_single_lexical_recovery_cue_to_reflexion() -> None:
    rec = await PatternSelector().select("Re-run the job after reviewing the alert.")
    assert rec.pattern_name == "reflexion"
    assert rec.confidence >= 0.88


async def test_selector_prioritizes_failure_history_over_exploration() -> None:
    rec = await PatternSelector().select(
        "Design a new multi-region architecture balancing latency and cost.",
        {"failure_history": ["Previous architecture rejected for exceeding RPO"]},
    )
    assert rec.pattern_name == "reflexion"


async def test_selector_routes_exploration_flag_to_tot() -> None:
    rec = await PatternSelector().select(
        "Plan next step for catalog.", {"require_exploration": True}
    )
    assert rec.pattern_name == "tree_of_thoughts"
    assert rec.confidence == pytest.approx(0.90)


async def test_selector_routes_optimization_and_tradeoffs_to_tot() -> None:
    rec = await PatternSelector().select(
        "Optimize R&D budget allocation and compare competing approaches weighing trade-offs."
    )
    assert rec.pattern_name == "tree_of_thoughts"
    assert rec.confidence >= 0.88


async def test_selector_honors_preferred_pattern_override_and_alias() -> None:
    rec = await PatternSelector().select("What is 2+2?", {"preferred_pattern": "tot"})
    assert rec.pattern_name == "tree_of_thoughts"
    assert rec.confidence == 1.0


async def test_selector_ignores_unknown_preferred_pattern_override() -> None:
    rec = await PatternSelector().select(
        "What is the latest ARR in the ledger?", {"preferred_pattern": "nonexistent"}
    )
    assert rec.pattern_name == "react"


@pytest.mark.parametrize(
    "prompt",
    ["", "   ", "help", "thoughts?", "alpha beta", "General upcoming themes overview notes."],
)
async def test_selector_defaults_ambiguous_or_empty_prompts_to_react(prompt: str) -> None:
    rec = await PatternSelector().select(prompt)
    assert rec.pattern_name == "react"
    assert rec.confidence < 0.5
    assert rec.defaulted is True


async def test_selector_catches_invalid_task_type_and_defaults() -> None:
    rec = await PatternSelector().select(12345)  # type: ignore[arg-type]
    assert rec.pattern_name == "react"
    assert rec.confidence == 0.0
    assert rec.defaulted is True


async def test_selector_respects_custom_default_pattern() -> None:
    sel = PatternSelector(default_pattern="reflexion", confidence_threshold=0.5)
    rec = await sel.select("help")
    assert rec.pattern_name == "reflexion"
    assert rec.defaulted is True


# --- PatternConfig & BasePattern helper tests ---


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_iterations": 0},
        {"max_reflections": -1},
        {"branching_factor": 0},
        {"top_k_branches": 0},
        {"max_depth": 0},
        {"timeout_seconds": 0},
        {"search_strategy": "random"},
    ],
)
def test_pattern_config_rejects_invalid_values(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        PatternConfig(**kwargs)


def test_load_prompt_template_reads_builtin_and_custom_file(tmp_path: Path) -> None:
    builtin = load_prompt_template("react_template.txt")
    assert "{task}" in builtin
    custom = tmp_path / "custom.txt"
    custom.write_text("Hello {task}", encoding="utf-8")
    assert load_prompt_template(str(custom)) == "Hello {task}"


async def test_base_pattern_unwrap_and_dispatch_variants() -> None:
    class ObjAdapter:
        def invoke(
            self,
            messages: list[Any],
            temperature: float = 0.0,
            max_tokens: int = 10,
            stop: list[str] | None = None,
        ) -> Any:
            return SimpleNamespace(
                content="obj-ok",
                usage=SimpleNamespace(total_tokens=0, input_tokens=7, output_tokens=8),
            )

    class Pat(DummyPattern):
        def __init__(self, adapter: Any, tool_adapter: Any = None) -> None:
            super().__init__("pat", config=PatternConfig(stop_sequences=["OBS:"]))
            self.llm_adapter = adapter
            self.tool_adapter = tool_adapter

    pat = Pat(ObjAdapter())
    res = await pat._call_llm("hi", system_prompt="sys")
    assert res.text == "obj-ok"
    assert res.tokens_used == 15

    # Dict with input_tokens + output_tokens
    text, tokens = BasePattern._unwrap_llm_response(
        {"content": "map-ok", "usage": {"input_tokens": 4, "output_tokens": 6}}, "hi"
    )
    assert (text, tokens) == ("map-ok", 10)

    # Unsupported adapter raises TypeError
    with pytest.raises(TypeError, match="invoke"):
        await Pat(object())._call_llm("hi")


async def test_base_pattern_call_tool_adapter_variants() -> None:
    class ExecTwoArg:
        tools = {"calc": True}

        def execute(self, name: str, args: dict[str, Any]) -> int:
            return int(args["x"]) * 2

    class RunAdapter:
        def run(self, name: str, **kwargs: Any) -> str:
            return f"{name}:{kwargs['v']}"

    class RegistryLike:
        def list_tools(self) -> list[str]:
            return ["ok_tool", "denied_tool", "err_tool"]

        async def execute(
            self,
            agent_name: str,
            tool_name: str,
            parameters: dict[str, Any],
            context: dict[str, Any],
        ) -> FakeToolCall:
            if tool_name == "denied_tool":
                return FakeToolCall(
                    tool_name, parameters, None, authorized=False, error="policy deny"
                )
            if tool_name == "err_tool":
                return FakeToolCall(tool_name, parameters, None, authorized=True, error="boom")
            return FakeToolCall(tool_name, parameters, f"{agent_name}:ok", authorized=True)

    pat = DummyPattern("p")
    pat.tool_adapter = None
    assert "no tools registered" in (await pat._call_tool("x", {}))[1]

    pat.tool_adapter = ExecTwoArg()
    assert await pat._call_tool("calc", {"x": 6}) == (12, None)

    pat.tool_adapter = RunAdapter()
    assert await pat._call_tool("echo", {"v": "hi"}) == ("echo:hi", None)

    pat.tool_adapter = RegistryLike()
    assert await pat._call_tool("ok_tool", {}) == ("pattern-agent:ok", None)
    assert "AuthorizationError" in ((await pat._call_tool("denied_tool", {}))[1] or "")
    assert (await pat._call_tool("err_tool", {}))[1] == "boom"

    pat.tool_adapter = object()
    assert "TypeError" in ((await pat._call_tool("any", {}))[1] or "")


# --- PatternOrchestrator tests ---


def test_orchestrator_from_config_loads_repo_yaml() -> None:
    orch = PatternOrchestrator.from_config(SimpleEchoLLM(), config_path="config/patterns.yaml")
    assert orch.list_patterns() == ["react", "reflexion", "tree_of_thoughts"]
    assert orch.default_timeout_seconds == 300.0
    assert orch.enable_fallback is True
    assert orch.fallback_pattern == "react"


async def test_orchestrator_auto_routes_and_populates_routing_metadata() -> None:
    orch = PatternOrchestrator(SimpleEchoLLM())
    tot = DummyPattern("tree_of_thoughts", output="tot-plan")
    orch.register_pattern("tot", tot)
    res = await orch.execute(
        "Optimize pricing strategy and compare competing trade-offs.", pattern="auto"
    )
    assert res.success is True
    assert res.output == "tot-plan"
    assert res.metadata["selected_pattern"] == "tree_of_thoughts"
    assert res.metadata["auto_selected"] is True
    assert res.metadata["fallback_used"] is False
    assert res.metadata["selection_latency_ms"] >= 0.0


async def test_orchestrator_explicit_tot_alias_and_custom_registration() -> None:
    orch = PatternOrchestrator(SimpleEchoLLM())
    custom = DummyPattern("tree_of_thoughts", output="alias-hit")
    orch.register_pattern("tot", custom)
    res = await orch.execute("Any prompt", pattern="tot")
    assert res.output == "alias-hit"
    assert res.metadata["auto_selected"] is False
    assert res.metadata["selector_confidence"] == 1.0

    with pytest.raises(ValueError, match="non-empty"):
        orch.register_pattern("   ", custom)


async def test_orchestrator_rejects_unknown_and_disabled_explicit_pattern() -> None:
    orch = PatternOrchestrator(
        SimpleEchoLLM(),
        config={"patterns": {"tree_of_thoughts": {"enabled": False}}},
    )
    assert "tree_of_thoughts" not in orch.list_patterns()
    assert "tree_of_thoughts" in orch.list_patterns(include_disabled=True)

    with pytest.raises(ValueError, match="Unknown reasoning pattern"):
        await orch.execute("hi", pattern="magic")
    with pytest.raises(ValueError, match="disabled"):
        await orch.execute("hi", pattern="tot")


async def test_orchestrator_redirects_disabled_auto_selection_to_fallback() -> None:
    orch = PatternOrchestrator(
        SimpleEchoLLM(),
        config={"patterns": {"tree_of_thoughts": {"enabled": False}}},
    )
    orch.register_pattern("react", DummyPattern("react", output="safe-react"))
    res = await orch.execute("Optimize annual budget allocation across competing constraints.")
    assert res.output == "safe-react"
    assert res.metadata["selected_pattern"] == "react"


async def test_orchestrator_falls_back_to_react_on_runtime_exception() -> None:
    orch = PatternOrchestrator(SimpleEchoLLM())
    orch.register_pattern(
        "tree_of_thoughts", DummyPattern("tree_of_thoughts", error=RuntimeError("boom"))
    )
    orch.register_pattern("react", DummyPattern("react", output="recovered-via-react"))
    res = await orch.execute("Explore strategy options", pattern="tot")
    assert res.success is True
    assert res.output == "recovered-via-react"
    assert res.metadata["fallback_used"] is True
    assert res.metadata["primary_pattern"] == "tree_of_thoughts"
    assert "boom" in res.metadata["primary_error"]


async def test_orchestrator_falls_back_to_react_on_timeout() -> None:
    orch = PatternOrchestrator(SimpleEchoLLM(), config={"orchestrator": {"timeout_seconds": 0.05}})
    orch.register_pattern("reflexion", DummyPattern("reflexion", delay_seconds=0.3))
    orch.register_pattern("react", DummyPattern("react", output="fast-fallback"))
    res = await orch.execute("Retry task", pattern="reflexion")
    assert res.success is True
    assert res.output == "fast-fallback"
    assert res.metadata["fallback_used"] is True
    assert "timed out" in res.metadata["primary_error"].lower()


async def test_orchestrator_returns_error_result_when_fallback_disabled_or_fails() -> None:
    orch_no_fb = PatternOrchestrator(
        SimpleEchoLLM(), config={"orchestrator": {"enable_fallback": False}}
    )
    orch_no_fb.register_pattern(
        "reflexion", DummyPattern("reflexion", error=ValueError("bad state"))
    )
    res1 = await orch_no_fb.execute("Task", pattern="reflexion")
    assert res1.success is False
    assert "bad state" in (res1.error_message or "")

    orch_both_fail = PatternOrchestrator(SimpleEchoLLM())
    orch_both_fail.register_pattern(
        "reflexion", DummyPattern("reflexion", error=RuntimeError("err1"))
    )
    orch_both_fail.register_pattern("react", DummyPattern("react", error=RuntimeError("err2")))
    res2 = await orch_both_fail.execute("Task", pattern="reflexion")
    assert res2.success is False
    assert "err1" in (res2.error_message or "")
    assert "err2" in (res2.error_message or "")


async def test_orchestrator_recovers_when_selector_raises() -> None:
    class BrokenSelector(PatternSelector):
        async def select(self, task: str, context: Any = None) -> PatternRecommendation:
            raise RuntimeError("selector offline")

    orch = PatternOrchestrator(SimpleEchoLLM(), selector=BrokenSelector())
    orch.register_pattern("react", DummyPattern("react", output="default-ok"))
    res = await orch.execute("Any question", pattern="auto")
    assert res.success is True
    assert res.output == "default-ok"
    assert res.metadata["selector_confidence"] == 0.0


async def test_orchestrator_wraps_execution_with_injected_recorder() -> None:
    recorder = TrajectoryRecorder(enabled=True)
    orch = PatternOrchestrator(SimpleEchoLLM(), recorder=recorder)
    res = await orch.execute("What is NRR?", pattern="react")
    assert res.success is True
    assert res.output == "echo-answer"
    assert res.trajectory.total_steps == 1
