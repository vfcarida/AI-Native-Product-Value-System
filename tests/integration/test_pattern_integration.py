"""Offline integration tests and opt-in live stubs for the Agent Pattern Library (W4-02)."""

from __future__ import annotations

import asyncio
import json
import os
from datetime import UTC, datetime
from typing import Any

import pytest

from product_value_system.agents.base_agent import AgentResult, BaseAgent
from product_value_system.agents.patterns import (
    PatternConfig,
    ReActPattern,
    ReflexionPattern,
    TreeOfThoughtsPattern,
)
from product_value_system.evaluation.trajectory_evaluator import TrajectoryEvaluator
from product_value_system.harness.tools import ToolRegistry
from product_value_system.orchestrator.pattern_orchestrator import PatternOrchestrator
from product_value_system.orchestrator.trajectory_recorder import TrajectoryRecorder
from product_value_system.policy.engine import AuthorizationDecision, Decision, PolicyEngine


class _DeterministicIntegrationLLM:
    """Offline stateful adapter answering ReAct, Reflexion, and ToT workflows cleanly."""

    def __init__(self, *, tag: str = "ok") -> None:
        self.tag = tag
        self.seen_by_task: dict[str, int] = {}

    async def generate(self, prompt: str, **_kwargs: Any) -> dict[str, Any]:
        await asyncio.sleep(0.002)
        lower = prompt.lower()

        if "is_solution" in lower and "candidate thought" in lower:
            is_best = "winning option" in lower or self.tag.lower() in lower
            return {
                "text": json.dumps({"score": 9.2 if is_best else 5.5, "is_solution": is_best}),
                "tokens_used": 18,
            }
        if "propose exactly" in lower or "reasoning path so far" in lower:
            return {
                "text": (
                    f"1. SOLUTION: Winning option ({self.tag})\n"
                    f"2. Secondary option ({self.tag})\n"
                    f"3. Conservative fallback ({self.tag})"
                ),
                "tokens_used": 28,
            }
        if "failure reason" in lower and "lessons learned" not in lower:
            return {
                "text": "Apply verified tag suffix and include rollback validation.",
                "tokens_used": 22,
            }

        # ReAct / inner Reflexion loop
        if "apply verified tag suffix" in lower:
            return {
                "text": (
                    "Thought: Incorporating reflection lesson.\n"
                    f"Final Answer: verified-{self.tag}-rollback"
                ),
                "tokens_used": 24,
            }
        if "observation:" in lower and "metric_value" in lower:
            return {
                "text": (
                    f"Thought: Tool returned verified metric.\nFinal Answer: react-{self.tag}-42"
                ),
                "tokens_used": 20,
            }
        if "needs_draft" in lower:
            return {
                "text": f"Thought: Initial unverified draft.\nFinal Answer: draft-{self.tag}",
                "tokens_used": 16,
            }
        if "ledger_metric" in lower and "authorizationerror" not in lower:
            return {
                "text": (
                    'Thought: Fetch ledger metric first.\nAction: ledger_metric[{"kpi": "arr"}]'
                ),
                "tokens_used": 19,
            }
        if "authorizationerror" in lower:
            return {
                "text": (
                    "Thought: Tool denied by policy; report transparently.\n"
                    "Final Answer: policy-denied-handled"
                ),
                "tokens_used": 17,
            }
        return {
            "text": f"Thought: Direct synthesis.\nFinal Answer: direct-{self.tag}",
            "tokens_used": 15,
        }


class _AllowDenyPolicy(PolicyEngine):
    """Lightweight PolicyEngine subclass controlling tool access deterministically."""

    def __init__(self, allowed_tools: set[str]) -> None:
        self._allowed = allowed_tools

    def authorize(
        self,
        principal: dict[str, Any],
        action: dict[str, Any],
        resource: dict[str, Any],
        context: dict[str, Any],
    ) -> AuthorizationDecision:
        tool_name = str(resource.get("name", ""))
        agent_name = str(principal.get("name", ""))
        allowed = tool_name in self._allowed
        return AuthorizationDecision(
            decision=Decision.ALLOW if allowed else Decision.DENY,
            reason="allowed by test policy" if allowed else f"{agent_name} denied {tool_name}",
            policies_matched=["test-policy"],
            timestamp=datetime.now(UTC),
        )


