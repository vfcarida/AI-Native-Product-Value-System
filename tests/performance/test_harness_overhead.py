"""Performance overhead, latency, payload size, and memory stability tests (W4-03 / AR-4)."""

from __future__ import annotations

import asyncio
import time
import tracemalloc
from typing import Any

import pytest

from product_value_system.harness.checkpoint_manager import (
    CheckpointManager,
    KeepRecentPolicy,
    StepBasedStrategy,
    TimeBasedStrategy,
)
from product_value_system.harness.enhanced_harness import EnhancedAgentLoop, StepOutcome
from product_value_system.harness.memory_manager import (
    MemoryBudget,
    MemoryManager,
    RelevanceAndRecencyStrategy,
)
from product_value_system.harness.quality_tracker import QualityTracker
from product_value_system.harness.storage.memory_storage import InMemoryStorage


def _paced_executor(delay_s: float = 0.015) -> Any:
    """Simulate lightweight async agent I/O latency so harness overhead % is measurable."""

    async def _run(
        _task: str, step: int, _state: dict[str, Any], _ctx: dict[str, Any]
    ) -> StepOutcome:
        await asyncio.sleep(delay_s)
        return StepOutcome(
            thought=f"Step {step}: analyze telemetry signal and validate state integrity.",
            action=f"op_{step}",
            result={"step": step, "ok": True},
            success=True,
            done=(step >= 10),
        )

    return _run


@pytest.mark.benchmark
def test_checkpoint_and_full_harness_overhead_under_10_percent(benchmark: Any) -> None:
    async def run_baseline() -> float:
        t0 = time.perf_counter()
        loop = EnhancedAgentLoop(
            agent_type="bench", step_executor=_paced_executor(0.015), max_steps=10
        )
        res = await loop.run("Standard benchmark task")
        assert res.success is True
        return time.perf_counter() - t0

    async def run_full_time_strategy() -> float:
        t0 = time.perf_counter()
        cp_mgr = CheckpointManager(storage=InMemoryStorage(), strategy=TimeBasedStrategy(300.0))
        mem_mgr = MemoryManager(
            budget=MemoryBudget(total_max_tokens=4000),
            pruning_strategy=RelevanceAndRecencyStrategy(),
        )
        qt = QualityTracker()
        loop = EnhancedAgentLoop(
            agent_type="bench",
            checkpoint_manager=cp_mgr,
            memory_manager=mem_mgr,
            quality_tracker=qt,
            step_executor=_paced_executor(0.015),
            max_steps=10,
        )
        res = await loop.run("Standard benchmark task")
        assert res.success is True
        return time.perf_counter() - t0

    def _measure() -> tuple[float, float]:
        base = asyncio.run(run_baseline())
        full = asyncio.run(run_full_time_strategy())
        return base, full

    base_samples: list[float] = []
    full_samples: list[float] = []
    for _ in range(3):
        b, f = _measure()
        base_samples.append(b)
        full_samples.append(f)

    benchmark.pedantic(lambda: asyncio.run(run_full_time_strategy()), rounds=1, iterations=1)
    if benchmark.stats is not None:
        assert benchmark.stats["mean"] > 0.0

    median_base = sorted(base_samples)[1]
    median_full = sorted(full_samples)[1]
    overhead = (median_full - median_base) / median_base
    assert overhead < 0.10, (
        f"Full enhanced harness overhead {overhead:.2%} exceeded 10% "
        f"(baseline={median_base * 1000:.1f}ms, full={median_full * 1000:.1f}ms)"
    )


@pytest.mark.benchmark
def test_checkpoint_load_typical_state_under_1s_and_size_under_10mb(benchmark: Any) -> None:
    storage = InMemoryStorage()
    mgr = CheckpointManager(storage=storage, strategy=StepBasedStrategy(1))
    # ~400 KB structured state representing a rich long-running agent snapshot
    state = {
        "step": 25,
        "messages": [
            {"role": "assistant", "content": f"Turn {i}: " + ("analysis " * 40)} for i in range(900)
        ],
        "metrics": {f"kpi_{i}": i * 1.25 for i in range(200)},
    }
    cp_id = asyncio.run(mgr.save_checkpoint(state, {"agent_type": "bench", "step_number": 25}))
    size_bytes = storage.total_bytes()
    assert size_bytes < 10 * 1024 * 1024

    t0 = time.perf_counter()
    restored = benchmark(lambda: asyncio.run(mgr.load_checkpoint(cp_id)))
    elapsed = time.perf_counter() - t0
    assert restored["step"] == 25
    if benchmark.stats is not None:
        assert benchmark.stats["mean"] < 1.0
    else:
        assert elapsed < 1.0


@pytest.mark.benchmark
def test_quality_check_and_memory_prune_latency_and_bounded_heap() -> None:
    tracemalloc.start()
    storage = InMemoryStorage()
    cp_mgr = CheckpointManager(
        storage=storage, strategy=StepBasedStrategy(10), cleanup_policy=KeepRecentPolicy(keep=5)
    )
    mem_mgr = MemoryManager(
        budget=MemoryBudget(max_working_tokens=800, total_max_tokens=800, max_working_messages=20),
        pruning_strategy=RelevanceAndRecencyStrategy(),
    )
    qt = QualityTracker()

    async def _run_long() -> tuple[float, float]:
        q_times: list[float] = []
        p_times: list[float] = []
        for step in range(1, 151):
            await mem_mgr.add_message(
                "assistant", f"Step {step}: long-running telemetry payload " * 6
            )
            tp0 = time.perf_counter()
            await mem_mgr.prune("telemetry payload")
            p_times.append((time.perf_counter() - tp0) * 1000.0)

            tq0 = time.perf_counter()
            await qt.track_step(
                step, "Because trend holds, verify metric.", "check", {"step": step}, True
            )
            q_times.append((time.perf_counter() - tq0) * 1000.0)

            if step % 10 == 0:
                await cp_mgr.save_checkpoint(
                    {"step": step, "mem": mem_mgr.to_state()}, {"step_number": step}
                )
                await cp_mgr.cleanup()
        return max(q_times), max(p_times)

    max_q_ms, max_p_ms = asyncio.run(_run_long())
    _current, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    assert max_q_ms < 50.0, f"Peak quality check {max_q_ms:.2f}ms >= 50ms"
    assert max_p_ms < 100.0, f"Peak memory prune {max_p_ms:.2f}ms >= 100ms"
    assert mem_mgr.get_stats().total_tokens <= 800
    assert peak_bytes < 50 * 1024 * 1024
