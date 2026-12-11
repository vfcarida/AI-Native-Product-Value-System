"""Performance benchmarks validating W5-02 speedup, branching, DAG, and skip targets."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from product_value_system.orchestrator import (
    BranchStage,
    DynamicStageManager,
    ParallelExecutionConfig,
    ParallelExecutor,
    Stage,
    WorkflowContext,
    WorkflowEngine,
    WorkflowStageResult,
    already_completed,
    metadata_equals,
)

pytestmark = pytest.mark.benchmark


def test_parallel_execution_speedup_benchmark(benchmark: Any) -> None:
    per_stage_delay = 0.08
    stage_count = 10

    async def _run_parallel() -> float:
        def _make(i: int) -> Stage:
            async def _work() -> int:
                await asyncio.sleep(per_stage_delay)
                return i

            return Stage(f"s{i}", executor=_work)

        executor = ParallelExecutor(ParallelExecutionConfig(max_concurrency=stage_count))
        t0 = time.perf_counter()
        results = await executor.execute_parallel(
            [_make(i) for i in range(stage_count)],
            WorkflowContext(),
        )
        elapsed = time.perf_counter() - t0
        assert len(results) == stage_count and all(r.succeeded for r in results)
        return elapsed

    elapsed_s = benchmark.pedantic(lambda: asyncio.run(_run_parallel()), rounds=5, iterations=1)
    sequential_s = per_stage_delay * stage_count
    assert (sequential_s / elapsed_s) >= 3.0
    if benchmark.stats is not None:
        assert (sequential_s / benchmark.stats["mean"]) >= 3.0


def test_conditional_branching_overhead_under_10ms(benchmark: Any) -> None:
    engine = WorkflowEngine()
    workflow = [
        BranchStage(
            name="branch",
            condition=metadata_equals("env", "prod"),
            then_stages=[Stage("then", executor=lambda: "ok")],
            else_stages=[Stage("else", executor=lambda: "no")],
        )
    ]

    async def _run() -> float:
        t0 = time.perf_counter()
        res = await engine.execute_workflow(workflow, WorkflowContext(metadata={"env": "prod"}))
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert res.branches_taken["branch"] == "then"
        return elapsed_ms

    elapsed_ms = benchmark(lambda: asyncio.run(_run()))
    assert elapsed_ms < 10.0
    if benchmark.stats is not None:
        assert (benchmark.stats["mean"] * 1000.0) < 10.0


def test_dynamic_stage_manager_20_stages_under_20ms(benchmark: Any) -> None:
    def _build_and_resolve() -> float:
        t0 = time.perf_counter()
        mgr = DynamicStageManager([Stage("s0")])
        for i in range(1, 20):
            mgr.add_stage(Stage(f"s{i}"), after=f"s{i - 1}" if i % 3 == 0 else "s0")
        assert len(mgr.resolve_dependencies()) == 20
        return (time.perf_counter() - t0) * 1000.0

    elapsed_ms = benchmark(_build_and_resolve)
    assert elapsed_ms < 20.0
    if benchmark.stats is not None:
        assert (benchmark.stats["mean"] * 1000.0) < 20.0


def test_skip_policy_reduces_executions_by_40_percent(benchmark: Any) -> None:
    engine = WorkflowEngine()
    workflow = [
        Stage(
            name=f"s{i}",
            executor=lambda i=i: i,  # type: ignore[misc]
            skip_policy=already_completed(f"s{i}") if i < 4 else None,
        )
        for i in range(10)
    ]
    preloaded = {f"s{i}": WorkflowStageResult(stage_name=f"s{i}", succeeded=True) for i in range(4)}

    async def _run() -> float:
        res = await engine.execute_workflow(
            workflow, WorkflowContext(stage_results=dict(preloaded))
        )
        return 1.0 - (res.stages_executed / 10.0)

    reduction = benchmark(lambda: asyncio.run(_run()))
    assert reduction >= 0.40
