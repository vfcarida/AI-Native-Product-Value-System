"""Offline validation for tool redundancy detection precision and cache optimization (W4-04 / AR-2).

Simulates applying the short-TTL read-through cache recommended by ``ToolUsageAnalyzer`` on a
deterministic 30-trajectory baseline with known duplicate calls and retries after errors.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from product_value_system.evaluation.tool_usage_analyzer import ToolUsageAnalyzer
from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep

pytestmark = pytest.mark.eval
T0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def _apply_recommended_cache(
    trajectories: list[Trajectory], ttl_seconds: float = 5.0
) -> list[Trajectory]:
    """Deduplicate identical successful tool calls within ``ttl_seconds`` per trajectory."""
    optimized: list[Trajectory] = []
    for traj in trajectories:
        seen_ok: dict[str, datetime] = {}
        kept: list[TrajectoryStep] = []
        for step in traj.steps:
            if step.uses_tool:
                sig = step.action_signature()
                prev = seen_ok.get(sig)
                if prev is not None and (step.timestamp - prev).total_seconds() <= ttl_seconds:
                    continue
                if step.error is None:
                    seen_ok[sig] = step.timestamp
            kept.append(
                TrajectoryStep(
                    timestamp=step.timestamp,
                    step_number=len(kept) + 1,
                    observation=step.observation,
                    thought=step.thought,
                    action=step.action,
                    action_input=dict(step.action_input),
                    result=step.result,
                    duration_ms=step.duration_ms,
                    error=step.error,
                )
            )
        optimized.append(Trajectory(steps=kept, metadata=dict(traj.metadata)))
    return optimized


async def test_redundancy_precision_and_30pct_call_reduction_ar2() -> None:
    trajectories: list[Trajectory] = []
    ground_truth_redundant: set[tuple[int, int]] = set()

    for i in range(30):
        steps = [
            TrajectoryStep(
                T0, 1, "obs", "fetch metrics", "query_kpi", {"id": i}, {"ok": True}, 100.0
            ),
            # True redundant duplicate within 5s
            TrajectoryStep(
                T0 + timedelta(seconds=1.5),
                2,
                "obs",
                "repeat fetch",
                "query_kpi",
                {"id": i},
                {"ok": True},
                100.0,
            ),
            # Legitimate distinct parameter
            TrajectoryStep(
                T0 + timedelta(seconds=2.5),
                3,
                "obs",
                "other id",
                "query_kpi",
                {"id": i + 100},
                {"ok": True},
                100.0,
            ),
            # Failed call followed by legitimate error-recovery retry (NOT redundant)
            TrajectoryStep(
                T0 + timedelta(seconds=3.0),
                4,
                "obs",
                "call billing",
                "fetch_billing",
                {"id": i},
                None,
                80.0,
                error="503",
            ),
            TrajectoryStep(
                T0 + timedelta(seconds=3.8),
                5,
                "obs",
                "retry billing",
                "fetch_billing",
                {"id": i},
                {"ok": True},
                80.0,
            ),
            # Second true redundant duplicate within 5s
            TrajectoryStep(
                T0 + timedelta(seconds=4.2),
                6,
                "obs",
                "dup billing",
                "fetch_billing",
                {"id": i},
                {"ok": True},
                80.0,
            ),
            TrajectoryStep(
                T0 + timedelta(seconds=5.0),
                7,
                "obs",
                "done",
                "final_answer",
                {},
                {"done": True},
                10.0,
            ),
        ]
        ground_truth_redundant.add((i, 1))
        ground_truth_redundant.add((i, 5))
        trajectories.append(Trajectory(steps=steps, metadata={"success": True}))

    analyzer = ToolUsageAnalyzer(redundancy_threshold_seconds=5.0)
    predicted = set(analyzer.detect_redundant_calls(trajectories))
    tp = len(predicted & ground_truth_redundant)
    precision = tp / len(predicted)
    recall = tp / len(ground_truth_redundant)
    assert precision >= 0.90, f"Redundancy precision {precision:.2%} < 90%"
    assert recall == 1.0

    base_metrics = await analyzer.analyze(trajectories)
    assert base_metrics.redundant_calls == 60
    assert any("cache" in rec.lower() for rec in base_metrics.recommendations)

    optimized = _apply_recommended_cache(trajectories, ttl_seconds=5.0)
    opt_metrics = await analyzer.analyze(optimized)
    total_call_reduction = (
        base_metrics.total_calls - opt_metrics.total_calls
    ) / base_metrics.total_calls
    redundancy_reduction = (
        base_metrics.redundancy_rate - opt_metrics.redundancy_rate
    ) / base_metrics.redundancy_rate
    assert total_call_reduction >= 0.30, f"Total call reduction {total_call_reduction:.2%} < 30%"
    assert redundancy_reduction >= 0.30
    assert sum(1 for t in optimized if t.success) == sum(1 for t in trajectories if t.success)
