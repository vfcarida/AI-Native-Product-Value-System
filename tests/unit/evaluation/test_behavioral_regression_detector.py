"""Unit tests for BehavioralRegressionDetector (W4-04 / ADR-008)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from product_value_system.evaluation.behavioral_metrics import (
    BehavioralProfile,
    BehavioralRegression,
    ConsistencyMetrics,
    ErrorRecoveryMetrics,
    ReasoningPatternMetrics,
    ToolUsageMetrics,
)
from product_value_system.evaluation.behavioral_regression_detector import (
    BehavioralRegressionDetector,
    _parse_created_at,
    _run_distribution_test,
)

pytestmark = pytest.mark.unit


def _profile(
    *,
    redundancy: float = 0.08,
    tool_ok: float = 0.96,
    consistency: float = 0.90,
    recovery: float = 0.92,
    resilience: float = 0.90,
    stability: float = 0.85,
    overall: float = 88.0,
    red_dist: list[float] | None = None,
    cons_dist: list[float] | None = None,
    rec_dist: list[float] | None = None,
    created_at: str | None = None,
) -> BehavioralProfile:
    kwargs: dict[str, Any] = {}
    if created_at is not None:
        kwargs["created_at"] = created_at
    return BehavioralProfile(
        agent_type="discovery",
        trajectory_count=30,
        tool_usage=ToolUsageMetrics(
            total_calls=90,
            redundancy_rate=redundancy,
            overall_success_rate=tool_ok,
            per_trajectory_redundancy=red_dist or [],
        ),
        consistency=ConsistencyMetrics(
            decision_consistency_score=consistency,
            per_group_consistency=cons_dist or [],
        ),
        error_recovery=ErrorRecoveryMetrics(
            recovery_rate=recovery,
            resilience_score=resilience,
            per_trajectory_recovery=rec_dist or [],
        ),
        reasoning_patterns=ReasoningPatternMetrics(pattern_stability_score=stability),
        overall_score=overall,
        **kwargs,
    )


def test_init_validation() -> None:
    with pytest.raises(ValueError, match="statistical_test"):
        BehavioralRegressionDetector(None, statistical_test="chi2")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="significance_level"):
        BehavioralRegressionDetector(None, significance_level=1.0)
    with pytest.raises(ValueError, match="significance_level"):
        BehavioralRegressionDetector(None, significance_level=0.0)


def test_parse_created_at_variants() -> None:
    assert _parse_created_at("") is None
    assert _parse_created_at("not-a-date") is None
    assert _parse_created_at("2026-12-10T10:00:00Z").tzinfo is not None  # type: ignore[union-attr]
    assert _parse_created_at("2026-12-10T10:00:00").tzinfo is UTC  # type: ignore[union-attr]


def test_distribution_test_helpers() -> None:
    assert (
        _run_distribution_test([0.1, 0.2], [0.5, 0.6], method="mann_whitney", direction="increase")
        is None
    )
    assert (
        _run_distribution_test([0.1] * 6, [0.1] * 6, method="mann_whitney", direction="increase")
        == 1.0
    )
    p_mw = _run_distribution_test(
        [0.05] * 12, [0.35] * 12, method="mann_whitney", direction="increase"
    )
    p_ks = _run_distribution_test(
        [0.05] * 12, [0.35] * 12, method="kolmogorov_smirnov", direction="increase"
    )
    assert p_mw is not None and p_mw < 0.01
    assert p_ks is not None and p_ks < 0.01


async def test_detects_tool_usage_redundancy_increase_scalar() -> None:
    base = BehavioralProfile(tool_usage=ToolUsageMetrics(redundancy_rate=0.10))
    curr = BehavioralProfile(tool_usage=ToolUsageMetrics(redundancy_rate=0.30))
    reg = await BehavioralRegressionDetector(base).detect(curr)
    assert reg.detected is True
    assert "tool_usage_redundancy" in reg.changed_metrics
    assert reg.severity == "critical"
    assert reg.before_values["tool_usage_redundancy"] == pytest.approx(0.10)
    assert reg.after_values["tool_usage_redundancy"] == pytest.approx(0.30)


async def test_detects_tool_success_rate_decrease() -> None:
    reg = await BehavioralRegressionDetector(_profile(tool_ok=0.96)).detect(_profile(tool_ok=0.80))
    assert reg.detected is True
    assert "tool_success_rate" in reg.changed_metrics


async def test_detects_consistency_score_decrease() -> None:
    reg = await BehavioralRegressionDetector(_profile(consistency=0.90)).detect(
        _profile(consistency=0.74)
    )
    assert reg.detected is True
    assert "consistency_score" in reg.changed_metrics


async def test_detects_error_recovery_rate_decrease() -> None:
    reg = await BehavioralRegressionDetector(_profile(recovery=0.92)).detect(
        _profile(recovery=0.65)
    )
    assert reg.detected is True
    assert "error_recovery_rate" in reg.changed_metrics


async def test_detects_resilience_score_decrease() -> None:
    reg = await BehavioralRegressionDetector(_profile(resilience=0.90)).detect(
        _profile(resilience=0.70)
    )
    assert reg.detected is True
    assert "resilience_score" in reg.changed_metrics


async def test_detects_pattern_stability_decrease() -> None:
    reg = await BehavioralRegressionDetector(_profile(stability=0.88)).detect(
        _profile(stability=0.55)
    )
    assert reg.detected is True
    assert "pattern_stability" in reg.changed_metrics


async def test_detects_overall_score_decrease() -> None:
    reg = await BehavioralRegressionDetector(_profile(overall=90.0)).detect(_profile(overall=75.0))
    assert reg.detected is True
    assert "overall_score" in reg.changed_metrics


async def test_no_regression_on_benign_variance_or_improvements() -> None:
    base = _profile(redundancy=0.10, consistency=0.85, recovery=0.90, overall=85.0)
    small_var = _profile(redundancy=0.12, consistency=0.83, recovery=0.88, overall=84.0)
    improved = _profile(redundancy=0.02, consistency=0.97, recovery=0.99, overall=96.0)
    det = BehavioralRegressionDetector(base)
    assert (await det.detect(small_var)).detected is False
    assert (await det.detect(improved)).detected is False


async def test_warning_severity_when_delta_between_75_and_100_percent_with_low_pvalue() -> None:
    # Threshold default = 0.15; 75% = 0.1125; delta = 0.12 with p < 0.05 -> warning
    base = _profile(redundancy=0.08, red_dist=[0.08] * 15)
    curr = _profile(redundancy=0.20, red_dist=[0.20] * 15)
    det = BehavioralRegressionDetector(base, statistical_test="mann_whitney")
    reg = await det.detect(curr)
    assert reg.detected is True
    assert reg.severity == "warning"
    assert reg.statistical_tests["tool_usage_redundancy"] < 0.05
    assert det.should_block_deployment(reg) is False


async def test_ks_test_confirms_distribution_regression() -> None:
    base = _profile(consistency=0.92, cons_dist=[0.92] * 15)
    curr = _profile(consistency=0.72, cons_dist=[0.72] * 15)
    det = BehavioralRegressionDetector(base, statistical_test="kolmogorov_smirnov")
    reg = await det.detect(curr)
    assert reg.detected is True
    assert reg.test_method == "kolmogorov_smirnov"
    assert reg.severity == "critical"


async def test_noisy_non_significant_shift_suppressed_by_mann_whitney() -> None:
    base = _profile(redundancy=0.10, red_dist=[0.0] * 9 + [1.0])
    curr = _profile(redundancy=0.25, red_dist=[0.0] * 8 + [1.0, 1.0])
    reg = await BehavioralRegressionDetector(base, significance_level=0.05).detect(curr)
    assert "tool_usage_redundancy" not in reg.changed_metrics


async def test_custom_threshold_overrides() -> None:
    base = _profile(redundancy=0.10)
    curr = _profile(redundancy=0.16)
    det = BehavioralRegressionDetector(base, thresholds={"tool_usage_redundancy_increase": 0.05})
    reg = await det.detect(curr)
    assert reg.detected is True


@pytest.mark.parametrize(
    ("blocking", "severities", "detected", "severity", "expected"),
    [
        (True, ("critical",), True, "critical", True),
        (True, ("critical",), True, "warning", False),
        (True, ("warning", "critical"), True, "warning", True),
        (False, ("critical",), True, "critical", False),
        (True, ("critical",), False, "none", False),
    ],
)
def test_should_block_deployment_matrix(
    blocking: bool, severities: tuple[str, ...], detected: bool, severity: str, expected: bool
) -> None:
    det = BehavioralRegressionDetector(
        None, blocking_enabled=blocking, severity_to_block=severities
    )
    reg = BehavioralRegression(detected=detected, severity=severity)
    assert det.should_block_deployment(reg) is expected


async def test_bootstrap_mode_creates_and_persists_baseline(tmp_path: Path) -> None:
    target = tmp_path / "boot_baseline.json"
    det = BehavioralRegressionDetector(None, baseline_path=target)
    curr = _profile()
    reg = await det.detect(curr)
    assert reg.detected is False
    assert reg.bootstrapped is True
    assert target.is_file()
    assert det.baseline is curr


async def test_stale_baseline_warning_after_max_age_days() -> None:
    old_ts = (
        (datetime(2026, 12, 10, tzinfo=UTC) - timedelta(days=45)).isoformat().replace("+00:00", "Z")
    )
    base = _profile(created_at=old_ts)
    det = BehavioralRegressionDetector(base, max_baseline_age_days=30)
    reg = await det.detect(_profile(), now=datetime(2026, 12, 10))
    assert reg.stale_baseline is True
    assert any("older than 30 days" in w for w in reg.warnings)


def test_reset_baseline_overwrites_file(tmp_path: Path) -> None:
    target = tmp_path / "b.json"
    det = BehavioralRegressionDetector(_profile(overall=80.0))
    newer = _profile(overall=92.0)
    det.reset_baseline(newer, save_path=target)
    assert det.baseline is newer
    assert BehavioralProfile.load(target).overall_score == pytest.approx(92.0)


async def test_multiple_simultaneous_regressions_listed_in_explanation() -> None:
    base = _profile(redundancy=0.05, consistency=0.95, recovery=0.95)
    curr = _profile(redundancy=0.35, consistency=0.70, recovery=0.60)
    reg = await BehavioralRegressionDetector(base).detect(curr)
    assert {"tool_usage_redundancy", "consistency_score", "error_recovery_rate"}.issubset(
        set(reg.changed_metrics)
    )
    assert "critical" in reg.explanation
