"""Unit tests for SagaCoordinator, degraded mode, tracing, metrics, and config (W5-01)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from product_value_system.orchestrator import (
    CompensationRegistry,
    InMemorySagaPersistence,
    RecoveryStrategy,
    SagaCompensationError,
    SagaCoordinator,
    SagaFailedError,
    SagaPersistence,
    SagaPersistenceError,
    SagaRecoveryError,
    SagaState,
    SagaStateTransitionError,
    SagaStep,
    SagaStepTimeoutError,
    StepStatus,
    TransientSagaError,
    execute_workflow_with_saga,
    is_saga_enabled,
    is_transient_error,
)

pytestmark = pytest.mark.unit


def _make_coordinator(**kwargs: Any) -> SagaCoordinator:
    kwargs.setdefault("compensation_initial_delay_ms", 0.0)
    kwargs.setdefault("forward_retry_delay_ms", 0.0)
    kwargs.setdefault("trace_integration", False)
    return SagaCoordinator(**kwargs)


def test_is_saga_enabled_defaults_false() -> None:
    assert is_saga_enabled(env={}) is False
    assert is_saga_enabled(env={"SAGA_ENABLED": "false"}) is False
    assert is_saga_enabled(env={"SAGA_ENABLED": "true"}) is True
    assert is_saga_enabled(env={"SAGA_ENABLED": "1"}) is True
    assert is_saga_enabled(True, env={}) is True
    assert is_saga_enabled(False, env={"SAGA_ENABLED": "true"}) is False


def test_is_transient_error_classification() -> None:
    assert is_transient_error(TransientSagaError("retry")) is True
    assert is_transient_error(SagaStepTimeoutError("slow")) is True
    assert is_transient_error(TimeoutError()) is True
    assert is_transient_error(ConnectionError()) is True
    assert is_transient_error(ValueError("bad")) is False


def test_coordinator_invalid_constructor_args() -> None:
    with pytest.raises(ValueError, match="compensation_retry_attempts"):
        SagaCoordinator(compensation_retry_attempts=0)
    with pytest.raises(ValueError, match="default_retry_attempts"):
        SagaCoordinator(default_retry_attempts=0)
    with pytest.raises(ValueError, match="compensation_backoff_multiplier"):
        SagaCoordinator(compensation_backoff_multiplier=0.5)
    with pytest.raises(ValueError, match="initial delays"):
        SagaCoordinator(compensation_initial_delay_ms=-1.0)
    with pytest.raises(ValueError, match="initial delays"):
        SagaCoordinator(forward_retry_delay_ms=-1.0)


async def test_execute_saga_validation_errors() -> None:
    coord = _make_coordinator()
    with pytest.raises(ValueError, match="saga_id"):
        await coord.execute_saga("  ", [])
    with pytest.raises(ValueError, match="retry_attempts"):
        await coord.execute_saga("s1", [], retry_attempts=0)
    with pytest.raises(ValueError, match="saga_id"):
        coord.register_saga_definition("", [])


async def test_execute_empty_saga_completes() -> None:
    coord = _make_coordinator()
    res = await coord.execute_saga("empty-1", [])
    assert res.status == SagaState.COMPLETED
    assert res.outputs == {}
    assert res.step_results == []
    assert res.to_dict()["status"] == "COMPLETED"


async def test_execute_happy_path_sync_async_and_output_chaining() -> None:
    coord = _make_coordinator()

    def _s1() -> int:
        return 10

    async def _s2(prev: dict[str, Any]) -> int:
        return int(prev["s1"]) * 2

    res = await coord.start_saga("chain-1", [SagaStep("s1", _s1), SagaStep("s2", _s2)])
    assert res.status == SagaState.COMPLETED
    assert res.outputs == {"s1": 10, "s2": 20}
    assert res.step_results == [10, 20]
    status = await coord.get_saga_status("chain-1")
    assert status.status == SagaState.COMPLETED
    assert status.completed_steps == ["s1", "s2"]
    assert status.failed_step is None


async def test_failure_at_step_3_of_5_compensates_lifo_and_skips_tail() -> None:
    coord = _make_coordinator()
    executed: list[str] = []
    compensated: list[str] = []

    def _boom() -> None:
        executed.append("s3")
        raise ValueError("payment declined")

    steps = [
        SagaStep("s1", lambda: executed.append("s1"), lambda: compensated.append("s1")),
        SagaStep("s2", lambda: executed.append("s2"), lambda: compensated.append("s2")),
        SagaStep("s3", _boom, lambda: compensated.append("s3")),
        SagaStep("s4", lambda: executed.append("s4"), lambda: compensated.append("s4")),
        SagaStep("s5", lambda: executed.append("s5"), lambda: compensated.append("s5")),
    ]
    with pytest.raises(SagaFailedError) as exc_info:
        await coord.execute_saga("fail-3", steps)

    assert exc_info.value.saga_id == "fail-3"
    assert exc_info.value.failed_step_id == "s3"
    assert isinstance(exc_info.value.original_error, ValueError)
    assert exc_info.value.compensated_steps == ["s2", "s1"]
    assert executed == ["s1", "s2", "s3"]
    assert compensated == ["s2", "s1"]
    assert steps[2].status == StepStatus.FAILED
    assert steps[3].status == StepStatus.SKIPPED
    assert steps[4].status == StepStatus.SKIPPED
    assert (await coord.get_status("fail-3")).status == SagaState.COMPENSATED
    assert (await coord.get_status("fail-3")).failed_step == "s3"


async def test_loop_captured_default_lambdas_not_clobbered_by_result_payload() -> None:
    coord = _make_coordinator()
    compensated: list[int] = []
    steps = [
        SagaStep(
            f"s{i}",
            lambda i=i: f"res-{i}",  # type: ignore[misc]
            lambda i=i: compensated.append(i),  # type: ignore[misc]
        )
        for i in range(4)
    ]
    steps.append(SagaStep("boom", lambda: (_ for _ in ()).throw(RuntimeError("x"))))
    with pytest.raises(SagaFailedError):
        await coord.execute_saga("loop-cap", steps)
    assert compensated == [3, 2, 1, 0]


async def test_inline_compensation_receives_result_or_compensation_context() -> None:
    coord = _make_coordinator()
    received: list[Any] = []
    steps = [
        SagaStep("s1", lambda: {"id": "from-result"}, lambda ctx: received.append(ctx)),
        SagaStep(
            "s2",
            lambda: "ignored",
            lambda ctx=None: received.append(ctx),
            metadata={"compensation_context": {"id": "from-meta"}},
        ),
        SagaStep("s3", lambda: (_ for _ in ()).throw(RuntimeError("stop"))),
    ]
    with pytest.raises(SagaFailedError):
        await coord.execute_saga("ctx-pass", steps)
    assert received == [{"id": "from-meta"}, {"id": "from-result"}]


async def test_forward_recovery_retries_and_succeeds() -> None:
    coord = _make_coordinator(recovery_strategy=RecoveryStrategy.FORWARD, default_retry_attempts=3)
    calls = 0

    async def _flaky() -> str:
        nonlocal calls
        calls += 1
        if calls < 3:
            raise RuntimeError("temporary glitch")
        return "recovered"

    step = SagaStep("flaky", _flaky)
    res = await coord.execute_saga("fwd-ok", [step])
    assert res.outputs == {"flaky": "recovered"}
    assert calls == 3
    assert step.retries == 2


async def test_forward_recovery_compensates_after_exhaustion() -> None:
    coord = _make_coordinator(recovery_strategy=RecoveryStrategy.FORWARD, default_retry_attempts=2)
    calls = 0
    rolled_back = False

    def _always_fail() -> None:
        nonlocal calls
        calls += 1
        raise RuntimeError("still broken")

    def _undo() -> None:
        nonlocal rolled_back
        rolled_back = True

    with pytest.raises(SagaFailedError):
        await coord.execute_saga(
            "fwd-fail", [SagaStep("ok", lambda: 1, _undo), SagaStep("bad", _always_fail)]
        )
    assert calls == 2
    assert rolled_back is True


async def test_mixed_recovery_retries_transient_but_aborts_permanent() -> None:
    coord = _make_coordinator(recovery_strategy=RecoveryStrategy.MIXED, default_retry_attempts=3)
    t_calls = 0

    def _transient() -> str:
        nonlocal t_calls
        t_calls += 1
        if t_calls == 1:
            raise TransientSagaError("busy")
        return "ok"

    res = await coord.execute_saga("mix-transient", [SagaStep("t", _transient)])
    assert res.outputs == {"t": "ok"}
    assert t_calls == 2

    p_calls = 0

    def _permanent() -> None:
        nonlocal p_calls
        p_calls += 1
        raise ValueError("schema mismatch")

    with pytest.raises(SagaFailedError):
        await coord.execute_saga("mix-perm", [SagaStep("p", _permanent)])
    assert p_calls == 1


async def test_step_timeout_triggers_compensation() -> None:
    coord = _make_coordinator(recovery_strategy=RecoveryStrategy.BACKWARD)
    undone: list[str] = []

    async def _hang() -> None:
        await asyncio.sleep(1.0)

    steps = [
        SagaStep("fast", lambda: "ok", lambda: undone.append("fast")),
        SagaStep("slow", _hang),
    ]
    with pytest.raises(SagaFailedError) as exc_info:
        await coord.execute_saga("timeout-1", steps, timeout_per_step=0.02)
    assert isinstance(exc_info.value.original_error, SagaStepTimeoutError)
    assert undone == ["fast"]


async def test_compensation_retries_succeed_on_third_attempt() -> None:
    coord = _make_coordinator(
        compensation_retry_attempts=3,
        compensation_initial_delay_ms=1.0,
        compensation_backoff_multiplier=2.0,
    )
    comp_calls = 0

    async def _flaky_undo() -> None:
        nonlocal comp_calls
        comp_calls += 1
        if comp_calls < 3:
            raise ConnectionError("retry me")

    steps = [
        SagaStep("s1", lambda: "ok", _flaky_undo),
        SagaStep("s2", lambda: (_ for _ in ()).throw(RuntimeError("fail"))),
    ]
    with pytest.raises(SagaFailedError) as exc_info:
        await coord.execute_saga("comp-retry-ok", steps)
    assert comp_calls == 3
    assert exc_info.value.compensated_steps == ["s1"]


async def test_compensation_exhaustion_continues_remaining_and_marks_abandoned() -> None:
    coord = _make_coordinator(compensation_retry_attempts=2)
    undone: list[str] = []

    def _broken_undo() -> None:
        raise RuntimeError("hard rollback failure")

    steps = [
        SagaStep("s1", lambda: 1, lambda: undone.append("s1")),
        SagaStep("s2", lambda: 2, _broken_undo),
        SagaStep("s3", lambda: (_ for _ in ()).throw(RuntimeError("trigger"))),
    ]
    with pytest.raises(SagaCompensationError) as exc_info:
        await coord.execute_saga("comp-abandon", steps)
    assert "s2" in exc_info.value.failed_compensations
    assert exc_info.value.compensated_steps == ["s1"]
    assert undone == ["s1"]
    assert (await coord.get_status("comp-abandon")).status == SagaState.ABANDONED


async def test_checkpoint_failure_compensates_completed_step() -> None:
    persistence = InMemorySagaPersistence()
    orig_cp = persistence.checkpoint_step
    undone: list[str] = []

    async def _fail_on_step_2(saga_id: str, step_number: int, *args: Any, **kwargs: Any) -> None:
        if step_number == 2:
            raise SagaPersistenceError("disk full")
        await orig_cp(saga_id, step_number, *args, **kwargs)

    persistence.checkpoint_step = _fail_on_step_2  # type: ignore[method-assign]
    coord = _make_coordinator(persistence=persistence)
    steps = [
        SagaStep("s1", lambda: 1, lambda: undone.append("s1")),
        SagaStep("s2", lambda: 2, lambda: undone.append("s2")),
        SagaStep("s3", lambda: 3),
    ]
    with pytest.raises(SagaFailedError, match="Checkpoint failed"):
        await coord.execute_saga("cp-fail", steps)
    assert undone == ["s2", "s1"]
    assert steps[2].status == StepStatus.SKIPPED


async def test_persistence_unavailable_fail_fast_vs_degraded_mode_and_sync() -> None:
    down = InMemorySagaPersistence()
    is_healthy = False

    async def _health() -> bool:
        return is_healthy

    down.health_check = _health  # type: ignore[method-assign]
    strict_coord = _make_coordinator(persistence=down, degraded_mode=False)
    with pytest.raises(SagaPersistenceError, match="health check"):
        await strict_coord.execute_saga("s-strict", [SagaStep("a", lambda: 1)])

    degraded_coord = _make_coordinator(persistence=down, degraded_mode=True)
    res = await degraded_coord.execute_saga("s-deg", [SagaStep("a", lambda: 42)])
    assert res.degraded_mode is True
    assert res.outputs == {"a": 42}
    assert await degraded_coord.sync_degraded_sagas() == 0

    is_healthy = True
    assert await degraded_coord.sync_degraded_sagas() == 1
    synced = await down.get_saga_history("s-deg")
    assert synced.saga.status == SagaState.COMPLETED
    assert synced.steps[0].result == 42


async def test_degraded_mode_fallback_when_create_saga_raises() -> None:
    store = InMemorySagaPersistence()

    async def _fail_create(*_a: Any, **_k: Any) -> Any:
        raise SagaPersistenceError("write rejected")

    store.create_saga = _fail_create  # type: ignore[method-assign]
    coord = _make_coordinator(persistence=store, degraded_mode=True)
    res = await coord.execute_saga("deg-create", [SagaStep("s1", lambda: "ok")])
    assert res.degraded_mode is True


async def test_idempotent_duplicate_saga_returns_cached() -> None:
    coord = _make_coordinator()
    calls = 0

    def _run() -> str:
        nonlocal calls
        calls += 1
        return "value"

    r1 = await coord.execute_saga("idem-saga", [SagaStep("s1", _run)])
    r2 = await coord.execute_saga("idem-saga", [SagaStep("s1", _run)])
    assert r1.from_cache is False
    assert r2.from_cache is True
    assert r2.outputs == {"s1": "value"}
    assert calls == 1


async def test_registry_backed_compensation_and_non_reversible_llm() -> None:
    db: dict[str, str] = {}
    coord = _make_coordinator()

    def _insert() -> dict[str, Any]:
        db["k1"] = "v1"
        return {"record_id": "k1"}

    steps = [
        SagaStep(
            "insert",
            _insert,
            action_type="db.insert",
            metadata={"compensation_context": {"record_id": "k1", "store": db}},
        ),
        SagaStep("summarize", lambda: "text", action_type="llm.call"),
        SagaStep("explode", lambda: (_ for _ in ()).throw(RuntimeError("boom"))),
    ]
    with pytest.raises(SagaFailedError) as exc_info:
        await coord.execute_saga("reg-1", steps)
    assert exc_info.value.compensated_steps == ["insert"]
    assert db == {}


async def test_manual_compensate_saga_and_completed_guard() -> None:
    store = InMemorySagaPersistence()
    coord = _make_coordinator(persistence=store)
    undone: list[str] = []
    steps = [
        SagaStep("s1", lambda: 1, lambda: undone.append("s1")),
        SagaStep("s2", lambda: 2, lambda: undone.append("s2")),
    ]
    await store.create_saga("man-1")
    await store.update_saga_status("man-1", SagaState.RUNNING)
    await store.checkpoint_step("man-1", 1, {"step_id": "s1"}, 1, status=StepStatus.COMPLETED)
    await store.checkpoint_step("man-1", 2, {"step_id": "s2"}, 2, status=StepStatus.COMPLETED)

    res = await coord.compensate_saga("man-1", steps=steps)
    assert res == ["s2", "s1"]
    # Second call is idempotent no-op
    assert await coord.compensate_saga("man-1", steps=steps) == []

    await coord.execute_saga("done-1", [SagaStep("s1", lambda: 1)])
    with pytest.raises(SagaStateTransitionError):
        await coord.compensate_saga("done-1")


async def test_hydrate_missing_inline_callable_raises_recovery_error() -> None:
    store = InMemorySagaPersistence()
    await store.create_saga("hyd-1")
    await store.update_saga_status("hyd-1", SagaState.RUNNING)
    await store.checkpoint_step(
        "hyd-1",
        1,
        {"step_id": "s1", "action": "custom_fn", "compensation": "undo_custom"},
        {"id": 1},
        status=StepStatus.COMPLETED,
    )
    fresh = _make_coordinator(persistence=store)
    with pytest.raises(SagaRecoveryError, match="requires registered step callables"):
        await fresh.compensate_saga("hyd-1")


async def test_hydrate_registry_backed_file_compensation_without_callables(tmp_path: Path) -> None:
    target = tmp_path / "orphan.txt"
    target.write_text("data", encoding="utf-8")
    store = InMemorySagaPersistence()
    await store.create_saga("hyd-file")
    await store.update_saga_status("hyd-file", SagaState.RUNNING)
    await store.checkpoint_step(
        "hyd-file",
        1,
        {
            "step_id": "create_file",
            "action": "file.create",
            "compensation": "file.create",
            "metadata": {"action_type": "file.create"},
        },
        {"path": str(target)},
        status=StepStatus.COMPLETED,
    )
    fresh = _make_coordinator(persistence=store)
    assert await fresh.compensate_saga("hyd-file") == ["create_file"]
    assert target.exists() is False


async def test_resume_already_completed_and_already_compensated() -> None:
    store = InMemorySagaPersistence()
    coord = _make_coordinator(persistence=store)
    await coord.execute_saga("r-done", [SagaStep("s1", lambda: "v1")])
    res = await coord.execute_saga("r-done", [SagaStep("s1", lambda: "v2")], resume=True)
    assert res.from_cache is True
    assert res.outputs == {"s1": "v1"}

    with pytest.raises(SagaFailedError):
        await coord.execute_saga(
            "r-comp", [SagaStep("s1", lambda: (_ for _ in ()).throw(RuntimeError("x")))]
        )
    with pytest.raises(SagaFailedError, match="already been compensated"):
        await coord.execute_saga("r-comp", [SagaStep("s1", lambda: "v")], resume=True)


async def test_metrics_and_telemetry_client_emission() -> None:
    recorded: list[tuple[str, Any]] = []

    class _Telemetry:
        def record_metric(self, name: str, value: Any) -> None:
            recorded.append((name, value))

    coord = _make_coordinator(telemetry_client=_Telemetry())
    assert coord.get_metrics().success_rate == 1.0
    assert coord.get_metrics().compensation_rate == 0.0
    assert coord.get_metrics().compensation_failure_rate == 0.0

    await coord.execute_saga("m-ok", [SagaStep("s1", lambda: 1)])
    with pytest.raises(SagaFailedError):
        await coord.execute_saga(
            "m-fail",
            [
                SagaStep("s1", lambda: 1, lambda: None),
                SagaStep("s2", lambda: (_ for _ in ()).throw(RuntimeError("e"))),
            ],
        )
    snap = coord.get_metrics()
    assert snap.started == 2
    assert snap.completed == 1
    assert snap.failed == 1
    assert snap.compensated == 1
    assert snap.success_rate == pytest.approx(0.5)
    assert snap.compensation_rate == pytest.approx(0.5)
    assert snap.to_dict()["compensation_attempts"] == 1
    assert any(name == "saga.completed" for name, _ in recorded)
    assert any(name == "saga.duration_ms" for name, _ in recorded)


async def test_from_config_loads_repository_yaml(tmp_path: Path) -> None:
    override_store = SagaPersistence(f"sqlite:///{tmp_path / 'cfg.db'}")
    coord = SagaCoordinator.from_config(
        "config/saga_configuration.yaml",
        persistence=override_store,
        registry=CompensationRegistry(),
    )
    assert coord.recovery_strategy == RecoveryStrategy.BACKWARD
    assert coord.compensation_retry_attempts == 3
    assert coord.default_step_timeout_seconds == 30.0
    res = await coord.execute_saga("cfg-auto-init", [SagaStep("s1", lambda: "ok")])
    assert res.outputs == {"s1": "ok"}
    await override_store.close()


async def test_execute_workflow_with_saga_supports_step_dict_and_object() -> None:
    class _ObjStep:
        name = "obj-step"

        def execute(self) -> str:
            return "from-obj"

        def compensate(self) -> None:
            return None

    coord = _make_coordinator()
    res = await execute_workflow_with_saga(
        coord,
        "wf-mix",
        [
            SagaStep("step-inst", lambda: "a"),
            {"step_id": "dict-step", "action": lambda: "b", "action_type": "llm.call"},
            _ObjStep(),
        ],
    )
    assert res.outputs == {"step-inst": "a", "dict-step": "b", "obj-step": "from-obj"}

    with pytest.raises(TypeError, match="callable action"):
        await execute_workflow_with_saga(coord, "wf-bad1", [{"step_id": "bad"}])
    with pytest.raises(TypeError, match="callable execute"):
        await execute_workflow_with_saga(coord, "wf-bad2", [object()])


async def test_opentelemetry_tracing_enabled_runs_cleanly() -> None:
    coord = SagaCoordinator(trace_integration=True, compensation_initial_delay_ms=0.0)
    res = await coord.execute_saga("otel-ok", [SagaStep("s1", lambda: "traced")])
    assert res.status == SagaState.COMPLETED


async def test_auto_initialize_failure_raises_when_not_degraded(tmp_path: Path) -> None:
    bad_store = SagaPersistence(str(tmp_path), storage_type="sqlite")
    coord = _make_coordinator(persistence=bad_store, degraded_mode=False)
    with pytest.raises(SagaPersistenceError):
        await coord.execute_saga("init-bad", [SagaStep("s1", lambda: 1)])


async def test_compensation_skips_key_already_in_idempotency_store() -> None:
    coord = _make_coordinator()
    coord.idempotency_store.set("comp:dup-comp:1:s1", {"compensated": True})
    calls = 0

    def _undo() -> None:
        nonlocal calls
        calls += 1

    with pytest.raises(SagaFailedError) as exc_info:
        await coord.execute_saga(
            "dup-comp",
            [
                SagaStep("s1", lambda: 1, _undo),
                SagaStep("s2", lambda: (_ for _ in ()).throw(RuntimeError("e"))),
            ],
        )
    assert calls == 0
    assert exc_info.value.compensated_steps == []
    hist = await coord.get_history("dup-comp")
    assert hist.steps[0].status == StepStatus.COMPENSATED
