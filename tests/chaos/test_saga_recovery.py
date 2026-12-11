"""Chaos and simulated crash-recovery tests for Saga Pattern orchestration (W5-01).

Note: Process termination is simulated in-process via ``ProcessKilledError(BaseException)``
so persisted SQLite WAL state remains genuinely interrupted in ``RUNNING`` or
``COMPENSATING`` across connection close and reopen without OS-level ``SIGKILL``.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from product_value_system.orchestrator import (
    RecoveryStrategy,
    SagaCompensationError,
    SagaCoordinator,
    SagaFailedError,
    SagaOptimisticLockError,
    SagaPersistence,
    SagaPersistenceError,
    SagaRecovery,
    SagaState,
    SagaStep,
    StepStatus,
)

pytestmark = pytest.mark.chaos


class ProcessKilledError(BaseException):
    """Sentinel bypassing ``except Exception`` to simulate abrupt worker termination."""


async def test_crash_mid_forward_resumes_exactly_once(tmp_path: Path) -> None:
    db_file = tmp_path / "crash_fwd.db"
    counts = {"s1": 0, "s2": 0, "s3": 0, "s4": 0}
    crashed = False

    def _steps() -> list[SagaStep]:
        def _make(sid: str, kill: bool = False) -> Any:
            def _fn() -> str:
                nonlocal crashed
                if kill and not crashed:
                    crashed = True
                    raise ProcessKilledError("simulated power loss")
                counts[sid] += 1
                return f"out-{sid}"

            return _fn

        return [
            SagaStep("s1", _make("s1")),
            SagaStep("s2", _make("s2")),
            SagaStep("s3", _make("s3", kill=True)),
            SagaStep("s4", _make("s4")),
        ]

    p1 = SagaPersistence(f"sqlite:///{db_file}")
    await p1.initialize()
    c1 = SagaCoordinator(persistence=p1, trace_integration=False)
    with pytest.raises(ProcessKilledError):
        await c1.execute_saga("kill-fwd", _steps())
    await p1.close()
    assert counts == {"s1": 1, "s2": 1, "s3": 0, "s4": 0}

    p2 = SagaPersistence(f"sqlite:///{db_file}")
    await p2.initialize()
    c2 = SagaCoordinator(persistence=p2, trace_integration=False)
    rec = SagaRecovery(c2)
    outcome = await rec.recover_saga("kill-fwd", steps=_steps())
    assert outcome.recovered is True
    assert outcome.status == SagaState.COMPLETED
    assert counts == {"s1": 1, "s2": 1, "s3": 1, "s4": 1}
    await p2.close()


async def test_crash_mid_compensation_resumes_without_double_undo(tmp_path: Path) -> None:
    db_file = tmp_path / "crash_comp.db"
    undo_counts = {"s1": 0, "s2": 0, "s3": 0}
    crashed = False

    def _steps() -> list[SagaStep]:
        def _undo(sid: str, kill: bool = False) -> Any:
            def _fn() -> None:
                nonlocal crashed
                if kill and not crashed:
                    crashed = True
                    raise ProcessKilledError("worker terminated mid-rollback")
                undo_counts[sid] += 1

            return _fn

        return [
            SagaStep("s1", lambda: 1, _undo("s1")),
            SagaStep("s2", lambda: 2, _undo("s2", kill=True)),
            SagaStep("s3", lambda: 3, _undo("s3")),
            SagaStep("s4", lambda: (_ for _ in ()).throw(ValueError("trigger rollback"))),
        ]

    p1 = SagaPersistence(f"sqlite:///{db_file}")
    await p1.initialize()
    c1 = SagaCoordinator(persistence=p1, trace_integration=False)
    with pytest.raises(ProcessKilledError):
        await c1.execute_saga("kill-comp", _steps())
    assert (await p1.get_saga("kill-comp")).status == SagaState.COMPENSATING
    assert undo_counts == {"s1": 0, "s2": 0, "s3": 1}
    await p1.close()

    p2 = SagaPersistence(f"sqlite:///{db_file}")
    await p2.initialize()
    rec = SagaRecovery(SagaCoordinator(persistence=p2, trace_integration=False))
    outcome = await rec.recover_saga("kill-comp", steps=_steps())
    assert outcome.recovered is True
    assert outcome.status == SagaState.COMPENSATED
    assert undo_counts == {"s1": 1, "s2": 1, "s3": 1}
    await p2.close()


async def test_double_compensation_invocation_is_idempotent(tmp_path: Path) -> None:
    store = SagaPersistence(f"sqlite:///{tmp_path / 'dbl_comp.db'}")
    await store.initialize()
    coord = SagaCoordinator(persistence=store, trace_integration=False)
    undone = 0

    def _undo() -> None:
        nonlocal undone
        undone += 1

    steps = [SagaStep("s1", lambda: 1, _undo)]
    await store.create_saga("dbl-1")
    await store.update_saga_status("dbl-1", SagaState.RUNNING)
    await store.checkpoint_step("dbl-1", 1, {"step_id": "s1"}, 1, status=StepStatus.COMPLETED)

    assert await coord.compensate_saga("dbl-1", steps=steps) == ["s1"]
    assert await coord.compensate_saga("dbl-1", steps=steps) == []
    assert undone == 1
    await store.close()


async def test_flaky_compensation_recovers_on_third_retry(tmp_path: Path) -> None:
    store = SagaPersistence(f"sqlite:///{tmp_path / 'flaky_comp.db'}")
    await store.initialize()
    coord = SagaCoordinator(
        persistence=store,
        compensation_retry_attempts=3,
        compensation_initial_delay_ms=1.0,
        trace_integration=False,
    )
    attempts = 0

    def _flaky_undo() -> None:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise ConnectionError("network partition")

    with pytest.raises(SagaFailedError) as exc_info:
        await coord.execute_saga(
            "flaky-c",
            [
                SagaStep("s1", lambda: 1, _flaky_undo),
                SagaStep("s2", lambda: (_ for _ in ()).throw(RuntimeError("x"))),
            ],
        )
    assert attempts == 3
    assert exc_info.value.compensated_steps == ["s1"]
    assert (await store.get_saga("flaky-c")).status == SagaState.COMPENSATED
    await store.close()


async def test_permanent_compensation_failure_then_manual_force_compensate(tmp_path: Path) -> None:
    store = SagaPersistence(f"sqlite:///{tmp_path / 'abandon.db'}")
    await store.initialize()
    coord = SagaCoordinator(
        persistence=store,
        compensation_retry_attempts=2,
        compensation_initial_delay_ms=0.0,
        trace_integration=False,
    )
    outage = True
    log: list[str] = []

    def _undo_s2() -> None:
        if outage:
            raise OSError("downstream unreachable")
        log.append("s2")

    steps = [
        SagaStep("s1", lambda: 1, lambda: log.append("s1")),
        SagaStep("s2", lambda: 2, _undo_s2),
        SagaStep("s3", lambda: (_ for _ in ()).throw(RuntimeError("boom"))),
    ]
    with pytest.raises(SagaCompensationError):
        await coord.execute_saga("perm-abandon", steps)
    assert (await store.get_saga("perm-abandon")).status == SagaState.ABANDONED
    assert log == ["s1"]

    outage = False
    recovery = SagaRecovery(coord)
    res = await recovery.force_compensate("perm-abandon", steps=steps, reason="outage-resolved")
    assert res.recovered is True
    assert res.status == SagaState.COMPENSATED
    assert log == ["s1", "s2"]  # s1 was NOT double-compensated
    await store.close()


async def test_zombie_saga_forced_backward_during_recover_all(tmp_path: Path) -> None:
    store = SagaPersistence(f"sqlite:///{tmp_path / 'zombie.db'}")
    await store.initialize()
    old_start = datetime.now(UTC) - timedelta(hours=36)
    await store.create_saga("zombie-99", started_at=old_start)
    await store.update_saga_status("zombie-99", SagaState.RUNNING)
    await store.checkpoint_step(
        "zombie-99", 1, {"step_id": "lock"}, "held", status=StepStatus.COMPLETED
    )
    released: list[str] = []
    steps = [
        SagaStep("lock", lambda: "held", lambda: released.append("lock")),
        SagaStep("work", lambda: "should-not-run"),
    ]
    recovery = SagaRecovery(SagaCoordinator(persistence=store, trace_integration=False))
    results = await recovery.recover_all(steps_by_saga={"zombie-99": steps})
    assert results["zombie-99"].status == SagaState.COMPENSATED
    assert results["zombie-99"].action_taken == "zombie_compensated"
    assert released == ["lock"]
    await store.close()


async def test_optimistic_locking_rejects_concurrent_stale_writers(tmp_path: Path) -> None:
    store = SagaPersistence(f"sqlite:///{tmp_path / 'optlock.db'}")
    await store.initialize()
    rec = await store.create_saga("race-1")
    v = rec.version

    async def _claim(target: SagaState) -> str:
        try:
            await store.update_saga_status("race-1", target, expected_version=v)
            return "won"
        except SagaOptimisticLockError:
            return "conflict"

    results = await asyncio.gather(*(_claim(SagaState.RUNNING) for _ in range(6)))
    assert results.count("won") == 1
    assert results.count("conflict") == 5
    await store.close()


async def test_checkpoint_fault_mid_saga_rolls_back_all_side_effects(tmp_path: Path) -> None:
    store = SagaPersistence(f"sqlite:///{tmp_path / 'cp_fault.db'}")
    await store.initialize()
    real_cp = store.checkpoint_step
    side_effects: set[str] = set()

    async def _faulty_cp(saga_id: str, step_number: int, *args: Any, **kwargs: Any) -> None:
        if step_number == 3:
            raise SagaPersistenceError("simulated write stall")
        await real_cp(saga_id, step_number, *args, **kwargs)

    store.checkpoint_step = _faulty_cp  # type: ignore[method-assign]
    coord = SagaCoordinator(persistence=store, trace_integration=False)
    steps = [
        SagaStep(
            f"s{i}",
            lambda i=i: side_effects.add(f"s{i}"),  # type: ignore[misc]
            lambda i=i: side_effects.discard(f"s{i}"),  # type: ignore[misc]
        )
        for i in range(1, 5)
    ]
    with pytest.raises(SagaFailedError, match="Checkpoint failed"):
        await coord.execute_saga("cp-chaos", steps)
    assert side_effects == set()
    await store.close()


async def test_forward_resume_fails_on_step_4_and_compensates_pre_and_post_crash_steps(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "fwd_then_bwd.db"
    undone: list[str] = []
    crashed = False

    def _s3() -> str:
        nonlocal crashed
        if not crashed:
            crashed = True
            raise ProcessKilledError("crash at s3")
        return "v3"

    def _steps() -> list[SagaStep]:
        return [
            SagaStep("s1", lambda: "v1", lambda: undone.append("s1")),
            SagaStep("s2", lambda: "v2", lambda: undone.append("s2")),
            SagaStep("s3", _s3, lambda: undone.append("s3")),
            SagaStep("s4", lambda: (_ for _ in ()).throw(ValueError("permanent post-crash fail"))),
        ]

    p1 = SagaPersistence(f"sqlite:///{db_file}")
    await p1.initialize()
    with pytest.raises(ProcessKilledError):
        await SagaCoordinator(persistence=p1, trace_integration=False).execute_saga(
            "mix-kill", _steps()
        )
    await p1.close()

    p2 = SagaPersistence(f"sqlite:///{db_file}")
    await p2.initialize()
    rec = SagaRecovery(SagaCoordinator(persistence=p2, trace_integration=False))
    outcome = await rec.recover_saga("mix-kill", strategy=RecoveryStrategy.FORWARD, steps=_steps())
    assert outcome.status == SagaState.COMPENSATED
    assert undone == ["s3", "s2", "s1"]
    await p2.close()


async def test_transient_outage_degraded_mode_recovers_on_sync(tmp_path: Path) -> None:
    store = SagaPersistence(f"sqlite:///{tmp_path / 'outage.db'}")
    await store.initialize()
    online = False
    real_health = store.health_check

    async def _health() -> bool:
        return (await real_health()) if online else False

    store.health_check = _health  # type: ignore[method-assign]
    coord = SagaCoordinator(persistence=store, degraded_mode=True, trace_integration=False)
    for i in range(5):
        res = await coord.execute_saga(f"deg-{i}", [SagaStep("op", lambda i=i: i)])  # type: ignore[misc]
        assert res.degraded_mode is True

    online = True
    assert await coord.sync_degraded_sagas() == 5
    for i in range(5):
        assert (await store.get_saga(f"deg-{i}")).status == SagaState.COMPLETED
    await store.close()
