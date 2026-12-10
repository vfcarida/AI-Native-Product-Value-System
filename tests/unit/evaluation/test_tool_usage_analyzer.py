"""Unit tests for ToolUsageAnalyzer (W4-04 / L2-ENH)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from product_value_system.evaluation.behavioral_metrics import ToolUsageMetrics
from product_value_system.evaluation.tool_usage_analyzer import ToolUsageAnalyzer
from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep

pytestmark = pytest.mark.unit
T0 = datetime(2026, 12, 10, 12, 0, 0, tzinfo=UTC)


def _step(
    num: int,
    action: str,
    args: dict[str, Any] | None = None,
    *,
    offset_s: float = 0.0,
    duration_ms: float = 50.0,
    result: Any = None,
    error: str | None = None,
) -> TrajectoryStep:
    return TrajectoryStep(
        timestamp=T0 + timedelta(seconds=offset_s),
        step_number=num,
        observation=f"obs {num}",
        thought=f"thought {num}",
        action=action,
        action_input=args or {},
        result={"success": True} if result is None and error is None else result,
        duration_ms=duration_ms,
        error=error,
    )


def test_init_validation() -> None:
    with pytest.raises(ValueError, match="redundancy_threshold_seconds"):
        ToolUsageAnalyzer(redundancy_threshold_seconds=-1.0)
    with pytest.raises(ValueError, match="high_latency_ms"):
        ToolUsageAnalyzer(high_latency_ms=0.0)


async def test_empty_trajectories() -> None:
    metrics = await ToolUsageAnalyzer().analyze([])
    assert metrics.total_calls == 0
    assert metrics.overall_success_rate == 1.0
    assert metrics.redundancy_rate == 0.0
    assert metrics.recommendations == []


async def test_trajectories_without_tool_calls() -> None:
    traj = Trajectory(steps=[_step(1, "final_answer", result="done")])
    metrics = await ToolUsageAnalyzer().analyze([traj])
    assert metrics.total_calls == 0
    assert metrics.per_trajectory_redundancy == [0.0]


async def test_basic_tool_usage_metrics() -> None:
    traj = Trajectory(
        steps=[
            _step(1, "search", {"q": "arr"}, duration_ms=100.0),
            _step(2, "analyze", {"metric": "arr"}, offset_s=1.0, duration_ms=200.0),
            _step(3, "final_answer", offset_s=2.0),
        ]
    )
    metrics = await ToolUsageAnalyzer().analyze([traj])
    assert metrics.total_calls == 2
    assert metrics.calls_by_tool == {"analyze": 1, "search": 1}
    assert metrics.success_rate_by_tool == {"analyze": 1.0, "search": 1.0}
    assert metrics.avg_latency_by_tool == {"analyze": 200.0, "search": 100.0}
    assert metrics.optimal_selection_score == 1.0


async def test_tool_name_case_normalization() -> None:
    traj = Trajectory(
        steps=[_step(1, "Search", {"q": "a"}), _step(2, "search", {"q": "b"}, offset_s=1)]
    )
    metrics = await ToolUsageAnalyzer().analyze([traj])
    assert metrics.calls_by_tool == {"search": 2}


@pytest.mark.parametrize(
    ("result", "error"),
    [
        (None, "timeout"),
        ({"success": False}, None),
        ({"error": "bad input"}, None),
    ],
)
async def test_failure_signals_reduce_success_rate(result: Any, error: str | None) -> None:
    traj = Trajectory(
        steps=[
            _step(1, "query", result=result, error=error),
            _step(2, "query", {"x": 2}, offset_s=1),
        ]
    )
    metrics = await ToolUsageAnalyzer().analyze([traj])
    assert metrics.success_rate_by_tool["query"] == pytest.approx(0.5)
    assert metrics.overall_success_rate == pytest.approx(0.5)


def test_redundant_call_detected_within_window() -> None:
    traj = Trajectory(
        steps=[
            _step(1, "search", {"q": "test"}, offset_s=0.0),
            _step(2, "analyze", {}, offset_s=1.0),
            _step(3, "search", {"q": "test"}, offset_s=2.0),
        ]
    )
    redundant = ToolUsageAnalyzer(redundancy_threshold_seconds=5.0).detect_redundant_calls([traj])
    assert redundant == [(0, 2)]


def test_identical_call_outside_window_not_redundant() -> None:
    traj = Trajectory(
        steps=[
            _step(1, "search", {"q": "test"}, offset_s=0.0),
            _step(2, "search", {"q": "test"}, offset_s=8.5),
        ]
    )
    assert ToolUsageAnalyzer(redundancy_threshold_seconds=5.0).detect_redundant_calls([traj]) == []


def test_identical_call_at_exact_boundary_is_redundant() -> None:
    traj = Trajectory(
        steps=[
            _step(1, "search", {"q": "x"}, offset_s=0.0),
            _step(2, "search", {"q": "x"}, offset_s=5.0),
        ]
    )
    assert ToolUsageAnalyzer(redundancy_threshold_seconds=5.0).detect_redundant_calls([traj]) == [
        (0, 1)
    ]


def test_different_inputs_same_tool_not_redundant() -> None:
    traj = Trajectory(
        steps=[
            _step(1, "search", {"q": "a"}, offset_s=0.0),
            _step(2, "search", {"q": "b"}, offset_s=1.0),
        ]
    )
    assert ToolUsageAnalyzer(redundancy_threshold_seconds=5.0).detect_redundant_calls([traj]) == []


def test_different_key_ordering_same_input_is_redundant() -> None:
    traj = Trajectory(
        steps=[
            _step(1, "search", {"a": 1, "b": 2}, offset_s=0.0),
            _step(2, "search", {"b": 2, "a": 1}, offset_s=1.0),
        ]
    )
    assert ToolUsageAnalyzer().detect_redundant_calls([traj]) == [(0, 1)]


def test_retry_after_failed_call_is_not_flagged_redundant() -> None:
    traj = Trajectory(
        steps=[
            _step(1, "search", {"q": "x"}, offset_s=0.0, error="503 unavailable"),
            _step(2, "search", {"q": "x"}, offset_s=1.0),
        ]
    )
    assert ToolUsageAnalyzer().detect_redundant_calls([traj]) == []


def test_same_call_across_separate_trajectories_not_redundant() -> None:
    t1 = Trajectory(steps=[_step(1, "search", {"q": "x"}, offset_s=0.0)])
    t2 = Trajectory(steps=[_step(1, "search", {"q": "x"}, offset_s=0.5)])
    assert ToolUsageAnalyzer().detect_redundant_calls([t1, t2]) == []


def test_multiple_redundant_calls_tracked_per_tool() -> None:
    traj = Trajectory(
        steps=[
            _step(1, "search", {"q": "x"}, offset_s=0.0),
            _step(2, "search", {"q": "x"}, offset_s=1.0),
            _step(3, "search", {"q": "x"}, offset_s=2.0),
            _step(4, "fetch", {}, offset_s=2.5),
            _step(5, "fetch", {}, offset_s=3.0),
        ]
    )
    metrics = ToolUsageAnalyzer().analyze_sync([traj])
    assert metrics.redundant_calls == 3
    assert metrics.redundant_by_tool == {"fetch": 1, "search": 2}
    assert metrics.redundancy_rate == pytest.approx(0.6)


def test_latency_percentiles_computed() -> None:
    steps = [
        _step(i + 1, "db", {"i": i}, offset_s=float(i), duration_ms=float((i + 1) * 10))
        for i in range(10)
    ]
    metrics = ToolUsageAnalyzer().analyze_sync([Trajectory(steps=steps)])
    p = metrics.latency_percentiles_by_tool["db"]
    assert p["mean"] == pytest.approx(55.0)
    assert p["p50"] == pytest.approx(55.0)
    assert p["p95"] >= 90.0
    assert p["p99"] >= p["p95"]


def test_compute_percentiles_empty_helper() -> None:
    assert ToolUsageAnalyzer()._compute_percentiles([]) == {
        "mean": 0.0,
        "p50": 0.0,
        "p95": 0.0,
        "p99": 0.0,
    }


async def test_success_rate_by_context_signature() -> None:
    traj = Trajectory(
        steps=[
            _step(1, "query", {"b": 1, "a": 2}, offset_s=0),
            _step(2, "query", {"a": 3, "b": 4}, offset_s=1, error="fail"),
            _step(3, "ping", {}, offset_s=2),
        ]
    )
    metrics = await ToolUsageAnalyzer().analyze([traj])
    assert metrics.success_rate_by_context["query(a,b)"] == pytest.approx(0.5)
    assert metrics.success_rate_by_context["ping()"] == 1.0


async def test_optimal_sequences_ranking() -> None:
    good = [
        Trajectory(
            steps=[_step(1, "fetch"), _step(2, "verify", offset_s=1)], metadata={"success": True}
        )
        for _ in range(3)
    ]
    bad = [
        Trajectory(
            steps=[_step(1, "guess"), _step(2, "submit", offset_s=1)], metadata={"success": False}
        )
        for _ in range(2)
    ]
    metrics = await ToolUsageAnalyzer().analyze(good + bad)
    assert metrics.optimal_sequences[0] == {
        "sequence": "fetch -> verify",
        "count": 3,
        "success_rate": 1.0,
    }


def test_recommendations_with_redundant_without_breakdown() -> None:
    metrics = ToolUsageMetrics(total_calls=100, redundant_calls=30, redundancy_rate=0.30)
    recs = ToolUsageAnalyzer().recommend_optimizations(metrics)
    assert any("30%" in r and "cach" in r.lower() for r in recs)


def test_recommendations_with_per_tool_redundancy_failure_and_latency() -> None:
    metrics = ToolUsageMetrics(
        total_calls=100,
        calls_by_tool={"search": 60, "slow_sim": 40},
        success_rate_by_tool={"search": 0.65, "slow_sim": 1.0},
        redundant_calls=25,
        redundancy_rate=0.25,
        redundant_by_tool={"search": 25},
        avg_latency_by_tool={"search": 80.0, "slow_sim": 1400.0},
        latency_percentiles_by_tool={"slow_sim": {"mean": 1400.0, "p95": 2200.0}},
        optimal_sequences=[{"sequence": "search -> slow_sim", "count": 5, "success_rate": 0.9}],
    )
    recs = ToolUsageAnalyzer().recommend_optimizations(metrics)
    joined = " ".join(recs).lower()
    assert "search" in joined and "cache" in joined
    assert "failed" in joined
    assert "latency" in joined
    assert "few-shot" in joined


def test_optimal_selection_score_penalizes_redundancy_and_errors() -> None:
    clean = Trajectory(steps=[_step(1, "a"), _step(2, "b", offset_s=1)])
    noisy = Trajectory(
        steps=[_step(1, "a"), _step(2, "a", offset_s=1), _step(3, "b", offset_s=2, error="err")]
    )
    m_clean = ToolUsageAnalyzer().analyze_sync([clean])
    m_noisy = ToolUsageAnalyzer().analyze_sync([noisy])
    assert m_clean.optimal_selection_score > m_noisy.optimal_selection_score


def test_per_trajectory_redundancy_populated() -> None:
    t1 = Trajectory(steps=[_step(1, "a", {"x": 1}), _step(2, "a", {"x": 1}, offset_s=1)])
    t2 = Trajectory(steps=[_step(1, "a", {"x": 1}), _step(2, "b", {"x": 2}, offset_s=1)])
    m = ToolUsageAnalyzer().analyze_sync([t1, t2])
    assert m.per_trajectory_redundancy == [0.5, 0.0]


def test_non_tool_steps_ignored_in_redundancy() -> None:
    traj = Trajectory(
        steps=[_step(1, "final_answer", offset_s=0), _step(2, "final_answer", offset_s=1)]
    )
    assert ToolUsageAnalyzer().detect_redundant_calls([traj]) == []
