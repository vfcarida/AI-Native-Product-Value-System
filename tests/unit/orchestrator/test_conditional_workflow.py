"""Unit tests for Condition, BranchStage, ChoiceStage, and built-in predicates (W5-02)."""

from __future__ import annotations

import pytest

from product_value_system.orchestrator import (
    BranchStage,
    ChoiceStage,
    Condition,
    SkipPolicy,
    Stage,
    WorkflowContext,
    WorkflowStageResult,
    always_false,
    always_true,
    input_equals,
    metadata_equals,
    metadata_in,
    metadata_truthy,
    previous_stage_failed,
    previous_stage_succeeded,
    result_contains,
    result_equals,
    stage_was_skipped,
)
from product_value_system.orchestrator.trajectory_recorder import TrajectoryRecorder

pytestmark = pytest.mark.unit


def _track_stage(name: str, log: list[str], *, fail: bool = False) -> Stage:
    def _run() -> str:
        log.append(name)
        if fail:
            raise RuntimeError(f"boom:{name}")
        return f"ok:{name}"

    return Stage(name=name, executor=_run)


def test_metadata_equals_true_and_false() -> None:
    cond = metadata_equals("env", "production")
    assert cond.evaluate(WorkflowContext(metadata={"env": "production"})) is True
    assert cond.evaluate(WorkflowContext(metadata={"env": "staging"})) is False


def test_metadata_in_and_truthy_and_input_equals() -> None:
    ctx = WorkflowContext(inputs={"mode": "batch"}, metadata={"tier": "gold", "flag": [1]})
    assert metadata_in("tier", ["gold", "platinum"]).evaluate(ctx) is True
    assert metadata_in("tier", ["bronze"]).evaluate(ctx) is False
    assert metadata_truthy("flag").evaluate(ctx) is True
    assert metadata_truthy("missing").evaluate(ctx) is False
    assert input_equals("mode", "batch").evaluate(ctx) is True
    assert input_equals("mode", "stream").evaluate(ctx) is False


def test_result_contains_and_result_equals() -> None:
    ctx = WorkflowContext()
    ctx.record_result(WorkflowStageResult(stage_name="scan", output="detected sensitive PII tag"))
    ctx.record_result(WorkflowStageResult(stage_name="meta", output={"risk": "high"}))
    ctx.record_result(WorkflowStageResult(stage_name="empty", output=None))
    assert result_contains("scan", "sensitive").evaluate(ctx) is True
    assert result_contains("scan", "clean").evaluate(ctx) is False
    assert result_contains("meta", "high").evaluate(ctx) is True
    assert result_contains("empty", "x").evaluate(ctx) is False
    assert result_contains("missing", "x").evaluate(ctx) is False
    assert result_equals("meta", {"risk": "high"}).evaluate(ctx) is True
    assert result_equals("missing", 1).evaluate(ctx) is False


def test_previous_stage_status_predicates() -> None:
    ctx = WorkflowContext()
    ctx.record_result(WorkflowStageResult(stage_name="ok", succeeded=True))
    ctx.record_result(WorkflowStageResult(stage_name="bad", failed=True))
    ctx.record_result(WorkflowStageResult(stage_name="skp", skipped=True))
    assert previous_stage_succeeded("ok").evaluate(ctx) is True
    assert previous_stage_succeeded("bad").evaluate(ctx) is False
    assert previous_stage_failed("bad").evaluate(ctx) is True
    assert previous_stage_failed("ok").evaluate(ctx) is False
    assert stage_was_skipped("skp").evaluate(ctx) is True
    assert stage_was_skipped("ok").evaluate(ctx) is False


def test_always_true_and_always_false() -> None:
    ctx = WorkflowContext()
    assert always_true().evaluate(ctx) is True
    assert always_false().evaluate(ctx) is False


def test_boolean_composition_and_or_not_and_operators() -> None:
    ctx = WorkflowContext(metadata={"env": "production", "risk": "low", "blocked": False})
    c_prod = metadata_equals("env", "production")
    c_low = metadata_equals("risk", "low")
    c_high = metadata_equals("risk", "high")
    c_blocked = metadata_truthy("blocked")

    assert Condition.AND(c_prod, c_low).evaluate(ctx) is True
    assert Condition.AND(c_prod, c_high).evaluate(ctx) is False
    assert Condition.OR(c_high, c_low).evaluate(ctx) is True
    assert Condition.OR(c_high, c_blocked).evaluate(ctx) is False
    assert Condition.NOT(c_blocked).evaluate(ctx) is True
    assert ((c_prod & (c_low | c_high)) & ~c_blocked).evaluate(ctx) is True


def test_empty_and_or_raise_value_error() -> None:
    with pytest.raises(ValueError, match="AND"):
        Condition.AND()
    with pytest.raises(ValueError, match="OR"):
        Condition.OR()