class _MetricTool:
    name = "ledger_metric"
    description = "Return deterministic ARR metric for integration tests."
    parameters = {"type": "object", "properties": {"kpi": {"type": "string"}}}

    async def execute(self, kpi: str = "arr") -> dict[str, Any]:
        return {"kpi": kpi, "metric_value": 42}


class _SampleAgent(BaseAgent):
    async def _execute_impl(
        self, input_artifact: dict[str, Any], harness: Any, context: Any
    ) -> AgentResult:
        raise NotImplementedError


@pytest.mark.integration
@pytest.mark.parametrize("idx", range(10))
async def test_react_integration_scenarios(idx: int) -> None:
    tools = {"ledger_metric": lambda kpi="arr": {"kpi": kpi, "metric_value": 42, "case": idx}}
    orch = PatternOrchestrator.from_config(_DeterministicIntegrationLLM(tag=f"r{idx}"), tools)
    res = await orch.execute(f"What is the latest ARR KPI for quarter case {idx}?", pattern="auto")
    assert res.success is True
    assert res.metadata["selected_pattern"] == "react"
    assert res.output == f"react-r{idx}-42"
    assert res.trajectory.tool_calls == 1


@pytest.mark.integration
@pytest.mark.parametrize("idx", range(10))
async def test_reflexion_integration_scenarios(idx: int) -> None:
    def verifier(out, _t, _task):
        return ("rollback" in out, "Missing rollback confirmation")

    orch = PatternOrchestrator.from_config(
        _DeterministicIntegrationLLM(tag=f"fx{idx}"), verifier=verifier
    )
    res = await orch.execute(
        f"Prepare release checklist needs_draft case {idx}.",
        pattern="auto",
        context={"failure_history": [f"Prior draft {idx} missed rollback check"]},
    )
    assert res.success is True
    assert res.metadata["selected_pattern"] == "reflexion"
    assert res.metadata["reflection_cycles"] == 1
    assert res.output == f"verified-fx{idx}-rollback"


@pytest.mark.integration
@pytest.mark.parametrize("idx", range(10))
async def test_tot_integration_scenarios(idx: int) -> None:
    orch = PatternOrchestrator.from_config(_DeterministicIntegrationLLM(tag=f"t{idx}"))
    res = await orch.execute(
        f"Explore 3 alternative pricing strategies and weigh trade-offs for cohort {idx}.",
        pattern="auto",
    )
    assert res.success is True
    assert res.metadata["selected_pattern"] == "tree_of_thoughts"
    assert f"t{idx}" in res.output
    assert res.metadata["tree_stats"]["candidate_nodes"] == 3


@pytest.mark.integration
async def test_react_with_real_tool_registry_allow_and_deny() -> None:
    allow_registry = ToolRegistry(_AllowDenyPolicy({"ledger_metric"}), validate_outputs=False)
    allow_registry.register(_MetricTool())
    ok_res = await ReActPattern(
        _DeterministicIntegrationLLM(tag="pol"),
        allow_registry,
        PatternConfig(agent_name="discovery", max_iterations=4),
    ).execute("Fetch ARR ledger_metric.")
    assert ok_res.success is True
    assert ok_res.output == "react-pol-42"

    deny_registry = ToolRegistry(_AllowDenyPolicy(set()), validate_outputs=False)
    deny_registry.register(_MetricTool())
    deny_res = await ReActPattern(
        _DeterministicIntegrationLLM(tag="pol"),
        deny_registry,
        PatternConfig(agent_name="discovery", max_iterations=4),
    ).execute("Fetch ARR ledger_metric.")
    assert deny_res.success is True
    assert deny_res.output == "policy-denied-handled"
    assert deny_res.metadata["tool_errors"] == 1


