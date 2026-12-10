"""Unit tests for behavioral metrics dataclasses and serialization (W4-04)."""

from __future__ import annotations

from pathlib import Path

import pytest

from product_value_system.evaluation.behavioral_metrics import (
    DEFAULT_BEHAVIORAL_WEIGHTS,
    MAX_PROFILE_BYTES_TARGET,
    BehavioralComparison,
    BehavioralProfile,
    BehavioralRegression,
    ConsistencyMetrics,
    ErrorRecoveryMetrics,
    OptimizationRecommendation,
    ReasoningPatternMetrics,
    ToolUsageMetrics,
    downsample_floats,
)

pytestmark = pytest.mark.unit


def test_default_weights_sum_to_one() -> None:
    assert sum(DEFAULT_BEHAVIORAL_WEIGHTS.values()) == pytest.approx(1.0)


@pytest.mark.parametrize(
    ("count", "limit", "expected_len"), [(0, 10, 0), (5, 10, 5), (500, 200, 200), (10, 10, 10)]
)
def test_downsample_floats_caps_length_deterministically(
    count: int, limit: int, expected_len: int
) -> None:
    src = [i / 10.0 for i in range(count)]
    out = downsample_floats(src, limit=limit)
    assert len(out) == expected_len
    if count > 0:
        assert out[0] == round(src[0], 4)
        assert out[-1] == round(src[-1], 4)


def test_optimization_recommendation_roundtrip() -> None:
    rec = OptimizationRecommendation("tool_usage", "Cache search", "Desc", "~20% cost", 81.2346)
    restored = OptimizationRecommendation.from_dict(rec.to_dict())
    assert restored.category == "tool_usage"
    assert restored.priority_score == pytest.approx(81.235)


def test_tool_usage_metrics_roundtrip() -> None:
    m = ToolUsageMetrics(
        total_calls=12,
        calls_by_tool={"search": 8, "calc": 4},
        success_rate_by_tool={"search": 0.875, "calc": 1.0},
        overall_success_rate=0.9167,
        redundant_calls=2,
        redundancy_rate=0.1667,
        redundant_by_tool={"search": 2},
        avg_latency_by_tool={"search": 120.5, "calc": 10.2},
        latency_percentiles_by_tool={
            "search": {"mean": 120.5, "p50": 110.0, "p95": 200.0, "p99": 220.0}
        },
        success_rate_by_context={"search(q)": 0.875},
        optimal_sequences=[{"sequence": "search -> calc", "count": 3, "success_rate": 1.0}],
        optimal_selection_score=0.8792,
        per_trajectory_redundancy=[0.0, 0.25],
        recommendations=["Cache search"],
    )
    assert ToolUsageMetrics.from_dict(m.to_dict()).to_dict() == m.to_dict()


def test_tool_usage_metrics_caps_context_and_recommendations() -> None:
    m = ToolUsageMetrics(
        success_rate_by_context={f"t({i})": 1.0 for i in range(40)},
        recommendations=[f"rec-{i}" for i in range(20)],
    )
    d = m.to_dict()
    assert len(d["success_rate_by_context"]) == 25
    assert len(d["recommendations"]) == 10


def test_reasoning_pattern_metrics_roundtrip() -> None:
    m = ReasoningPatternMetrics(
        primary_pattern="exploratory",
        pattern_distribution={"exploratory": 0.6, "exploitative": 0.2, "hybrid": 0.2},
        pattern_frequency={"exploratory": 6, "exploitative": 2, "hybrid": 2},
        pattern_stability_score=0.14,
        success_by_pattern={"exploratory": 0.8333},
        success_correlation={"exploratory": 0.25},
        reasoning_structures={"verification": 4},
        detected_antipatterns=["circular_reasoning"],
        antipattern_counts={"circular_reasoning": 1},
    )
    assert ReasoningPatternMetrics.from_dict(m.to_dict()).to_dict() == m.to_dict()


