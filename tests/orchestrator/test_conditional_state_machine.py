"""Comprehensive tests for ConditionalStateMachine (W8-06)."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from product_value_system.harness.enhanced_harness import EnhancedAgentLoop
from product_value_system.orchestrator.conditional_state_machine import (
    ConditionalStateMachine,
    CycleDetectedError,
    WorkflowContext,
    WorkflowValidationError,
)
from product_value_system.orchestrator.retry_strategy import RetryConfig
from product_value_system.orchestrator.workflow_result import (
    WorkflowContext as EngineWorkflowContext,
)
from product_value_system.orchestrator.workflow_result import WorkflowStageResult


@pytest.mark.asyncio
async def test_stage_skipped_when_condition_false() -> None:
    """Stage is skipped and logged in trace when callable condition returns False."""
    machine = ConditionalStateMachine()

    async def stage_a(_ctx: WorkflowContext) -> dict[str, Any]:
        return {"score": 0.3}

    async def stage_b(_ctx: WorkflowContext) -> dict[str, Any]:
        return {"executed": True}

    machine.add_stage("stage_a", stage_a)
    machine.add_stage("stage_b", stage_b, condition=lambda ctx: ctx.last_result["score"] > 0.5)

    result = await machine.execute(WorkflowContext(input_data={}))
    assert result.succeeded is True
    assert result.stages_executed == ["stage_a"]
    assert result.stages_skipped == ["stage_b"]


@pytest.mark.asyncio
async def test_stage_executed_when_condition_true() -> None:
    """Stage executes when callable condition evaluates to True."""
    machine = ConditionalStateMachine()

    async def stage_a(_ctx: WorkflowContext) -> dict[str, Any]:
        return {"score": 0.8}

    async def stage_b(_ctx: WorkflowContext) -> dict[str, Any]:
        return {"executed": True}

    machine.add_stage("stage_a", stage_a)
    machine.add_stage("stage_b", stage_b, condition=lambda ctx: ctx.last_result["score"] > 0.5)

    result = await machine.execute(WorkflowContext(input_data={}))
    assert result.stages_executed == ["stage_a", "stage_b"]
    assert result.stages_skipped == []


@pytest.mark.asyncio
async def test_string_expression_condition_skip_and_continue() -> None:
    """String expression conditions work cleanly and continue to downstream stages."""
    machine = ConditionalStateMachine()
    machine.add_stage("concept", lambda _ctx: {"score": 0.4})
    machine.add_stage("experiment", lambda _ctx: {"tested": True}, condition="result.score > 0.5")
    machine.add_stage("deployment", lambda _ctx: {"live": True})

    result = await machine.execute(WorkflowContext())
    assert result.stages_executed == ["concept", "deployment"]
    assert result.stages_skipped == ["experiment"]


@pytest.mark.asyncio
async def test_decision_gate_branches_without_sibling_fallthrough() -> None:
    """Decision gate selects matching branch and never falls through into sibling branches."""
    machine = ConditionalStateMachine()

    async def experiment(_ctx: WorkflowContext) -> dict[str, Any]:
        return {"score": 0.9}

    async def optimization_a(_ctx: WorkflowContext) -> dict[str, Any]:
        return {"strategy": "aggressive"}

    async def optimization_b(_ctx: WorkflowContext) -> dict[str, Any]:
        return {"strategy": "balanced"}

    machine.add_stage("experiment", experiment)
    machine.add_decision_gate(
        "decision",
        {
            "result['score'] > 0.8": "optimization_a",
            "default": "optimization_b",
        },
    )
    machine.add_stage("optimization_a", optimization_a)
    machine.add_stage("optimization_b", optimization_b)
    machine.set_transition("experiment", "decision")
    machine.set_transition("decision", "optimization_a")

    result = await machine.execute(WorkflowContext(input_data={}))
    assert result.stages_executed == ["experiment", "optimization_a"]
    assert "optimization_b" not in result.stages_executed
    assert len(result.branch_decisions) == 1
    assert result.branch_decisions[0]["selected_stage"] == "optimization_a"


@pytest.mark.asyncio
async def test_decision_gate_default_branch_and_join_stage() -> None:
    """Default branch executes when no rule matches and merges into deployment."""
    machine = ConditionalStateMachine()
    machine.add_stage("experiment", lambda _ctx: {"score": 0.2})
    machine.add_decision_gate(
        "gate",
        {"result.score > 0.8": "opt_high", "result.score > 0.5": "opt_mid", "default": "opt_low"},
    )
    machine.add_stage("opt_high", lambda _ctx: "high")
    machine.add_stage("opt_mid", lambda _ctx: "mid")
    machine.add_stage("opt_low", lambda _ctx: "low")
    machine.add_stage("deploy", lambda _ctx: "done")

    machine.set_transition("experiment", "gate")
    machine.set_transition("opt_high", "deploy")
    machine.set_transition("opt_mid", "deploy")
    machine.set_transition("opt_low", "deploy")

    result = await machine.execute(WorkflowContext())
    assert result.stages_executed == ["experiment", "opt_low", "deploy"]
    assert result.branch_decisions[0]["decision"]["used_default"] is True


@pytest.mark.asyncio
async def test_retry_with_exponential_backoff_succeeds() -> None:
    """Flaky stage recovers on third attempt and records retry telemetry in trace."""
    machine = ConditionalStateMachine()
    attempts = {"count": 0}

    async def flaky_stage(_ctx: WorkflowContext) -> dict[str, Any]:
        attempts["count"] += 1
        if attempts["count"] < 3:
            raise RuntimeError("Transient provider timeout")
        return {"success": True}

    retry_config = RetryConfig(
        max_attempts=3,
        initial_backoff_seconds=0.01,
        backoff_multiplier=2.0,
        jitter=False,
    )
    machine.add_stage("flaky", flaky_stage, retry_config=retry_config)

    result = await machine.execute(WorkflowContext())
    assert result.succeeded is True
    assert result.stages_executed == ["flaky"]
    assert attempts["count"] == 3
    assert result.execution_trace[0]["retry"]["attempts"] == 3
    assert result.execution_trace[0]["retry"]["retries_performed"] == 2


@pytest.mark.asyncio
async def test_retry_exhaustion_aborts_by_default() -> None:
    """Workflow aborts with failed trace entry when retries exhaust."""
    machine = ConditionalStateMachine()

    async def always_fails(_ctx: WorkflowContext) -> None:
        raise RuntimeError("Persistent error")

    machine.add_stage(
        "broken",
        always_fails,
        retry_config=RetryConfig(max_attempts=2, initial_backoff_seconds=0.005, jitter=False),
    )
    machine.add_stage("after", lambda _ctx: "never")

    result = await machine.execute(WorkflowContext())
    assert result.succeeded is False
    assert result.stages_failed == ["broken"]
    assert "after" not in result.stages_executed
    assert result.error == "Persistent error"


@pytest.mark.asyncio
async def test_retry_skip_on_exhaustion_continues_workflow() -> None:
    """Stage with skip_on_exhaustion=True degrades gracefully and workflow completes."""
    machine = ConditionalStateMachine()

    async def always_fails(_ctx: WorkflowContext) -> None:
        raise RuntimeError("Optional enrichment unavailable")

    machine.add_stage("start", lambda _ctx: {"ok": True})
    machine.add_stage(
        "enrichment",
        always_fails,
        retry_config=RetryConfig(
            max_attempts=2,
            initial_backoff_seconds=0.005,
            jitter=False,
            skip_on_exhaustion=True,
        ),
    )
    machine.add_stage("finish", lambda _ctx: {"done": True})

    result = await machine.execute(WorkflowContext())
    assert result.succeeded is True
    assert result.stages_executed == ["start", "finish"]
    assert result.stages_skipped == ["enrichment"]


@pytest.mark.asyncio
async def test_stage_skip_on_failure_without_retry() -> None:
    """Stage marked skip_on_failure=True continues workflow on exception."""
    machine = ConditionalStateMachine()

    def failing_sync(_ctx: WorkflowContext) -> None:
        raise ValueError("Bad optional metric")

    machine.add_stage("optional", failing_sync, skip_on_failure=True)
    machine.add_stage("final", lambda _ctx: "ok")

    result = await machine.execute(WorkflowContext())
    assert result.succeeded is True
    assert result.stages_skipped == ["optional"]
    assert result.stages_executed == ["final"]


@pytest.mark.asyncio
async def test_dynamic_stage_add_remove_and_replace() -> None:
    """Stages can be added, replaced, and removed dynamically before or during execution."""
    machine = ConditionalStateMachine()
    machine.add_stage("a", lambda _ctx: 1)
    machine.add_stage("b", lambda _ctx: 2)
    machine.add_stage("c", lambda _ctx: 3)

    machine.replace_stage("b", lambda _ctx: 20)
    assert machine.remove_stage("c") is True
    assert machine.remove_stage("missing") is False

    # Add stage dynamically during execution of 'a'
    def mutate_and_return(_ctx: WorkflowContext) -> int:
        machine.add_stage("dynamic_d", lambda _c: 40)
        return 10

    machine.replace_stage("a", mutate_and_return)
    result = await machine.execute(WorkflowContext())
    assert result.stages_executed == ["a", "b", "dynamic_d"]
    assert result.context.get_stage_result("b") == 20
    assert result.context.get_stage_result("dynamic_d") == 40


def test_circular_dependency_detected_on_validate() -> None:
    """Explicit transition cycles fail fast with CycleDetectedError."""
    machine = ConditionalStateMachine()
    machine.add_stage("a", lambda _ctx: 1)
    machine.add_stage("b", lambda _ctx: 2)
    machine.set_transition("a", "b")
    machine.set_transition("b", "a")

    with pytest.raises(CycleDetectedError) as exc_info:
        machine.validate()
    assert "a -> b -> a" in str(exc_info.value)


def test_decision_gate_cycle_detected_on_validate() -> None:
    """Cycles formed through decision gate branches are detected."""
    machine = ConditionalStateMachine()
    machine.add_stage("a", lambda _ctx: {"retry": True})
    machine.add_decision_gate("gate", {"result.retry == True": "a"})
    machine.set_transition("a", "gate")

    with pytest.raises(CycleDetectedError):
        machine.validate()


def test_validation_rejects_unknown_transition_and_gate_targets() -> None:
    """Dangling transitions and unknown decision gate targets fail validation."""
    machine = ConditionalStateMachine()
    machine.add_stage("a", lambda _ctx: 1)
    machine.set_transition("a", "ghost")
    with pytest.raises(WorkflowValidationError, match="ghost"):
        machine.validate()

    machine2 = ConditionalStateMachine()
    machine2.add_stage("a", lambda _ctx: 1)
    machine2.add_decision_gate("g", {"result == 1": "missing_branch"})
    with pytest.raises(WorkflowValidationError, match="missing_branch"):
        machine2.validate()


@pytest.mark.asyncio
async def test_empty_workflow_returns_successful_empty_result() -> None:
    """Executing an empty ConditionalStateMachine completes cleanly."""
    machine = ConditionalStateMachine()
    result = await machine.execute(WorkflowContext(input_data={"x": 1}))
    assert result.succeeded is True
    assert result.stages_executed == []
    assert result.stages_skipped == []


@pytest.mark.asyncio
async def test_all_stages_skipped_completes_cleanly() -> None:
    """Workflow succeeds with empty stages_executed when every stage is skipped."""
    machine = ConditionalStateMachine()
    machine.add_stage("s1", lambda _ctx: 1, condition=lambda _ctx: False)
    machine.add_stage("s2", lambda _ctx: 2, condition="False")

    result = await machine.execute(WorkflowContext())
    assert result.succeeded is True
    assert result.stages_executed == []
    assert result.stages_skipped == ["s1", "s2"]


@pytest.mark.asyncio
async def test_condition_exception_logs_and_skips_stage() -> None:
    """Exceptions raised by callable conditions are treated safely as False (skip)."""
    machine = ConditionalStateMachine()

    def buggy_condition(_ctx: WorkflowContext) -> bool:
        raise KeyError("missing_key")

    machine.add_stage("s1", lambda _ctx: "ok", condition=buggy_condition)
    machine.add_stage("s2", lambda _ctx: "ran")

    result = await machine.execute(WorkflowContext())
    assert result.succeeded is True
    assert result.stages_skipped == ["s1"]
    assert result.stages_executed == ["s2"]


def test_context_update_is_immutable() -> None:
    """WorkflowContext.update produces an isolated copy without mutating prior snapshots."""
    ctx1 = WorkflowContext(input_data={"nested": [1]}, variables={"v": 1})
    ctx2 = ctx1.update(
        last_result={"score": 0.9},
        variables={"v": 2},
        stage_result=("s1", {"a": 1}),
    )
    ctx2.input_data["nested"].append(2)

    assert ctx1.input_data["nested"] == [1]
    assert ctx1.variables["v"] == 1
    assert ctx1.last_result is None
    assert ctx2.variables["v"] == 2
    assert ctx2.get_stage_result("s1") == {"a": 1}


def test_context_from_engine_context_interop() -> None:
    """WorkflowContext adapts W5-02 engine WorkflowContext transparently."""
    engine_ctx = EngineWorkflowContext(inputs={"feature": "auth"}, metadata={"tier": "pro"})
    engine_ctx.record_result(WorkflowStageResult(stage_name="discovery", output={"score": 0.85}))
    adapted = WorkflowContext.from_engine_context(engine_ctx)

    assert adapted.input_data == {"feature": "auth"}
    assert adapted.variables == {"tier": "pro"}
    assert adapted.last_result == {"score": 0.85}


@pytest.mark.asyncio
async def test_stage_timeout_triggers_failure() -> None:
    """Per-stage timeout_seconds aborts slow stages cleanly."""
    machine = ConditionalStateMachine()

    async def slow(_ctx: WorkflowContext) -> str:
        await asyncio.sleep(0.5)
        return "too_late"

    machine.add_stage("slow", slow, timeout_seconds=0.03)
    result = await machine.execute(WorkflowContext())
    assert result.succeeded is False
    assert result.stages_failed == ["slow"]


@pytest.mark.asyncio
async def test_enhanced_agent_loop_integration() -> None:
    """EnhancedAgentLoop.execute_conditional_workflow delegates cleanly to state machine."""
    machine = ConditionalStateMachine(name="harness_wf")
    machine.add_stage("discovery", lambda ctx: {"score": ctx.input_data["score"]})
    machine.add_stage("experiment", lambda _ctx: {"ran": True}, condition="result.score > 0.5")
    machine.add_stage("deploy", lambda _ctx: {"ok": True})

    loop = EnhancedAgentLoop(agent_type="product_agent", conditional_state_machine=machine)
    result = await loop.execute_conditional_workflow(input_data={"score": 0.2})

    assert result.succeeded is True
    assert result.stages_executed == ["discovery", "deploy"]
    assert result.stages_skipped == ["experiment"]
    assert result.context.metadata["agent_type"] == "product_agent"


@pytest.mark.asyncio
async def test_enhanced_agent_loop_requires_state_machine() -> None:
    """execute_conditional_workflow raises ValueError when no machine is configured."""
    loop = EnhancedAgentLoop(agent_type="product_agent")
    with pytest.raises(ValueError, match="ConditionalStateMachine"):
        await loop.execute_conditional_workflow(input_data={})


def test_to_mermaid_and_serialization() -> None:
    """Mermaid rendering and WorkflowResult.to_dict produce structured output."""
    machine = ConditionalStateMachine(name="viz")
    machine.add_stage("s1", lambda _ctx: 1)
    machine.add_decision_gate("g1", {"result == 1": "s2", "default": "s3"})
    machine.add_stage("s2", lambda _ctx: 2)
    machine.add_stage("s3", lambda _ctx: 3)
    machine.set_transition("s1", "g1")

    diagram = machine.to_mermaid()
    assert "flowchart LR" in diagram
    assert "s1 --> g1" in diagram
    assert 'g1 -->|"default"| s3' in diagram


@pytest.mark.asyncio
async def test_stage_skipping_reduces_latency_over_linear_baseline() -> None:
    """Skipping 4 of 8 stages reduces wall-clock latency by >= 35% vs linear baseline."""
    delay = 0.025

    async def work(_ctx: WorkflowContext) -> dict[str, Any]:
        await asyncio.sleep(delay)
        return {"score": 0.2}

    linear = ConditionalStateMachine(name="linear_bench")
    conditional = ConditionalStateMachine(name="conditional_bench")
    stage_names = [f"stage_{i}" for i in range(8)]
    for idx, name in enumerate(stage_names):
        linear.add_stage(name, work)
        cond = "result.score > 0.5" if idx in (4, 5, 6, 7) else None
        conditional.add_stage(name, work, condition=cond)

    t0 = time.perf_counter()
    res_linear = await linear.execute(WorkflowContext())
    linear_elapsed = time.perf_counter() - t0

    t1 = time.perf_counter()
    res_cond = await conditional.execute(WorkflowContext())
    cond_elapsed = time.perf_counter() - t1

    assert len(res_linear.stages_executed) == 8
    assert len(res_cond.stages_executed) == 4
    assert len(res_cond.stages_skipped) == 4
    reduction = 1.0 - (cond_elapsed / linear_elapsed)
    assert reduction >= 0.35


@pytest.mark.regression
class TestConditionalStateMachineRegression:
    """Regression suite guaranteeing linear backward compatibility."""

    @pytest.mark.asyncio
    async def test_linear_workflow_still_works(self) -> None:
        """Linear stages added without conditions or transitions run sequentially."""
        machine = ConditionalStateMachine()

        async def stage_a(_ctx: WorkflowContext) -> str:
            return "a"

        async def stage_b(_ctx: WorkflowContext) -> str:
            return "b"

        machine.add_stage("stage_a", stage_a)
        machine.add_stage("stage_b", stage_b)

        result = await machine.execute(WorkflowContext(input_data={}))
        assert result.stages_executed == ["stage_a", "stage_b"]
        assert result.to_dict()["succeeded"] is True
