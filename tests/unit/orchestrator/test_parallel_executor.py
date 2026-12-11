"""Unit tests for extended ParallelExecutor stage API and EVO-028 compatibility (W5-02)."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from product_value_system.orchestrator import (
    AgentDefinition,
    DependencyGraph,
    ParallelExecutionConfig,
    ParallelExecutor,
    Stage,
    WorkflowContext,
)

pytestmark = pytest.mark.unit


def _sleep_stage(name: str, delay: float, *, fail: bool = False, output: Any = None) -> Stage:
    async def _run() -> Any:
        await asyncio.sleep(delay)
        if fail:
            raise RuntimeError(f"failed:{name}")
        return output if output is not None else f"done:{name}"

    return Stage(name=name, executor=_run)


def test_parallel_execution_config_validation() -> None:
    with pytest.raises(ValueError, match="max_concurrency"):
        ParallelExecutionConfig(max_concurrency=0)
    with pytest.raises(ValueError, match="timeout_seconds"):
        ParallelExecutionConfig(timeout_seconds=0.0)
    with pytest.raises(ValueError, match="max_concurrent"):
        ParallelExecutor(max_concurrent=0)


async def test_execute_parallel_runs_concurrently() -> None:
    stages = [_sleep_stage(f"s{i}", 0.08) for i in range(4)]
    executor = ParallelExecutor(ParallelExecutionConfig(max_concurrency=4))
    t0 = time.perf_counter()
    results = await executor.execute_parallel(stages, WorkflowContext())
    elapsed = time.perf_counter() - t0
    assert elapsed < 0.25
    assert [r.stage_name for r in results] == ["s0", "s1", "s2", "s3"]
    assert all(r.succeeded for r in results)
    assert executor.last_peak_concurrency == 4


async def test_execute_parallel_empty_returns_empty() -> None:
    executor = ParallelExecutor(config=ParallelExecutionConfig(max_concurrency=2))
    assert await executor.execute_parallel([], WorkflowContext()) == []
    assert executor.last_peak_concurrency == 0


def test_identify_independent_stages_groups_layers() -> None:
    a = Stage("a")
    b = Stage("b")
    c = Stage("c", depends_on=["a", "b"])
    executor = ParallelExecutor(ParallelExecutionConfig())
    groups = executor.identify_independent_stages([a, b, c])
    assert len(groups) == 2
    assert set(groups[0]) == {a, b}
    assert groups[1] == [c]


async def test_execute_parallel_isolates_failures_when_not_fail_fast() -> None:
    stages = [
        _sleep_stage("s1", 0.02, fail=True),
        _sleep_stage("s2", 0.03),
        _sleep_stage("s3", 0.03),
    ]
    executor = ParallelExecutor(ParallelExecutionConfig(max_concurrency=3, fail_fast=False))
    results = await executor.execute_parallel(stages, WorkflowContext())
    assert results[0].failed is True
    assert results[1].succeeded is True
    assert results[2].succeeded is True


async def test_execute_parallel_fail_fast_cancels_slow_siblings() -> None:
    cancelled_seen = False

    async def _slow() -> str:
        nonlocal cancelled_seen
        try:
            await asyncio.sleep(2.0)
            return "late"
        except asyncio.CancelledError:
            cancelled_seen = True
            raise

    stages = [
        _sleep_stage("fast_fail", 0.02, fail=True),
        Stage("slow_peer", executor=_slow),
    ]
    executor = ParallelExecutor(ParallelExecutionConfig(max_concurrency=2, fail_fast=True))
    t0 = time.perf_counter()
    results = await executor.execute_parallel(stages, WorkflowContext())
    assert (time.perf_counter() - t0) < 0.5
    assert results[0].failed is True
    assert results[1].failed is True
    assert "fail_fast" in (results[1].error or "")
    assert cancelled_seen is True


async def test_execute_parallel_fail_fast_all_succeed() -> None:
    stages = [_sleep_stage("a", 0.01), _sleep_stage("b", 0.01)]
    executor = ParallelExecutor(ParallelExecutionConfig(max_concurrency=2, fail_fast=True))
    results = await executor.execute_parallel(stages, WorkflowContext())
    assert all(r.succeeded for r in results)


async def test_execute_parallel_enforces_max_concurrency_limit() -> None:
    active = 0
    peak = 0

    def _make(idx: int) -> Stage:
        async def _run() -> int:
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.03)
            active -= 1
            return idx

        return Stage(f"s{idx}", executor=_run)

    executor = ParallelExecutor(ParallelExecutionConfig(max_concurrency=3))
    results = await executor.execute_parallel([_make(i) for i in range(9)], WorkflowContext())
    assert len(results) == 9
    assert peak <= 3
    assert executor.last_peak_concurrency <= 3


async def test_execute_parallel_enforces_timeout() -> None:
    executor = ParallelExecutor(ParallelExecutionConfig(max_concurrency=2, timeout_seconds=0.10))
    results = await executor.execute_parallel(
        [Stage("fast", executor=lambda: "ok"), _sleep_stage("slow", 0.6)],
        WorkflowContext(),
    )
    assert results[0].succeeded is True
    assert results[1].failed is True
    assert results[1].exception_type == "TimeoutError"


async def test_execute_parallel_wraps_raw_runner_output_and_exception() -> None:
    async def _raw_runner(stage: Stage, _ctx: WorkflowContext) -> Any:
        if stage.name == "bad":
            raise ValueError("runner exploded")
        return f"raw:{stage.name}"

    executor = ParallelExecutor(ParallelExecutionConfig(max_concurrency=2))
    results = await executor.execute_parallel(
        [Stage("good"), Stage("bad")],
        WorkflowContext(),
        stage_runner=_raw_runner,
    )
    assert results[0].output == "raw:good"
    assert results[1].failed is True
    assert "runner exploded" in (results[1].error or "")


async def test_execute_parallel_disabled_uses_sequential_fallback() -> None:
    order: list[str] = []
    stages = [
        Stage("s1", lambda: order.append("s1")),
        Stage("s2", lambda: order.append("s2")),
    ]
    executor = ParallelExecutor(ParallelExecutionConfig(max_concurrency=2), enabled=False)
    results = await executor.execute_parallel(stages, WorkflowContext())
    assert executor.last_used_sequential_fallback is True
    assert order == ["s1", "s2"]
    assert all(r.succeeded for r in results)


async def test_execute_parallel_sequential_fallback_on_infrastructure_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _broken(*_args: Any, **_kwargs: Any) -> list[Any]:
        raise RuntimeError("pool corrupted")

    executor = ParallelExecutor(
        ParallelExecutionConfig(max_concurrency=2, enable_graceful_degradation=True)
    )
    monkeypatch.setattr(executor, "_execute_stages_isolated", _broken)
    results = await executor.execute_parallel([Stage("s1", lambda: 1)], WorkflowContext())
    assert executor.last_used_sequential_fallback is True
    assert results[0].output == 1

    strict = ParallelExecutor(
        ParallelExecutionConfig(max_concurrency=2, enable_graceful_degradation=False)
    )
    monkeypatch.setattr(strict, "_execute_stages_isolated", _broken)
    with pytest.raises(RuntimeError, match="pool corrupted"):
        await strict.execute_parallel([Stage("s1", lambda: 1)], WorkflowContext())


async def test_execute_parallel_sequential_mode_honors_fail_fast() -> None:
    ran: list[str] = []
    stages = [
        Stage("s1", lambda: (_ for _ in ()).throw(RuntimeError("stop"))),
        Stage("s2", lambda: ran.append("s2")),
    ]
    executor = ParallelExecutor(ParallelExecutionConfig(fail_fast=True), enabled=False)
    results = await executor.execute_parallel(stages, WorkflowContext())
    assert len(results) == 1
    assert ran == []


async def test_fan_out_fan_in_sync_async_partial_and_aggregator_error() -> None:
    executor = ParallelExecutor(ParallelExecutionConfig(max_concurrency=3, fail_fast=False))
    ctx = WorkflowContext()
    stages = [_sleep_stage("a", 0.01, output=10), _sleep_stage("b", 0.01, output=20)]
    agg = await executor.fan_out_fan_in(
        stages,
        aggregator=lambda rs: sum(int(r.output) for r in rs if r.succeeded),
        context=ctx,
        name="sum_stage",
    )
    assert agg.succeeded is True
    assert agg.output == 30
    assert agg.metadata["partial_failure"] is False

    async def _async_agg(rs: list[Any]) -> int:
        return len([r for r in rs if r.succeeded])

    partial = await executor.fan_out_fan_in(
        [_sleep_stage("ok", 0.01), _sleep_stage("err", 0.01, fail=True)],
        aggregator=_async_agg,
        context=ctx,
        name="partial_sum",
    )
    assert partial.succeeded is True
    assert partial.output == 1
    assert partial.metadata["partial_failure"] is True
    assert partial.metadata["failed_stages"] == ["err"]

    broken = await executor.fan_out_fan_in(
        [_sleep_stage("ok", 0.01)],
        aggregator=lambda _rs: (_ for _ in ()).throw(ValueError("bad aggregate")),
        context=ctx,
        name="broken_agg",
    )
    assert broken.failed is True
    assert "bad aggregate" in (broken.error or "")


async def test_fail_fast_task_exception_branch(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _boom_invoke(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("unwrapped")

    executor = ParallelExecutor(ParallelExecutionConfig(max_concurrency=2, fail_fast=True))
    monkeypatch.setattr(executor, "_invoke_workflow_stage", _boom_invoke)
    results = await executor.execute_parallel([Stage("x")], WorkflowContext())
    assert results[0].failed is True
    assert "unwrapped" in (results[0].error or "")


async def test_evo028_dependency_graph_execute_remains_backward_compatible() -> None:
    graph = DependencyGraph()
    graph.add_agent(AgentDefinition(name="alpha"))
    graph.add_agent(AgentDefinition(name="beta", depends_on=["alpha"]))
    executor = ParallelExecutor(max_concurrent=2)
    summary = await executor.execute_with_summary(
        dependency_graph=graph,
        initial_inputs={"seed": 5},
        agent_registry={
            "alpha": lambda inp: inp["seed"] + 1,
            "beta": lambda inp: inp["alpha_output"] * 2,
        },
    )
    assert summary.results["alpha"].output == 6
    assert summary.results["beta"].output == 12
    assert summary.layers_executed == 2


async def test_execute_parallel_preserves_input_order_with_reverse_durations() -> None:
    stages = [
        _sleep_stage("slowest", 0.06, output=1),
        _sleep_stage("middle", 0.03, output=2),
        _sleep_stage("fastest", 0.01, output=3),
    ]
    executor = ParallelExecutor(ParallelExecutionConfig(max_concurrency=3))
    results = await executor.execute_parallel(stages, WorkflowContext())
    assert [r.output for r in results] == [1, 2, 3]


async def test_execute_parallel_thread_safe_context_updates() -> None:
    def _writer(i: int) -> Stage:
        async def _run(ctx: WorkflowContext) -> int:
            await asyncio.sleep(0.005)
            ctx.set_metadata(f"k{i}", i)
            return i

        return Stage(f"w{i}", executor=_run)

    ctx = WorkflowContext()
    executor = ParallelExecutor(ParallelExecutionConfig(max_concurrency=5))
    results = await executor.execute_parallel([_writer(i) for i in range(10)], ctx)
    assert len(results) == 10
    assert all(ctx.get_metadata(f"k{i}") == i for i in range(10))


def test_identify_independent_stages_diamond_and_empty() -> None:
    executor = ParallelExecutor(ParallelExecutionConfig())
    assert executor.identify_independent_stages([]) == []
    root = Stage("root")
    left = Stage("left", depends_on=["root"])
    right = Stage("right", depends_on=["root"])
    join = Stage("join", depends_on=["left", "right"])
    layers = executor.identify_independent_stages([join, right, root, left])
    assert [[s.name for s in layer] for layer in layers] == [["root"], ["right", "left"], ["join"]]


async def test_fan_out_fan_in_records_result_in_context() -> None:
    ctx = WorkflowContext()
    executor = ParallelExecutor(ParallelExecutionConfig(max_concurrency=2))
    out = await executor.fan_out_fan_in(
        [_sleep_stage("x", 0.005, output=2), _sleep_stage("y", 0.005, output=3)],
        aggregator=lambda rs: [r.stage_name for r in rs],
        context=ctx,
        name="collect_names",
    )
    assert out.output == ["x", "y"]
    assert ctx.get_result("collect_names") is out


def test_parallel_executor_accepts_config_positionally_and_sets_fallback_flag() -> None:
    cfg = ParallelExecutionConfig(max_concurrency=7, enable_graceful_degradation=False)
    executor = ParallelExecutor(cfg)
    assert executor.max_concurrent == 7
    assert executor.fallback_to_sequential is False
