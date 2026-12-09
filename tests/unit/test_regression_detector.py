"""Unit tests for W2-01 statistical RegressionDetector (chi-square + parity)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.evaluation.regression_detector import RegressionDetector, chi2_2x2_yates

pytestmark = [pytest.mark.unit, pytest.mark.eval]


def _mock_results(
    passed: int,
    failed: int,
    *,
    category: str = "comparison",
    judge_score: float = 0.96,
) -> list[SimpleNamespace]:
    items: list[SimpleNamespace] = []
    for _ in range(passed):
        items.append(
            SimpleNamespace(
                overall_pass=True,
                metadata={"category": category},
                judge_results=[SimpleNamespace(judge_name="correctness", score=judge_score)],
            )
        )
    for _ in range(failed):
        items.append(
            SimpleNamespace(
                overall_pass=False,
                metadata={"category": category},
                judge_results=[SimpleNamespace(judge_name="correctness", score=0.2)],
            )
        )
    return items


def test_no_regression_when_pass_rate_matches_baseline(tmp_path: Path) -> None:
    baseline_path = tmp_path / "baseline.json"
    baseline_path.write_text(json.dumps({"pass_rate": 0.96, "sample_count": 250}), encoding="utf-8")

    detector = RegressionDetector(degradation_threshold=0.05)
    report = detector.detect(_mock_results(240, 10), baseline_path)

    assert not report.is_regression
    assert not report.threshold_breached
    assert report.gate_passed
    assert report.degradation_pct == pytest.approx(0.0, abs=1e-6)


def test_identical_100_percent_pass_rate_handles_zero_failure_column(tmp_path: Path) -> None:
    baseline_path = tmp_path / "baseline.json"
    baseline_path.write_text(json.dumps({"pass_rate": 1.0, "sample_count": 260}), encoding="utf-8")

    detector = RegressionDetector(degradation_threshold=0.05)
    report = detector.detect(_mock_results(260, 0), baseline_path)

    assert not report.is_regression
    assert report.gate_passed
    assert report.statistical_significance == 1.0
    assert report.test_method == "degenerate_identical"


def test_detects_statistically_significant_degradation_above_5_pct(tmp_path: Path) -> None:
    baseline_path = tmp_path / "baseline.json"
    baseline_path.write_text(json.dumps({"pass_rate": 0.96, "sample_count": 250}), encoding="utf-8")

    detector = RegressionDetector(degradation_threshold=0.05, alpha=0.05)
    # 85% vs 96% -> ~11.46% relative degradation, p < 0.001
    report = detector.detect(_mock_results(212, 38), baseline_path)

    assert report.is_regression
    assert report.threshold_breached
    assert report.min_pass_rate_breached
    assert not report.gate_passed
    assert report.degradation_pct > 0.10
    assert report.statistical_significance < 0.05


def test_100_pct_recall_on_10_pct_drop_from_perfect_baseline(tmp_path: Path) -> None:
    baseline_path = tmp_path / "baseline.json"
    baseline_path.write_text(json.dumps({"pass_rate": 1.0, "sample_count": 260}), encoding="utf-8")

    detector = RegressionDetector(degradation_threshold=0.05, alpha=0.05)
    # 234/260 = 90% (10% drop)
    report = detector.detect(_mock_results(234, 26), baseline_path)

    assert report.is_regression
    assert report.statistical_significance < 0.001


def test_non_significant_small_sample_drop_not_flagged_as_statistical_regression() -> None:
    detector = RegressionDetector(degradation_threshold=0.05, alpha=0.05, min_pass_rate=0.50)
    # Tiny sample (8/10 vs 9/10): relative drop 11%, but p >> 0.05
    report = detector.detect_against_baseline(
        _mock_results(8, 2),
        {"pass_rate": 0.90, "sample_count": 10},
    )
    assert report.threshold_breached
    assert report.statistical_significance > 0.05
    assert not report.is_regression


def test_improvement_over_baseline_never_flagged() -> None:
    detector = RegressionDetector(degradation_threshold=0.05)
    report = detector.detect_against_baseline(
        _mock_results(258, 2),
        {"pass_rate": 0.95, "sample_count": 260},
    )
    assert not report.is_regression
    assert report.degradation_pct < 0.0
    assert report.gate_passed


def test_category_floor_and_judge_warning_reported() -> None:
    detector = RegressionDetector(
        degradation_threshold=0.10,
        min_pass_rate=0.80,
        min_category_pass_rate=0.90,
        min_judge_score=0.90,
    )
    results = _mock_results(98, 2, category="comparison", judge_score=0.98) + _mock_results(
        8, 2, category="risk_assessment", judge_score=0.80
    )
    report = detector.detect_against_baseline(
        results,
        {
            "pass_rate": 0.96,
            "sample_count": 110,
            "per_category_pass_rates": {"comparison": 0.98, "risk_assessment": 0.95},
        },
    )
    assert "risk_assessment" in report.category_regressions
    assert not report.gate_passed


def test_stdlib_chi2_matches_scipy_to_high_precision() -> None:
    scipy_stats = pytest.importorskip("scipy.stats")
    for table in (
        [[212, 38], [240, 10]],
        [[234, 26], [260, 0]],
        [[180, 20], [190, 10]],
        [[8, 2], [9, 1]],
    ):
        s_chi2, s_p = chi2_2x2_yates(table)
        r_chi2, r_p, _, _ = scipy_stats.chi2_contingency(table, correction=True)
        assert s_chi2 == pytest.approx(float(r_chi2), rel=1e-9, abs=1e-12)
        assert s_p == pytest.approx(float(r_p), rel=1e-9, abs=1e-12)


def test_invalid_inputs_raise_clear_errors(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="degradation_threshold"):
        RegressionDetector(degradation_threshold=1.5)
    with pytest.raises(ValueError, match="alpha"):
        RegressionDetector(alpha=0.0)

    detector = RegressionDetector()
    with pytest.raises(ValueError, match="cannot be empty"):
        detector.detect([], tmp_path / "missing.json")
    with pytest.raises(FileNotFoundError, match="update_baseline.py"):
        detector.detect(_mock_results(1, 0), tmp_path / "missing.json")
