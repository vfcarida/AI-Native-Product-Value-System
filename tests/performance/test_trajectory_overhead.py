"""Performance tests verifying W4-01 capture overhead, judge latency, and storage size."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep
from product_value_system.evaluation.trajectory_evaluator import TrajectoryEvaluator
from product_value_system.orchestrator.trajectory_recorder import TrajectoryRecorder

REPO_ROOT = Path(__file__).resolve().parents[2]
DATASET_PATH = (
    REPO_ROOT / "tests" / "fixtures" / "golden_datasets" / "discovery_agent_trajectories.jsonl"
)
CONFIG_PATH = REPO_ROOT / "config" / "trajectory_evaluation.yaml"
BASE = datetime(2026, 12, 10, 12, 0, 0, tzinfo=UTC)


def _ten_step_trajectory() -> Trajectory:
    steps = [
        TrajectoryStep(
            timestamp=BASE + timedelta(seconds=i),
            step_number=i,
            observation=f"Step {i} checkout scalability observation with metric sample {i}.",
            thought=(
                f"Based on step {i} checkout scalability metrics, next I will analyze "
                f"component {i} latency evidence."
            ),
            action=f"analyze_component_{i}" if i < 10 else "final_answer",
            action_input={"component": i} if i < 10 else {},
            result={"component": i, "p95_ms": 120 + i},
            duration_ms=40.0,
        )
        for i in range(1, 11)
    ]
    return Trajectory(
        steps=steps,
        metadata={
            "trajectory_id": "perf-10",
            "task": "Analyze checkout scalability metrics across components",
            "agent_type": "discovery",
            "expected_min_steps": 10,
            "success": True,
        },
    )


@pytest.mark.benchmark
def test_judge_evaluation_latency_under_100ms(benchmark: Any) -> None:
    """Evaluating a 10-step trajectory with all 4 rubric judges must stay < 100ms."""
    trajectory = _ten_step_trajectory()
    evaluator = TrajectoryEvaluator.from_config(CONFIG_PATH)
    loop = asyncio.new_event_loop()
    try:
        result = benchmark(lambda: loop.run_until_complete(evaluator.evaluate(trajectory)))
    finally:
        loop.close()
    assert result.overall_score > 0
    if benchmark.stats is not None:
        assert benchmark.stats.stats.mean < 0.1


@pytest.mark.unit
def test_trajectory_capture_overhead_under_5_percent() -> None:
    """Recording 5 steps adds < 5% overhead compared to a lightweight 50ms simulated agent run."""
    work_sec = 0.01  # 5 steps x 10ms = 50ms baseline (far faster than real LLM calls)

    def simulated_run() -> None:
        for _ in range(5):
            time.sleep(work_sec)

    t0 = time.perf_counter()
    for _ in range(3):
        simulated_run()
    baseline = time.perf_counter() - t0

    recorder = TrajectoryRecorder(enabled=True, storage_type="memory")
    t1 = time.perf_counter()
    for run_idx in range(3):
        with recorder.capture_trajectory_sync(f"Task {run_idx}", "discovery"):
            for step_idx in range(5):
                time.sleep(work_sec)
                recorder.record_step_sync(
                    observation=f"obs {step_idx}",
                    thought=f"Analyzing checkout step {step_idx} evidence.",
                    action=f"tool_{step_idx}",
                    action_input={"k": step_idx},
                    result={"ok": True},
                )
    with_capture = time.perf_counter() - t1

    overhead = (with_capture - baseline) / baseline
    assert overhead < 0.05, f"Capture overhead exceeded 5%: {overhead:.2%}"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_batch_50_trajectories_under_30s_and_compact_storage() -> None:
    records = [
        json.loads(line)
        for line in DATASET_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    trajectories = [Trajectory.from_dict(r["trajectory"]) for r in records]
    sizes = [len(t.to_json().encode("utf-8")) for t in trajectories]
    assert max(sizes) < 10_240
    assert len(_ten_step_trajectory().to_json().encode("utf-8")) < 10_240

    evaluator = TrajectoryEvaluator.from_config(CONFIG_PATH)
    start = time.perf_counter()
    results = await evaluator.evaluate_batch(trajectories)
    elapsed = time.perf_counter() - start
    assert len(results) == 50
    assert elapsed < 30.0
