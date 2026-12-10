"""Performance benchmarks for W4-04 cross-trajectory behavioral evaluation (NFR-1 / AC-16..20)."""

from __future__ import annotations

import asyncio
import time
import tracemalloc
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from product_value_system.evaluation.behavioral_evaluator import BehavioralEvaluator
from product_value_system.evaluation.behavioral_metrics import MAX_PROFILE_BYTES_TARGET
from product_value_system.evaluation.behavioral_regression_detector import (
    BehavioralRegressionDetector,
)
from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep

T0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def _build_corpus(count: int, steps_per_traj: int = 10) -> list[Trajectory]:
    tools = ("query_metrics", "fetch_feedback", "calculate_roi", "verify_sla")
    observations = (
        "Analyze checkout latency metrics",
        "Inspect billing renewal churn",
        "Evaluate onboarding funnel step",
        "Verify SLA compliance budget",
    )
    trajs: list[Trajectory] = []
    for i in range(count):
        steps: list[TrajectoryStep] = []
        for s in range(steps_per_traj - 1):
            tool = tools[(i + s) % len(tools)]
            err = "transient timeout" if (i % 7 == 0 and s == 2) else None
            steps.append(
                TrajectoryStep(
                    timestamp=T0 + timedelta(seconds=s),
                    step_number=s + 1,
                    observation=observations[(i + s) % len(observations)],
                    thought="First analyze metrics and verify SLA consistency.",
                    action=tool,
                    action_input={"bucket": i % 15, "step": s},
                    duration_ms=40.0 + (s * 5.0),
                    error=err,
                )
            )
        steps.append(
            TrajectoryStep(
                timestamp=T0 + timedelta(seconds=steps_per_traj),
                step_number=steps_per_traj,
                observation="Ready to conclude",
                thought="Therefore summarizing verified results.",
                action="final_answer",
                result={"ok": True},
                duration_ms=10.0,
            )
        )
        trajs.append(Trajectory(steps=steps, metadata={"agent_type": "bench", "success": True}))
    return trajs


@pytest.mark.benchmark
def test_analyze_100_trajectories_under_5_seconds_ac16(benchmark: Any) -> None:
    corpus = _build_corpus(100, steps_per_traj=10)
    evaluator = BehavioralEvaluator.from_config("config/behavioral_evaluation.yaml")

    t0 = time.perf_counter()
    profile = benchmark.pedantic(
        lambda: asyncio.run(evaluator.analyze(corpus, "bench")), rounds=1, iterations=1
    )
    elapsed = time.perf_counter() - t0
    assert profile.trajectory_count == 100
    assert len(profile.to_json().encode("utf-8")) < MAX_PROFILE_BYTES_TARGET
    if benchmark.stats is not None:
        assert benchmark.stats["mean"] < 5.0
    else:
        assert elapsed < 5.0


@pytest.mark.benchmark
def test_analyze_and_regress_1000_trajectories_under_30s_and_500mb_ac17() -> None:
    base_corpus = _build_corpus(1000, steps_per_traj=10)
    curr_corpus = _build_corpus(1000, steps_per_traj=10)
    evaluator = BehavioralEvaluator.from_config("config/behavioral_evaluation.yaml")

    tracemalloc.start()
    t0 = time.perf_counter()
    base_profile = asyncio.run(evaluator.analyze(base_corpus, "bench"))
    curr_profile = asyncio.run(evaluator.analyze(curr_corpus, "bench"))
    regression = asyncio.run(BehavioralRegressionDetector(base_profile).detect(curr_profile))
    elapsed = time.perf_counter() - t0
    _curr_mem, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    assert regression.detected is False
    assert elapsed < 30.0, f"1000-trajectory evaluation + regression took {elapsed:.2f}s"
    assert len(base_profile.to_json().encode("utf-8")) < MAX_PROFILE_BYTES_TARGET
    assert peak_bytes < 500 * 1024 * 1024