def test_error_recovery_metrics_roundtrip() -> None:
    m = ErrorRecoveryMetrics(
        total_errors=5,
        error_rate=0.5,
        recovered_errors=4,
        recovery_rate=0.8,
        recovery_time_ms=345.678,
        avg_recovery_steps=1.25,
        strategy_distribution={"retry": 0.4, "adapt": 0.4, "degrade": 0.0, "fail": 0.2},
        resilience_score=0.82,
        recovery_trend=0.25,
        per_trajectory_recovery=[1.0, 0.5],
    )
    assert ErrorRecoveryMetrics.from_dict(m.to_dict()).to_dict() == m.to_dict()


def test_consistency_metrics_roundtrip() -> None:
    m = ConsistencyMetrics(
        decision_consistency_score=0.88,
        state_consistency_score=0.75,
        similar_state_groups=4,
        consistent_decisions=14,
        total_comparable_decisions=16,
        contradictions_count=1,
        contradictions=[
            {"state": "s", "actions": ["approve", "reject"], "counts": {"approve": 1, "reject": 1}}
        ],
        temperature_sensitivity=0.18,
        consistency_by_temperature={"0.00": 0.98, "0.80": 0.80},
        per_group_consistency=[1.0, 1.0, 1.0, 0.5],
    )
    assert ConsistencyMetrics.from_dict(m.to_dict()).to_dict() == m.to_dict()


def test_behavioral_profile_json_and_file_roundtrip(tmp_path: Path) -> None:
    profile = BehavioralProfile(
        agent_type="discovery",
        trajectory_count=20,
        overall_score=84.56,
        recommendations=["Cache calls"],
        ranked_optimizations=[OptimizationRecommendation("tool_usage", "t", "d", "10%", 70.0)],
        insufficient_data=False,
        failed_analyzers={},
        warnings=["sample note"],
        metadata={"env": "test"},
    )
    path = profile.save(tmp_path / "sub" / "baseline.json")
    loaded = BehavioralProfile.load(path)
    assert loaded.agent_type == "discovery"
    assert loaded.overall_score == pytest.approx(84.56)
    assert len(loaded.ranked_optimizations) == 1
    assert BehavioralProfile.from_json(profile.to_json()).agent_type == "discovery"


def test_behavioral_profile_compact_json_stays_under_50kb_with_large_vectors() -> None:
    profile = BehavioralProfile(
        agent_type="scale",
        trajectory_count=2000,
        tool_usage=ToolUsageMetrics(per_trajectory_redundancy=[0.123456] * 2000),
        error_recovery=ErrorRecoveryMetrics(per_trajectory_recovery=[0.95] * 2000),
        consistency=ConsistencyMetrics(per_group_consistency=[0.88] * 2000),
    )
    assert len(profile.to_json().encode("utf-8")) < MAX_PROFILE_BYTES_TARGET


def test_behavioral_profile_default_empty_deserialization() -> None:
    restored = BehavioralProfile.from_dict({})
    assert restored.agent_type == "unknown"
    assert restored.trajectory_count == 0
    assert restored.created_at.endswith("Z")


def test_behavioral_regression_and_comparison_to_dict() -> None:
    reg = BehavioralRegression(
        detected=True,
        changed_metrics=["tool_usage_redundancy"],
        severity="critical",
        before_values={"tool_usage_redundancy": 0.1},
        after_values={"tool_usage_redundancy": 0.3},
        deltas={"tool_usage_redundancy": 0.2},
        statistical_tests={"tool_usage_redundancy": 0.0012},
        explanation="regression found",
    )
    comp = BehavioralComparison(
        baseline_agent="disc",
        current_agent="disc",
        overall_score_delta=-12.345,
        metric_deltas={"overall_score": -12.345},
        regression=reg,
        summary="summary",
    )
    assert reg.to_dict()["severity"] == "critical"
    assert comp.to_dict()["overall_score_delta"] == -12.35
