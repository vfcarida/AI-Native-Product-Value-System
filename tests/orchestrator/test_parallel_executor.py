"""Tests for W8-06 parallel execution API and ConditionalStateMachine parallelism."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from product_value_system.orchestrator.conditional_state_machine import (
    ConditionalStateMachine,
    StageConfig,
    WorkflowContext,
)
from product_value_system.orchestrator.parallel_executor import (
    ParallelExecutor,
    execute_stage_configs,
)
from product_value_system.orchestrator.retry_strategy import RetryConfig


@pytest.mark.asyncio
async def test_parallel_executor_class_method_runs_concurrently() -> None:
    """ParallelExecutor.execute_parallel executes StageConfigs concurrently in order."""

    async def stage_a(_ctx: WorkflowContext) -> str:
        await asyncio.sleep(0.08)
        return "a"

    async def stage_b(_ctx: WorkflowContext) -> str:
        await asyncio.sleep(0.08)
        return "b"

    stages = [StageConfig("stage_a", stage_a), StageConfig("stage_b", stage_b)]
    context = WorkflowContext(input_data={})

    start = time.perf_counter()
    results = await ParallelExecutor.execute_parallel(stages, context)
    elapsed = time.perf_counter() - start

    assert elapsed < 0.14
    assert results == ["a", "b"]


@pytest.mark.asyncio
async def test_parallel_executor_isolates_partial_failures() -> None:
    """When one parallel stage fails, sibling stages still complete cleanly."""

    async def healthy(_ctx: WorkflowContext) -> str:
        await asyncio.sleep(0.02)
        return "ok"

    async def broken(_ctx: WorkflowContext) -> str:
        raise RuntimeError("branch_error")

    results = await ParallelExecutor.execute_parallel(
        [StageConfig("ok_1", healthy), StageConfig("bad", broken), StageConfig("ok_2", healthy)],
        WorkflowContext(),
    )
    assert results[0] == "ok"
    assert isinstance(results[1], RuntimeError)
    assert results[2] == "ok"


@pytest.mark.asyncio
async def test_execute_stage_configs_respects_max_concurrency_and_retry() -> None:
    """execute_stage_configs honors max_concurrency bounds and per-stage retry configs."""
    active = 0
    peak = 0
    flaky_attempts = 0

    async def bounded_work(ctx: WorkflowContext) -> int:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.03)
        active -= 1
        return int(ctx.input_data.get("base", 1))

    async def flaky_parallel(_ctx: WorkflowContext) -> str:
        nonlocal flaky_attempts
        flaky_attempts += 1
        if flaky_attempts < 2:
            raise RuntimeError("transient")
        return "recovered"

    stages = [
        StageConfig("w1", bounded_work),
        StageConfig("w2", bounded_work),
        StageConfig("w3", bounded_work),
        StageConfig(
            "flaky",
            flaky_parallel,
            retry_config=RetryConfig(max_attempts=2, initial_backoff_seconds=0.005, jitter=False),
        ),
    ]
    results = await execute_stage_configs(
        stages,
        WorkflowContext(input_data={"base": 7}),
        max_concurrency=2,
    )
    assert peak <= 2
    assert results == [7, 7, 7, "recovered"]


@pytest.mark.asyncio
async def test_conditional_state_machine_parallel_group_synchronization() -> None:
    """Explicit parallel group runs insight & opportunity concurrently before concept."""
    seen_before_concept: dict[str, Any] = {}

    async def discovery(_ctx: WorkflowContext) -> dict[str, Any]:
        return {"seed": "auth"}

    async def insight(_ctx: WorkflowContext) -> dict[str, Any]:
        await asyncio.sleep(0.08)
        return {"insight_score": 0.9}

    async def opportunity(_ctx: WorkflowContext) -> dict[str, Any]:
        await asyncio.sleep(0.08)
        return {"opportunity_score": 0.85}

    async def concept(ctx: WorkflowContext) -> dict[str, Any]:
        seen_before_concept["insight"] = ctx.get_stage_result("insight")
        seen_before_concept["opportunity"] = ctx.get_stage_result("opportunity")
        return {"combined": True}

    machine = ConditionalStateMachine(name="parallel_sync")
    machine.add_stage("discovery", discovery)
    machine.add_stage("insight", insight, parallel=True)
    machine.add_stage("opportunity", opportunity, parallel=True)
    machine.add_stage("concept", concept)
    machine.add_parallel_group("research", ["insight", "opportunity"], synchronize_to="concept")
    machine.set_transition("discovery", "research")

    t0 = time.perf_counter()
    result = await machine.execute(WorkflowContext())
    elapsed = time.perf_counter() - t0

    assert result.succeeded is True
    assert elapsed < 0.14
    assert result.stages_executed == ["discovery", "insight", "opportunity", "concept"]
    assert seen_before_concept["insight"] == {"insight_score": 0.9}
    assert seen_before_concept["opportunity"] == {"opportunity_score": 0.85}
    assert any(item.get("status") == "synchronized" for item in result.execution_trace)


@pytest.mark.asyncio
async def test_consecutive_parallel_flag_stages_run_concurrently() -> None:
    """Adjacent stages marked parallel=True auto-batch concurrently without explicit group."""

    async def fast_a(_ctx: WorkflowContext) -> str:
        await asyncio.sleep(0.07)
        return "A"

    async def fast_b(_ctx: WorkflowContext) -> str:
        await asyncio.sleep(0.07)
        return "B"

    machine = ConditionalStateMachine()
    machine.add_stage("start", lambda _ctx: "init")
    machine.add_stage("p1", fast_a, parallel=True)
    machine.add_stage("p2", fast_b, parallel=True)
    machine.add_stage(
        "end",
        lambda ctx: f"{ctx.get_stage_result('p1')}+{ctx.get_stage_result('p2')}",
    )

    t0 = time.perf_counter()
    result = await machine.execute(WorkflowContext())
    elapsed = time.perf_counter() - t0

    assert result.succeeded is True
    assert elapsed < 0.13
    assert result.stages_executed == ["start", "p1", "p2", "end"]
    assert result.context.last_result == "A+B"


@pytest.mark.asyncio
async def test_parallel_group_partial_failure_with_skip_on_failure() -> None:
    """A failing parallel member with skip_on_failure=True allows synchronization to proceed."""

    async def good(_ctx: WorkflowContext) -> str:
        return "good_data"

    async def bad(_ctx: WorkflowContext) -> str:
        raise RuntimeError("non-critical scraper failed")

    machine = ConditionalStateMachine()
    machine.add_stage("good", good, parallel=True)
    machine.add_stage("bad", bad, parallel=True, skip_on_failure=True)
    machine.add_stage("merge", lambda ctx: ctx.get_stage_result("good"))
    machine.add_parallel_group("gather", ["good", "bad"], synchronize_to="merge")
    machine.set_start_stage("gather")

    result = await machine.execute(WorkflowContext())
    assert result.succeeded is True
    assert result.stages_executed == ["good", "merge"]
    assert result.stages_skipped == ["bad"]
    assert result.context.last_result == "good_data"
