"""Backward compatibility and conditional extension tests for ValueStreamStateMachine (W8-06)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from product_value_system.orchestrator.conditional_state_machine import WorkflowContext
from product_value_system.orchestrator.state_machine import (
    StageResult,
    StageStatus,
    ValueStreamRun,
    ValueStreamStateMachine,
)


def _complete_stage(
    run: ValueStreamRun,
    stage_name: str,
    status: StageStatus = StageStatus.COMPLETED,
) -> None:
    run.add_stage_result(
        StageResult(
            stage_name=stage_name,
            status=status,
            started_at=datetime.now(UTC),
            completed_at=datetime.now(UTC),
        )
    )
    run.current_stage = stage_name


def test_linear_progression_backward_compatible() -> None:
    """Default ValueStreamStateMachine traverses STAGE_ORDER linearly unchanged."""
    run = ValueStreamRun(problem_id="legacy-001")
    sm = ValueStreamStateMachine(run)

    visited: list[str] = []
    while True:
        nxt = sm.get_next_stage()
        if nxt is None:
            break
        visited.append(nxt)
        _complete_stage(run, nxt)
        assert sm.can_advance(nxt) is True

    assert visited == ValueStreamStateMachine.STAGE_ORDER
    assert sm.is_complete() is True


def test_can_advance_returns_false_for_missing_or_failed_stage() -> None:
    """can_advance rejects unexecuted and failed stages."""
    run = ValueStreamRun(problem_id="legacy-002")
    sm = ValueStreamStateMachine(run)

    assert sm.can_advance("problem_analysis") is False
    _complete_stage(run, "problem_analysis", status=StageStatus.FAILED)
    assert sm.can_advance("problem_analysis") is False
    assert sm.is_complete() is False


def test_can_advance_accepts_skipped_stage() -> None:
    """Skipped stages do not permanently block linear progression."""
    run = ValueStreamRun(problem_id="cond-001")
    sm = ValueStreamStateMachine(run)

    _complete_stage(run, "discovery", status=StageStatus.SKIPPED)
    assert sm.can_advance("discovery") is True


def test_opt_in_stage_condition_skips_stage_with_context() -> None:
    """Configured stage condition skips non-matching stages when context is supplied."""
    run = ValueStreamRun(problem_id="cond-002")
    sm = ValueStreamStateMachine(run)
    sm.set_stage_condition("review_security", "result.score > 0.8")

    _complete_stage(run, "review_architecture")
    low_ctx = WorkflowContext(last_result={"score": 0.4})
    assert sm.get_next_stage(context=low_ctx) == "build"
    assert "review_security" in sm.skipped_stages


def test_opt_in_stage_condition_executes_when_satisfied() -> None:
    """Configured stage condition allows stage when predicate holds."""
    run = ValueStreamRun(problem_id="cond-003")
    sm = ValueStreamStateMachine(run)
    sm.set_stage_condition("review_security", lambda ctx: ctx.last_result["risk"] == "high")

    _complete_stage(run, "review_architecture")
    high_ctx = WorkflowContext(last_result={"risk": "high"})
    assert sm.get_next_stage(context=high_ctx) == "review_security"


def test_opt_in_decision_gate_routes_value_stream() -> None:
    """Decision gate attached after discovery routes directly to chosen stage."""
    run = ValueStreamRun(problem_id="cond-004")
    sm = ValueStreamStateMachine(run)
    sm.add_decision_gate(
        "discovery",
        {
            "result.score > 0.8": "specification",
            "default": "decision_gate",
        },
    )

    _complete_stage(run, "discovery")
    high_ctx = WorkflowContext(last_result={"score": 0.92})
    low_ctx = WorkflowContext(last_result={"score": 0.30})
    assert sm.get_next_stage(context=high_ctx) == "specification"
    assert sm.get_next_stage(context=low_ctx) == "decision_gate"


def test_dynamic_add_and_remove_stage() -> None:
    """Stages can be inserted after an anchor or removed dynamically."""
    run = ValueStreamRun(problem_id="dyn-001")
    sm = ValueStreamStateMachine(run, stage_order=["discovery", "build", "release_decision"])
    sm.add_stage("security_audit", after="discovery")
    assert sm.stages == ["discovery", "security_audit", "build", "release_decision"]

    assert sm.remove_stage("build") is True
    assert sm.remove_stage("nonexistent") is False
    assert sm.stages == ["discovery", "security_audit", "release_decision"]


@pytest.mark.asyncio
async def test_to_conditional_state_machine_bridge() -> None:
    """ValueStreamStateMachine bridges cleanly to async ConditionalStateMachine."""
    run = ValueStreamRun(problem_id="bridge-001")
    sm = ValueStreamStateMachine(run, stage_order=["discovery", "experiment", "deployment"])
    sm.set_stage_condition("experiment", "result.score > 0.5")

    async def _discovery(ctx: WorkflowContext) -> dict[str, Any]:
        return {"score": ctx.input_data["score"]}

    async def _experiment(_ctx: WorkflowContext) -> dict[str, Any]:
        return {"ran": True}

    async def _deployment(_ctx: WorkflowContext) -> dict[str, Any]:
        return {"deployed": True}

    machine = sm.to_conditional_state_machine(
        {
            "discovery": _discovery,
            "experiment": _experiment,
            "deployment": _deployment,
        }
    )
    res = await machine.execute(WorkflowContext(input_data={"score": 0.25}))
    assert res.succeeded is True
    assert res.stages_executed == ["discovery", "deployment"]
    assert res.stages_skipped == ["experiment"]