def test_condition_error_logs_and_uses_default_or_fallback() -> None:
    def _boom(_ctx: WorkflowContext) -> bool:
        raise KeyError("missing key")

    ctx = WorkflowContext(metadata={"safe": True})
    no_fb = Condition(predicate=_boom, description="broken check")
    assert no_fb.evaluate(ctx) is False
    assert any(ev.event_type == "condition_error" for ev in ctx.audit_trail)

    with_fb = Condition(
        predicate=_boom,
        description="broken check with fallback",
        fallback=metadata_truthy("safe"),
    )
    assert with_fb.evaluate(ctx) is True


async def test_branch_stage_takes_then_branch() -> None:
    log: list[str] = []
    ctx = WorkflowContext(metadata={"env": "production"})
    branch = BranchStage(
        name="deploy_branch",
        condition=metadata_equals("env", "production"),
        then_stages=[_track_stage("prod_deploy", log)],
        else_stages=[_track_stage("staging_deploy", log)],
    )
    res = await branch.execute(ctx)
    assert res.succeeded is True
    assert res.branch_taken == "then"
    assert log == ["prod_deploy"]
    assert ctx.branches_taken["deploy_branch"] == "then"


async def test_branch_stage_takes_else_branch_on_false_and_on_error() -> None:
    log: list[str] = []
    ctx = WorkflowContext(metadata={"env": "dev"})
    branch = BranchStage(
        name="b1",
        condition=Condition(
            predicate=lambda _c: (_ for _ in ()).throw(RuntimeError("x")), description="err"
        ),
        then_stages=[_track_stage("then_s", log)],
        else_stages=[_track_stage("else_s", log)],
    )
    res = await branch.execute(ctx)
    assert res.branch_taken == "else"
    assert log == ["else_s"]


async def test_branch_stage_propagates_sub_stage_failure_and_stops() -> None:
    log: list[str] = []
    ctx = WorkflowContext()
    branch = BranchStage(
        name="b_fail",
        condition=always_true(),
        then_stages=[_track_stage("first", log, fail=True), _track_stage("second", log)],
    )
    res = await branch.execute(ctx)
    assert res.failed is True
    assert log == ["first"]
    assert res.error is not None


async def test_branch_stage_default_condition_selects_else() -> None:
    log: list[str] = []
    branch = BranchStage(name="b_def", else_stages=[_track_stage("fallback", log)])
    res = await branch.execute(WorkflowContext())
    assert res.branch_taken == "else"
    assert log == ["fallback"]


async def test_branch_stage_respects_skip_policy() -> None:
    log: list[str] = []
    branch = BranchStage(
        name="b_skip",
        condition=always_true(),
        then_stages=[_track_stage("never", log)],
        skip_policy=SkipPolicy(lambda _c: True, "disabled"),
    )
    res = await branch.execute(WorkflowContext())
    assert res.skipped is True
    assert log == []


@pytest.mark.parametrize(
    ("product_type", "expected_stage"),
    [
        ("prototype", "fast"),
        ("mvp", "balanced"),
        ("beta", "beta_path"),
        ("enterprise", "enterprise_path"),
        ("production", "rigorous"),
        ("unknown", "default_path"),
    ],
)
async def test_choice_stage_five_branches_and_default_fallback(
    product_type: str,
    expected_stage: str,
) -> None:
    log: list[str] = []
    ctx = WorkflowContext(metadata={"product_type": product_type})
    choice = ChoiceStage(
        name="routing",
        choices=[
            (metadata_equals("product_type", "prototype"), [_track_stage("fast", log)]),
            (metadata_equals("product_type", "mvp"), [_track_stage("balanced", log)]),
            (metadata_equals("product_type", "beta"), [_track_stage("beta_path", log)]),
            (metadata_equals("product_type", "enterprise"), [_track_stage("enterprise_path", log)]),
            (metadata_equals("product_type", "production"), [_track_stage("rigorous", log)]),
        ],
        default_stages=[_track_stage("default_path", log)],
    )
    res = await choice.execute(ctx)
    assert res.succeeded is True
    assert log == [expected_stage]
    assert expected_stage in ctx.execution_history


async def test_choice_stage_respects_skip_policy() -> None:
    choice = ChoiceStage(
        name="c_skip",
        choices=[(always_true(), [Stage("s1", lambda: 1)])],
        skip_policy=SkipPolicy(lambda _c: True, "skip choice"),
    )
    res = await choice.execute(WorkflowContext())
    assert res.skipped is True


async def test_branch_stage_records_step_to_active_trajectory_recorder() -> None:
    recorder = TrajectoryRecorder(enabled=True, storage_type="memory")
    branch = BranchStage(
        name="traced_branch",
        condition=metadata_equals("env", "prod"),
        then_stages=[Stage("deploy_prod", lambda: "ok")],
    )
    async with recorder.capture_trajectory("release task", "orchestrator"):
        await branch.execute(WorkflowContext(metadata={"env": "prod"}))
    traj = recorder.last_trajectory
    assert traj is not None
    assert any(
        step.action == "workflow.branch.traced_branch"
        and step.action_input.get("branch_taken") == "then"
        for step in traj.steps
    )