@pytest.mark.integration
async def test_pattern_trajectories_grade_cleanly_with_w401_evaluator() -> None:
    recorder = TrajectoryRecorder(enabled=True)
    orch = PatternOrchestrator.from_config(
        _DeterministicIntegrationLLM(tag="eval"),
        {"ledger_metric": lambda kpi="arr": {"kpi": kpi, "metric_value": 42}},
        recorder=recorder,
    )
    evaluator = TrajectoryEvaluator()
    for pat in ("react", "reflexion", "tree_of_thoughts"):
        res = await orch.execute(f"Evaluate {pat} trajectory behavior.", pattern=pat)
        assert res.success is True
        report = await evaluator.evaluate(res.trajectory)
        assert 0.0 <= report.overall_score <= 100.0
        assert len(report.judge_results) == 4


@pytest.mark.integration
async def test_base_agent_optional_select_reasoning_pattern_hook() -> None:
    agent = _SampleAgent(
        name="discovery",
        version="1.0.0",
        capabilities=["analysis"],
        required_tools=["ledger_metric"],
        input_schema={},
        output_schema={},
    )
    rec_auto = await agent.select_reasoning_pattern("Fetch current ARR from the ledger.")
    assert rec_auto.pattern_name == "react"
    assert rec_auto.features["tool_count"] == 1

    rec_override = await agent.select_reasoning_pattern(
        "Fetch current ARR from the ledger.", preferred_pattern="tot"
    )
    assert rec_override.pattern_name == "tree_of_thoughts"


@pytest.mark.integration
async def test_concurrent_executions_on_shared_pattern_instances_have_no_crosstalk() -> None:
    class TaskTaggedLLM:
        async def generate(self, prompt: str, **_kwargs: Any) -> dict[str, Any]:
            await asyncio.sleep(0.005)
            marker = "unknown"
            for tok in prompt.split():
                if tok.startswith("JOB-"):
                    marker = tok.strip(".,:?[]\"'")
                    break
            lower = prompt.lower()
            if "is_solution" in lower and "candidate thought" in lower:
                return {"text": '{"score": 9.0, "is_solution": true}', "tokens_used": 10}
            if "generate exactly" in lower or "current reasoning path" in lower:
                return {"text": f"1. SOLUTION: solved-{marker}\n2. alt-{marker}", "tokens_used": 12}
            return {
                "text": f"Thought: Done for {marker}.\nFinal Answer: solved-{marker}",
                "tokens_used": 11,
            }

    shared_llm = TaskTaggedLLM()
    shared_react = ReActPattern(shared_llm, config=PatternConfig(max_iterations=3))
    shared_reflexion = ReflexionPattern(
        shared_llm, config=PatternConfig(max_iterations=3, max_reflections=1)
    )
    shared_tot = TreeOfThoughtsPattern(
        shared_llm, config=PatternConfig(branching_factor=2, top_k_branches=1, max_depth=2)
    )

    coros = []
    expected = []
    for i in range(4):
        coros.append(shared_react.execute(f"What is status of JOB-R{i}?"))
        expected.append(f"JOB-R{i}")
        coros.append(shared_reflexion.execute(f"Verify JOB-F{i}"))
        expected.append(f"JOB-F{i}")
        coros.append(shared_tot.execute(f"Explore options for JOB-T{i}"))
        expected.append(f"JOB-T{i}")

    results = await asyncio.gather(*coros)
    assert len(results) == 12
    for res, marker in zip(results, expected, strict=True):
        assert res.success is True
        assert marker in res.output
        assert res.trajectory.task.find(marker) != -1


@pytest.mark.integration_real
@pytest.mark.parametrize("pattern_name", ["react", "reflexion", "tree_of_thoughts"])
def test_live_provider_pattern_smoke_stub(pattern_name: str) -> None:
    if not (os.getenv("OPENAI_API_KEY") or os.getenv("ANTHROPIC_API_KEY")):
        pytest.skip(f"Live API key not configured; skipping live {pattern_name} smoke test.")
    pytest.skip("Configure a live ModelAdapter fixture when executing real provider suites.")
