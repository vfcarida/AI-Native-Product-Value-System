"""End-to-end integration tests for the Enhanced Workflow Engine (W5-02)."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

import pytest
import yaml

from product_value_system import orchestrator
from product_value_system.orchestrator import (
    BackoffStrategy,
    BranchStage,
    ChoiceStage,
    ParallelExecutionConfig,
    RetryPolicy,
    Stage,
    WorkflowContext,
    WorkflowCycleError,
    WorkflowEngine,
    WorkflowEngineConfig,
    WorkflowStageResult,
    already_completed,
    low_priority_if,
    metadata_equals,
    precondition_failed,
)
from product_value_system.orchestrator.state_machine import StageResult as LegacyStageResult
from product_value_system.orchestrator.trajectory_recorder import TrajectoryRecorder

pytestmark = pytest.mark.integration

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "workflows"


async def test_conditional_workflow_e2e_production_vs_prototype() -> None:
    def _build() -> list[Stage]:
        return [
            Stage("data_gathering", executor=lambda: {"rows": 10}),
            BranchStage(
                name="validation_branch",
                condition=metadata_equals("product_type", "production"),
                then_stages=[
                    Stage("full_validation", executor=lambda: "full-ok"),
                    Stage("security_review", executor=lambda: "sec-ok"),
                ],
                else_stages=[Stage("quick_validation", executor=lambda: "quick-ok")],
            ),
            Stage("deployment", executor=lambda: "deployed"),
        ]

    engine = WorkflowEngine()
    prod = await engine.execute_workflow(
        _build(), WorkflowContext(metadata={"product_type": "production"})
    )
    assert prod.succeeded is True
    assert "full_validation" in prod.executed_stages
    assert "security_review" in prod.executed_stages
    assert "quick_validation" not in prod.executed_stages
    assert prod.branches_taken["validation_branch"] == "then"

    proto = await engine.execute_workflow(
        _build(), WorkflowContext(metadata={"product_type": "prototype"})
    )
    assert "quick_validation" in proto.executed_stages
    assert "security_review" not in proto.executed_stages


async def test_five_independent_research_stages_achieve_at_least_3x_speedup() -> None:
    delay = 0.08

    def _research(name: str) -> Stage:
        async def _run() -> str:
            await asyncio.sleep(delay)
            return name

        return Stage(
            name=name, executor=_run, depends_on=["requirements"], estimated_duration=delay
        )

    names = ["market", "competitor", "interviews", "trends", "regulatory"]
    workflow = [
        Stage("requirements", executor=lambda: "req"),
        *(_research(n) for n in names),
        Stage("synthesis", executor=lambda: "done", depends_on=names),
    ]
    t0 = time.perf_counter()
    result = await WorkflowEngine().execute_workflow(workflow, WorkflowContext())
    wall = time.perf_counter() - t0
    speedup = (delay * len(names)) / wall
    assert result.succeeded is True
    assert result.peak_concurrency == 5
    assert speedup >= 3.0, f"Observed speedup {speedup:.2f}x < 3.0x"


async def test_dynamic_addition_of_three_stages_at_runtime() -> None:
    order: list[str] = []

    def _decide(ctx: WorkflowContext) -> str:
        order.append("decide")
        if ctx.get_metadata("contains_pii") and ctx.stage_manager is not None:
            ctx.stage_manager.add_stage(
                Stage("pii_classify", executor=lambda: order.append("pii_classify")),
                after="decide",
                before="deploy",
            )
            ctx.stage_manager.add_stage(
                Stage("security_review", executor=lambda: order.append("security_review")),
                after="pii_classify",
                before="deploy",
            )
            ctx.stage_manager.add_stage(
                Stage("dpo_signoff", executor=lambda: order.append("dpo_signoff")),
                after="security_review",
                before="deploy",
            )
        return "decided"

    workflow = [
        Stage("analyze", executor=lambda: order.append("analyze")),
        Stage("decide", executor=_decide, depends_on=["analyze"]),
        Stage("deploy", executor=lambda: order.append("deploy"), depends_on=["decide"]),
    ]
    res = await WorkflowEngine().execute_workflow(
        workflow, WorkflowContext(metadata={"contains_pii": True})
    )
    assert res.succeeded is True
    assert order == [
        "analyze",
        "decide",
        "pii_classify",
        "security_review",
        "dpo_signoff",
        "deploy",
    ]


async def test_dynamic_removal_of_two_stages_at_runtime() -> None:
    def _prune(ctx: WorkflowContext) -> str:
        assert ctx.stage_manager is not None
        ctx.stage_manager.remove_stage("optional_a", reason="feature_off")
        ctx.stage_manager.remove_stage("optional_b", reason="feature_off")
        return "pruned"

    workflow = [
        Stage("prune", executor=_prune),
        Stage("optional_a", executor=lambda: "a", depends_on=["prune"]),
        Stage("optional_b", executor=lambda: "b", depends_on=["optional_a"]),
        Stage("finish", executor=lambda: "ok", depends_on=["optional_b"]),
    ]
    res = await WorkflowEngine().execute_workflow(workflow, WorkflowContext())
    assert res.succeeded is True
    assert "optional_a" not in res.executed_stages
    assert "optional_b" not in res.executed_stages
    assert "finish" in res.executed_stages
    assert sum(1 for ev in res.audit_trail if ev.event_type == "stage_removed") == 2


async def test_cyclic_workflow_rejected_without_corrupting_context() -> None:
    ctx = WorkflowContext(metadata={"intact": True})
    cyclic = [Stage("a", depends_on=["b"]), Stage("b", depends_on=["a"])]
    with pytest.raises(WorkflowCycleError, match="cycle"):
        await WorkflowEngine().execute_workflow(cyclic, ctx)
    assert ctx.metadata == {"intact": True}
    assert ctx.stage_manager is None


async def test_retry_policy_recovers_from_transient_failure_e2e() -> None:
    attempts = 0

    async def _flaky() -> dict[str, str]:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise ConnectionError("transient reset")
        return {"status": "ok"}

    stage = Stage(
        name="flaky_api",
        executor=_flaky,
        retry_policy=RetryPolicy(
            max_attempts=4,
            backoff_strategy=BackoffStrategy.EXPONENTIAL,
            base_delay_seconds=0.001,
            jitter=False,
            retryable_exceptions=(ConnectionError,),
        ),
    )
    res = await WorkflowEngine().execute_workflow([stage])
    assert res.succeeded is True
    assert res.stages["flaky_api"].retry_count == 2


async def test_workflow_circuit_breaker_trips_after_five_consecutive_failures() -> None:
    called: list[str] = []
    stages: list[Stage] = []
    for i in range(6):
        deps = [f"f{i - 1}"] if i > 0 else []

        def _boom(idx: int = i) -> None:
            called.append(f"f{idx}")
            raise RuntimeError("downstream outage")

        stages.append(Stage(f"f{i}", executor=_boom, depends_on=deps))

    engine = WorkflowEngine(WorkflowEngineConfig(circuit_breaker_threshold=5))
    res = await engine.execute_workflow(stages)
    assert res.failed is True
    assert called == ["f0", "f1", "f2", "f3", "f4"]
    assert res.stages["f5"].exception_type == "CircuitBreakerOpenError"
    engine.reset_circuit_breaker()
    assert engine.circuit_breaker is not None and not engine.circuit_breaker.is_open()


async def test_skip_policies_all_three_categories_and_idempotent_rerun() -> None:
    workflow = [
        Stage("collect", executor=lambda: "data", skip_policy=already_completed("collect")),
        Stage(
            "analyze",
            executor=lambda: "stats",
            depends_on=["collect"],
            skip_policy=already_completed("analyze"),
        ),
        Stage(
            "extra_notes",
            executor=lambda: "notes",
            depends_on=["analyze"],
            skip_policy=low_priority_if(metadata_equals("time_limited", True)),
        ),
        Stage(
            "post_missing",
            executor=lambda: "post",
            depends_on=["extra_notes"],
            skip_policy=precondition_failed("extra_notes"),
        ),
        Stage("report", executor=lambda: "pdf", depends_on=["analyze"]),
    ]
    engine = WorkflowEngine()
    r1 = await engine.execute_workflow(workflow, WorkflowContext(metadata={"priority": "high"}))
    assert r1.stages_executed == 5
    assert r1.stages_skipped == 0

    persisted_only = {k: v for k, v in r1.stage_results.items() if k in {"collect", "analyze"}}
    ctx2 = WorkflowContext(
        stage_results=persisted_only,
        metadata={"priority": "low", "time_limited": True},
    )
    r2 = await engine.execute_workflow(workflow, ctx2)
    assert r2.stages_executed == 1  # report
    assert r2.stages_skipped == 4  # 80% reduction (>= 40%)
    assert (r2.stages_skipped / 5.0) >= 0.40


async def test_execute_templates_prototype_mvp_and_production() -> None:
    engine = WorkflowEngine()
    r_proto = await engine.execute_template("prototype")
    assert r_proto.succeeded is True
    assert "unit_tests" not in r_proto.executed_stages

    r_mvp = await engine.execute_template("mvp", skip_security_review=True)
    assert r_mvp.succeeded is True
    assert "security_review" not in r_mvp.executed_stages

    r_prod = await engine.execute_template("production")
    assert r_prod.succeeded is True
    assert {"unit_tests", "integration_tests", "security_review", "compliance_check"}.issubset(
        set(r_prod.executed_stages)
    )
    assert len(engine.get_execution_history()) == 3


async def test_from_config_safe_defaults_and_env_overrides() -> None:
    default_engine = WorkflowEngine.from_config("config/enhanced_workflow.yaml", env={})
    assert default_engine.config.enable_conditional_branching is True
    assert default_engine.config.enable_parallel_execution is False
    assert default_engine.config.enable_dynamic_stages is True

    overridden = WorkflowEngine.from_config(
        "config/enhanced_workflow.yaml",
        env={
            "WORKFLOW_ENABLE_BRANCHING": "false",
            "WORKFLOW_ENABLE_PARALLEL": "true",
            "WORKFLOW_ENABLE_DYNAMIC_STAGES": "0",
        },
    )
    assert overridden.config.enable_conditional_branching is False
    assert overridden.config.enable_parallel_execution is True
    assert overridden.config.enable_dynamic_stages is False

    # Branch skipped cleanly & stage_manager omitted when toggled off
    saw_manager: list[Any] = []
    res = await overridden.execute_workflow(
        [
            Stage("probe", executor=lambda ctx: saw_manager.append(ctx.stage_manager)),
            BranchStage("gated", then_stages=[Stage("inner", lambda: 1)]),
        ]
    )
    assert saw_manager == [None]
    assert "gated" in res.skipped_stages


async def test_skip_feature_flags_disable_idempotency_and_low_priority() -> None:
    ctx = WorkflowContext(metadata={"priority": "low"})
    ctx.record_result(WorkflowStageResult(stage_name="s1", succeeded=True))
    cfg = WorkflowEngineConfig(enable_idempotency=False, enable_low_priority_skip=False)
    res = await WorkflowEngine(cfg).execute_workflow(
        [
            Stage("s1", executor=lambda: "rerun", skip_policy=already_completed("s1")),
            Stage("s2", executor=lambda: "ran", skip_policy=low_priority_if(True)),
        ],
        ctx,
    )
    assert res.stages_executed == 2
    assert res.stages_skipped == 0


async def test_trajectory_recorder_captures_stages_and_branches() -> None:
    recorder = TrajectoryRecorder(enabled=True, storage_type="memory")
    engine = WorkflowEngine(trajectory_recorder=recorder)
    workflow = [
        Stage("start", executor=lambda: "ok"),
        ChoiceStage(
            name="route",
            choices=[(metadata_equals("tier", "pro"), [Stage("pro_flow", lambda: "done")])],
            default_stages=[Stage("free_flow", lambda: "done")],
        ),
    ]
    async with recorder.capture_trajectory("wf-trace", "workflow-engine"):
        res = await engine.execute_workflow(workflow, WorkflowContext(metadata={"tier": "pro"}))
    assert res.succeeded is True
    traj = recorder.last_trajectory
    assert traj is not None
    actions = [step.action for step in traj.steps]
    assert "workflow.stage.start" in actions
    assert "workflow.branch.route" in actions
    assert "workflow.stage.pro_flow" in actions


async def test_twelve_concurrent_workflow_executions_remain_isolated() -> None:
    engine = WorkflowEngine()

    async def _run_one(idx: int) -> tuple[int, Any]:
        ctx = WorkflowContext(workflow_id=f"wf-{idx}", metadata={"idx": idx})
        wf = [
            Stage("step1", executor=lambda c: c.get_metadata("idx") * 10),
            Stage(
                "step2", executor=lambda c: c.get_result("step1").output + 1, depends_on=["step1"]
            ),  # type: ignore[union-attr]
        ]
        res = await engine.execute_workflow(wf, ctx)
        return idx, res.stages["step2"].output

    pairs = await asyncio.gather(*(_run_one(i) for i in range(12)))
    assert all(out == idx * 10 + 1 for idx, out in pairs)


async def test_dot_graph_and_result_to_dict_exported() -> None:
    res = await WorkflowEngine().execute_workflow(
        [Stage("a", lambda: 1), Stage("b", lambda: 2, depends_on=["a"])],
        workflow_id="wf-dot",
    )
    assert res.dot_graph is not None
    assert '"a" -> "b";' in res.dot_graph
    payload = res.to_dict()
    assert payload["workflow_id"] == "wf-dot"
    assert payload["stages_executed"] == 2
    assert payload["failed"] is False


async def test_fail_fast_stops_subsequent_wave() -> None:
    ran: list[str] = []
    cfg = WorkflowEngineConfig(parallel_config=ParallelExecutionConfig(fail_fast=True))
    res = await WorkflowEngine(cfg).execute_workflow(
        [
            Stage("first", executor=lambda: (_ for _ in ()).throw(RuntimeError("halt"))),
            Stage("second", executor=lambda: ran.append("second"), depends_on=["first"]),
        ]
    )
    assert res.failed is True
    assert ran == []


async def test_default_retry_policy_applied_without_mutating_stage() -> None:
    calls = 0

    def _once() -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ConnectionError("retry")
        return "ok"

    stage = Stage("plain", executor=_once)
    cfg = WorkflowEngineConfig(
        default_retry_policy=RetryPolicy(max_attempts=2, base_delay_seconds=0.0)
    )
    res = await WorkflowEngine(cfg).execute_workflow([stage])
    assert res.succeeded is True
    assert stage.retry_policy is None


def test_workflow_yaml_fixtures_are_valid_and_zero_pii() -> None:
    expected = {
        "conditional_workflow_example.yaml",
        "parallel_workflow_example.yaml",
        "template_workflow_example.yaml",
    }
    found = {p.name for p in FIXTURES_DIR.glob("*.yaml")}
    assert found == expected
    for name in sorted(expected):
        raw = (FIXTURES_DIR / name).read_text(encoding="utf-8")
        assert "@" not in raw
        parsed = yaml.safe_load(raw)
        assert isinstance(parsed, dict)
        assert parsed["metadata"]["synthetic"] is True


def test_legacy_state_machine_stage_result_export_preserved() -> None:
    assert orchestrator.StageResult is LegacyStageResult
    assert orchestrator.WorkflowStageResult is WorkflowStageResult
