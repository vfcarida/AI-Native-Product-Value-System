"""Performance benchmarks verifying W5-01 coordination, persistence, and recovery budgets.

Note: Local persistence measurements use WAL-mode SQLite and in-memory storage; live
PostgreSQL latencies must be re-validated in staging when ``SAGA_DATABASE_URL`` is provisioned.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

import pytest

from product_value_system.orchestrator import (
    InMemorySagaPersistence,
    SagaCoordinator,
    SagaPersistence,
    SagaRecovery,
    SagaState,
    SagaStep,
    StepStatus,
)

pytestmark = pytest.mark.benchmark


def test_100_step_saga_coordination_overhead_under_100ms_per_step(benchmark: Any) -> None:
    counter = 0

    async def _run_100() -> float:
        nonlocal counter
        counter += 1
        coord = SagaCoordinator(
            persistence=InMemorySagaPersistence(),
            trace_integration=False,
            idempotency_enabled=False,
        )
        steps = [SagaStep(f"s-{i}", lambda i=i: i) for i in range(100)]  # type: ignore[misc]
        t0 = time.perf_counter()
        res = await coord.execute_saga(f"bench-{counter}", steps)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert res.status == SagaState.COMPLETED
        return elapsed_ms / 100.0

    per_step_ms = benchmark(lambda: asyncio.run(_run_100()))
    assert per_step_ms < 100.0
    if benchmark.stats is not None:
        assert (benchmark.stats["mean"] * 1000.0) / 100.0 < 100.0


async def test_1000_step_sqlite_wal_checkpoint_and_history_latency(tmp_path: Path) -> None:
    store = SagaPersistence(f"sqlite:///{tmp_path / 'perf_1000.db'}")
    await store.initialize()
    await store.create_saga("big-1000")
    await store.update_saga_status("big-1000", SagaState.RUNNING)

    t0 = time.perf_counter()
    for idx in range(1, 1001):
        await store.checkpoint_step(
            "big-1000",
            idx,
            {"step_id": f"step-{idx}", "action": "noop"},
            {"idx": idx},
            status=StepStatus.COMPLETED,
        )
    avg_cp_ms = ((time.perf_counter() - t0) * 1000.0) / 1000.0

    q0 = time.perf_counter()
    history = await store.get_saga_history("big-1000")
    query_ms = (time.perf_counter() - q0) * 1000.0
    await store.close()

    assert len(history.steps) == 1000
    assert avg_cp_ms < 50.0
    assert query_ms < 100.0


async def test_100_concurrent_sagas_throughput(tmp_path: Path) -> None:
    store = SagaPersistence(f"sqlite:///{tmp_path / 'conc_100.db'}")
    await store.initialize()
    coord = SagaCoordinator(persistence=store, trace_integration=False)

    async def _one(i: int) -> SagaState:
        steps = [SagaStep(f"s{k}", lambda k=k: k) for k in range(5)]  # type: ignore[misc]
        res = await coord.execute_saga(f"c100-{i}", steps)
        return res.status

    t0 = time.perf_counter()
    states = await asyncio.gather(*(_one(i) for i in range(100)))
    elapsed_s = time.perf_counter() - t0
    await store.close()

    assert all(st == SagaState.COMPLETED for st in states)
    assert elapsed_s < 15.0


async def test_startup_recovery_of_100_incomplete_sagas_under_5s(tmp_path: Path) -> None:
    store = SagaPersistence(f"sqlite:///{tmp_path / 'rec_100.db'}")
    await store.initialize()
    steps_map: dict[str, list[SagaStep]] = {}
    for i in range(100):
        sid = f"inc-{i}"
        await store.create_saga(sid)
        await store.update_saga_status(sid, SagaState.RUNNING)
        await store.checkpoint_step(sid, 1, {"step_id": "s1"}, "ok", status=StepStatus.COMPLETED)
        steps_map[sid] = [SagaStep("s1", lambda: "ok"), SagaStep("s2", lambda: "resumed")]

    coord = SagaCoordinator(persistence=store, trace_integration=False)
    recovery = SagaRecovery(coord, concurrency=10)
    t0 = time.perf_counter()
    results = await recovery.recover_all(steps_by_saga=steps_map)
    elapsed_s = time.perf_counter() - t0
    await store.close()

    assert len(results) == 100
    assert all(r.recovered and r.status == SagaState.COMPLETED for r in results.values())
    assert elapsed_s < 5.0
