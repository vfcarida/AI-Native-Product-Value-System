"""Unit tests for SagaRecovery discovery, decision logic, and overrides (W5-01)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from product_value_system.orchestrator import (
    InMemorySagaPersistence,
    RecoveryStrategy,
    SagaCoordinator,
    SagaHistory,
    SagaRecord,
    SagaRecovery,
    SagaState,
    SagaStep,
    SagaStepRecord,
    StepStatus,
)

pytestmark = pytest.mark.unit


def _history(
    status: SagaState,
    *,
    error: str | None = None,
    step_error: str | None = None,
) -> SagaHistory:
    now = datetime.now(UTC)
    steps = (
        [
            SagaStepRecord(
                step_number=1,
                step_id="s1",
                action="op",
                compensation=None,
                status=StepStatus.FAILED,
                error=step_error,
            )
        ]
        if step_error is not None
        else []
    )
    return SagaHistory(
        saga=SagaRecord(
            saga_id="h-1",
            status=status,
            version=1,
            started_at=now,
            updated_at=now,
            error=error,
        ),
        steps=steps,
    )


def test_recovery_init_validation() -> None:
    coord = SagaCoordinator(trace_integration=False)
    with pytest.raises(ValueError, match="zombie_timeout_hours"):
        SagaRecovery(coord, zombie_timeout_hours=0)
    with pytest.raises(ValueError, match="concurrency"):
        SagaRecovery(coord, concurrency=0)


@pytest.mark.parametrize(
    ("hist", "expected"),
    [
        (_history(SagaState.RUNNING), RecoveryStrategy.FORWARD),
        (
            _history(SagaState.RUNNING, error="timeout contacting upstream"),
            RecoveryStrategy.FORWARD,
        ),
        (_history(SagaState.RUNNING, error="ValueError: invalid SKU"), RecoveryStrategy.BACKWARD),
        (
            _history(SagaState.RUNNING, step_error="PermissionError denied"),
            RecoveryStrategy.BACKWARD,
        ),
        (_history(SagaState.COMPENSATING), RecoveryStrategy.BACKWARD),
        (_history(SagaState.FAILED), RecoveryStrategy.BACKWARD),
        (_history(SagaState.ABANDONED), RecoveryStrategy.BACKWARD),
    ],
)
def test_decide_strategy(hist: SagaHistory, expected: RecoveryStrategy) -> None:
    recovery = SagaRecovery(SagaCoordinator(trace_integration=False))
    assert recovery.decide_strategy(hist) == expected


async def test_discover_incomplete_and_zombie_sagas() -> None:
    store = InMemorySagaPersistence()
    now = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    await store.create_saga("zombie-1", started_at=now - timedelta(hours=26))
    await store.update_saga_status("zombie-1", SagaState.RUNNING)
    await store.create_saga("fresh-1", started_at=now - timedelta(hours=2))
    await store.update_saga_status("fresh-1", SagaState.COMPENSATING)
    await store.create_saga("done-1", started_at=now - timedelta(hours=40))
    await store.update_saga_status("done-1", SagaState.COMPLETED)

    recovery = SagaRecovery(SagaCoordinator(persistence=store, trace_integration=False))
    assert set(await recovery.discover_incomplete_sagas()) == {"zombie-1", "fresh-1"}
    assert await recovery.discover_zombie_sagas(now=now) == ["zombie-1"]
    assert recovery.get_metrics().zombies_detected == 1
    # Naive datetime normalized safely
    assert await recovery.discover_zombie_sagas(now=datetime(2026, 12, 11, 12, 0)) == ["zombie-1"]


async def test_recover_saga_noops_for_terminal_states() -> None:
    store = InMemorySagaPersistence()
    await store.create_saga("done")
    await store.update_saga_status("done", SagaState.COMPLETED)
    await store.create_saga("comp")
    await store.update_saga_status("comp", SagaState.COMPENSATED)

    recovery = SagaRecovery(SagaCoordinator(persistence=store, trace_integration=False))
    r_done = await recovery.recover_saga("done")
    r_comp = await recovery.recover_saga("comp")
    assert r_done.recovered is True and r_done.action_taken == "noop_already_completed"
    assert r_comp.recovered is True and r_comp.action_taken == "noop_already_compensated"


async def test_recover_saga_forward_resumes_from_last_checkpoint() -> None:
    store = InMemorySagaPersistence()
    coord = SagaCoordinator(persistence=store, trace_integration=False)
    ran: list[str] = []
    steps = [
        SagaStep("s1", lambda: ran.append("s1") or "v1"),
        SagaStep("s2", lambda: ran.append("s2") or "v2"),
        SagaStep("s3", lambda: ran.append("s3") or "v3"),
    ]
    await store.create_saga("fwd-1")
    await store.update_saga_status("fwd-1", SagaState.RUNNING)
    await store.checkpoint_step("fwd-1", 1, {"step_id": "s1"}, "v1", status=StepStatus.COMPLETED)

    recovery = SagaRecovery(coord)
    res = await recovery.recover_saga("fwd-1", strategy=RecoveryStrategy.FORWARD, steps=steps)
    assert res.recovered is True
    assert res.status == SagaState.COMPLETED
    assert res.action_taken == "resumed_forward"
    assert ran == ["s2", "s3"]
    assert recovery.get_metrics().forward_recoveries == 1


async def test_recover_saga_backward_skips_already_compensated_steps() -> None:
    store = InMemorySagaPersistence()
    coord = SagaCoordinator(persistence=store, trace_integration=False)
    undone: list[str] = []
    steps = [
        SagaStep("s1", lambda: 1, lambda: undone.append("s1")),
        SagaStep("s2", lambda: 2, lambda: undone.append("s2")),
        SagaStep("s3", lambda: 3, lambda: undone.append("s3")),
    ]
    await store.create_saga("bwd-1")
    await store.update_saga_status("bwd-1", SagaState.COMPENSATING)
    await store.checkpoint_step("bwd-1", 1, {"step_id": "s1"}, 1, status=StepStatus.COMPLETED)
    await store.checkpoint_step("bwd-1", 2, {"step_id": "s2"}, 2, status=StepStatus.COMPENSATED)
    await store.checkpoint_step("bwd-1", 3, {"step_id": "s3"}, None, status=StepStatus.FAILED)

    recovery = SagaRecovery(coord)
    res = await recovery.recover_saga("bwd-1", steps=steps)
    assert res.recovered is True
    assert res.status == SagaState.COMPENSATED
    assert res.compensated_steps == ["s1"]
    assert undone == ["s1"]
    assert recovery.get_metrics().backward_recoveries == 1


async def test_recover_saga_without_registered_steps_marks_abandoned() -> None:
    store = InMemorySagaPersistence()
    coord = SagaCoordinator(persistence=store, trace_integration=False)
    await store.create_saga("no-steps")
    await store.update_saga_status("no-steps", SagaState.RUNNING)

    recovery = SagaRecovery(coord)
    res = await recovery.recover_saga("no-steps", strategy=RecoveryStrategy.FORWARD)
    assert res.recovered is False
    assert res.status == SagaState.ABANDONED
    assert res.error is not None
    assert (await store.get_saga("no-steps")).status == SagaState.ABANDONED
    assert recovery.get_metrics().failure_rate == pytest.approx(1.0)


async def test_recover_saga_forward_failure_that_compensates_preserves_compensated_status() -> None:
    store = InMemorySagaPersistence()
    coord = SagaCoordinator(
        persistence=store, trace_integration=False, compensation_initial_delay_ms=0.0
    )
    undone: list[str] = []
    steps = [
        SagaStep("s1", lambda: 1, lambda: undone.append("s1")),
        SagaStep("s2", lambda: (_ for _ in ()).throw(ValueError("bad input"))),
    ]
    await store.create_saga("fwd-to-comp")
    await store.update_saga_status("fwd-to-comp", SagaState.RUNNING)
    await store.checkpoint_step("fwd-to-comp", 1, {"step_id": "s1"}, 1, status=StepStatus.COMPLETED)

    recovery = SagaRecovery(coord)
    res = await recovery.recover_saga("fwd-to-comp", strategy=RecoveryStrategy.FORWARD, steps=steps)
    assert res.recovered is False
    assert res.status == SagaState.COMPENSATED
    assert undone == ["s1"]


async def test_recover_all_empty_and_mixed_with_zombie() -> None:
    store = InMemorySagaPersistence()
    coord = SagaCoordinator(persistence=store, trace_integration=False)
    recovery = SagaRecovery(coord, zombie_timeout_hours=12.0, concurrency=2)
    assert await recovery.recover_all() == {}

    now = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    await store.create_saga("z1", started_at=now - timedelta(hours=20))
    await store.update_saga_status("z1", SagaState.RUNNING)
    await store.checkpoint_step("z1", 1, {"step_id": "s1"}, 1, status=StepStatus.COMPLETED)

    await store.create_saga("f1", started_at=now - timedelta(hours=1))
    await store.update_saga_status("f1", SagaState.RUNNING)
    await store.checkpoint_step("f1", 1, {"step_id": "s1"}, 1, status=StepStatus.COMPLETED)

    z_undone: list[str] = []
    f_ran: list[str] = []
    results = await recovery.recover_all(
        steps_by_saga={
            "z1": [
                SagaStep("s1", lambda: 1, lambda: z_undone.append("s1")),
                SagaStep("s2", lambda: 2),
            ],
            "f1": [
                SagaStep("s1", lambda: f_ran.append("s1")),
                SagaStep("s2", lambda: f_ran.append("s2")),
            ],
        },
        now=now,
    )
    assert results["z1"].action_taken == "zombie_compensated"
    assert results["z1"].status == SagaState.COMPENSATED
    assert z_undone == ["s1"]
    assert results["f1"].action_taken == "resumed_forward"
    assert results["f1"].status == SagaState.COMPLETED
    assert f_ran == ["s2"]


async def test_force_compensate_success_and_failure() -> None:
    store = InMemorySagaPersistence()
    coord = SagaCoordinator(
        persistence=store, trace_integration=False, compensation_retry_attempts=1
    )
    recovery = SagaRecovery(coord)
    should_fail = True
    undone: list[str] = []

    def _undo() -> None:
        if should_fail:
            raise RuntimeError("still unavailable")
        undone.append("s1")

    steps = [SagaStep("s1", lambda: 1, _undo)]
    await store.create_saga("ab-1")
    await store.update_saga_status("ab-1", SagaState.ABANDONED)
    await store.checkpoint_step(
        "ab-1", 1, {"step_id": "s1"}, 1, status=StepStatus.COMPENSATION_FAILED
    )

    r_fail = await recovery.force_compensate("ab-1", steps=steps, reason="inc-1")
    assert r_fail.recovered is False
    assert r_fail.status == SagaState.ABANDONED

    should_fail = False
    r_ok = await recovery.force_compensate("ab-1", steps=steps, reason="inc-1-retry")
    assert r_ok.recovered is True
    assert r_ok.status == SagaState.COMPENSATED
    assert undone == ["s1"]
    assert recovery.get_metrics().manual_interventions == 2


async def test_force_complete_override() -> None:
    store = InMemorySagaPersistence()
    coord = SagaCoordinator(persistence=store, trace_integration=False)
    recovery = SagaRecovery(coord)
    assert recovery.get_metrics().failure_rate == 0.0

    await store.create_saga("stuck-1")
    await store.update_saga_status("stuck-1", SagaState.ABANDONED)
    res = await recovery.force_complete("stuck-1", reason="verified-externally")
    assert res.recovered is True
    assert res.status == SagaState.COMPLETED
    rec = await store.get_saga("stuck-1")
    assert rec.status == SagaState.COMPLETED
    assert rec.error == "verified-externally"
    assert recovery.get_metrics().manual_interventions == 1


async def test_recover_saga_uses_coordinator_registered_steps() -> None:
    store = InMemorySagaPersistence()
    coord = SagaCoordinator(persistence=store, trace_integration=False)
    coord.register_saga_definition("reg-rec", [SagaStep("s1", lambda: "done")])
    await store.create_saga("reg-rec")
    await store.update_saga_status("reg-rec", SagaState.RUNNING)

    recovery = SagaRecovery(coord)
    res = await recovery.recover_saga("reg-rec", strategy=RecoveryStrategy.FORWARD)
    assert res.recovered is True
    assert res.status == SagaState.COMPLETED
