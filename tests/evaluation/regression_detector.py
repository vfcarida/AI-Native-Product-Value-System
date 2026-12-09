"""Statistical regression detection comparing evaluation runs to stored baselines (W2-01)."""

from __future__ import annotations

import json
import math
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    from scipy.stats import chi2_contingency as _scipy_chi2_contingency
except ImportError:  # pragma: no cover - optional fallback for slim .[dev] environments
    _scipy_chi2_contingency = None


def chi2_2x2_yates(table: list[list[int]]) -> tuple[float, float]:
    """Exact 2x2 Pearson chi-square test with Yates' continuity correction (df = 1).

    Uses ``P(chi2_1 >= x) = erfc(sqrt(x / 2))``, matching
    ``scipy.stats.chi2_contingency(table, correction=True)`` to floating-point precision.
    """
    a, b = table[0]
    c, d = table[1]
    r1 = a + b
    r2 = c + d
    c1 = a + c
    c2 = b + d
    n = r1 + r2
    if n == 0 or r1 == 0 or r2 == 0 or c1 == 0 or c2 == 0:
        return 0.0, 1.0

    expected = [
        (r1 * c1) / n,
        (r1 * c2) / n,
        (r2 * c1) / n,
        (r2 * c2) / n,
    ]
    observed = [a, b, c, d]
    chi2 = 0.0
    for obs, exp in zip(observed, expected, strict=True):
        diff = abs(obs - exp)
        corrected = max(0.0, diff - 0.5)
        chi2 += (corrected * corrected) / exp

    p_value = math.erfc(math.sqrt(chi2 / 2.0))
    return float(chi2), float(min(1.0, max(0.0, p_value)))


def _run_chi2_test(
    current_pass: int,
    current_fail: int,
    baseline_pass: int,
    baseline_fail: int,
) -> tuple[float, float, str]:
    """Execute 2x2 chi-square homogeneity test safely handling zero-count columns."""
    table = [[current_pass, current_fail], [baseline_pass, baseline_fail]]

    # Degenerate table (e.g. both current and baseline have 0 failures -> identical 100% rates)
    if (current_fail + baseline_fail == 0) or (current_pass + baseline_pass == 0):
        return 0.0, 1.0, "degenerate_identical"
    if (current_pass + current_fail == 0) or (baseline_pass + baseline_fail == 0):
        return 0.0, 1.0, "degenerate_empty"

    if _scipy_chi2_contingency is not None:
        chi2, p_value, _, _ = _scipy_chi2_contingency(table, correction=True)
        return float(chi2), float(p_value), "scipy_chi2_yates"

    chi2, p_value = chi2_2x2_yates(table)
    return chi2, p_value, "stdlib_chi2_yates"


@dataclass(frozen=True, slots=True)
class RegressionReport:
    """Comprehensive statistical comparison of current run vs. baseline."""

    is_regression: bool
    current_pass_rate: float
    baseline_pass_rate: float
    degradation_pct: float  # Relative drop: (baseline - current) / baseline
    statistical_significance: float  # Two-sided p-value
    threshold_breached: bool
    degradation_abs: float = 0.0
    chi2_statistic: float = 0.0
    test_method: str = "scipy_chi2_yates"
    min_pass_rate_breached: bool = False
    category_regressions: dict[str, dict[str, float]] = field(default_factory=dict)
    judge_warnings: dict[str, float] = field(default_factory=dict)
    details: dict[str, Any] = field(default_factory=dict)

    @property
    def gate_passed(self) -> bool:
        """True only when no regression, overall floor holds, and every category meets floor."""
        return (
            (not self.is_regression)
            and (not self.min_pass_rate_breached)
            and (not self.category_regressions)
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize report into CI-friendly JSON structure (for ``eval_results.json``)."""
        return {
            "is_regression": self.is_regression,
            "gate_passed": self.gate_passed,
            "pass_rate": round(self.current_pass_rate * 100.0, 2),
            "baseline_pass_rate": round(self.baseline_pass_rate * 100.0, 2),
            "degradation": round(self.degradation_pct * 100.0, 2),
            "current_pass_rate_ratio": round(self.current_pass_rate, 6),
            "baseline_pass_rate_ratio": round(self.baseline_pass_rate, 6),
            "degradation_abs": round(self.degradation_abs, 6),
            "degradation_pct_ratio": round(self.degradation_pct, 6),
            "chi2_statistic": round(self.chi2_statistic, 6),
            "p_value": round(self.statistical_significance, 6),
            "test_method": self.test_method,
            "threshold_breached": self.threshold_breached,
            "min_pass_rate_breached": self.min_pass_rate_breached,
            "category_regressions": self.category_regressions,
            "judge_warnings": self.judge_warnings,
            "details": self.details,
        }


class RegressionDetector:
    """Detects statistically significant quality regressions using a chi-square test."""

    def __init__(
        self,
        degradation_threshold: float = 0.05,
        *,
        alpha: float = 0.05,
        min_pass_rate: float = 0.95,
        min_category_pass_rate: float = 0.90,
        min_judge_score: float = 0.90,
    ) -> None:
        if not 0.0 <= degradation_threshold <= 1.0:
            raise ValueError("degradation_threshold must be between 0.0 and 1.0")
        if not 0.0 < alpha <= 1.0:
            raise ValueError("alpha must be in (0.0, 1.0]")
        self.degradation_threshold = degradation_threshold
        self.alpha = alpha
        self.min_pass_rate = min_pass_rate
        self.min_category_pass_rate = min_category_pass_rate
        self.min_judge_score = min_judge_score

    def detect(
        self,
        current_results: Sequence[Any],
        baseline_path: str | Path,
    ) -> RegressionReport:
        """Compare ``current_results`` against the JSON baseline at ``baseline_path``."""
        if not current_results:
            raise ValueError("current_results cannot be empty")

        path = Path(baseline_path)
        if not path.is_file():
            raise FileNotFoundError(
                f"Baseline file not found at {path}. Run scripts/update_baseline.py first."
            )

        baseline = json.loads(path.read_text(encoding="utf-8"))
        return self.detect_against_baseline(current_results, baseline)

    def detect_against_baseline(
        self,
        current_results: Sequence[Any],
        baseline: dict[str, Any],
    ) -> RegressionReport:
        """Compare ``current_results`` against an in-memory baseline metrics dict."""
        if not current_results:
            raise ValueError("current_results cannot be empty")

        current_total = len(current_results)
        current_pass_count = sum(1 for r in current_results if bool(r.overall_pass))
        current_fail_count = current_total - current_pass_count
        current_pass_rate = current_pass_count / current_total

        baseline_pass_rate = float(baseline["pass_rate"])
        baseline_total = int(baseline["sample_count"])
        if baseline_total <= 0:
            raise ValueError("baseline sample_count must be positive")
        baseline_pass_count = round(baseline_pass_rate * baseline_total)
        baseline_fail_count = max(0, baseline_total - baseline_pass_count)

        degradation_abs = baseline_pass_rate - current_pass_rate
        degradation_pct = degradation_abs / baseline_pass_rate if baseline_pass_rate > 0.0 else 0.0

        chi2_stat, p_value, method = _run_chi2_test(
            current_pass_count,
            current_fail_count,
            baseline_pass_count,
            baseline_fail_count,
        )

        threshold_breached = degradation_pct > self.degradation_threshold
        is_regression = threshold_breached and (p_value < self.alpha)
        min_pass_rate_breached = current_pass_rate < self.min_pass_rate

        # Per-category breakdown (when metadata dicts are attached)
        cat_buckets: dict[str, list[bool]] = defaultdict(list)
        judge_buckets: dict[str, list[float]] = defaultdict(list)
        for r in current_results:
            meta = getattr(r, "metadata", None)
            if isinstance(meta, dict) and "category" in meta:
                cat_buckets[str(meta["category"])].append(bool(r.overall_pass))
            jrs = getattr(r, "judge_results", None)
            if isinstance(jrs, list):
                for jr in jrs:
                    judge_buckets[str(jr.judge_name)].append(float(jr.score))

        baseline_cats = baseline.get("per_category_pass_rates", {}) or {}
        per_category_current = {
            cat: sum(vals) / len(vals) for cat, vals in sorted(cat_buckets.items())
        }
        category_regressions: dict[str, dict[str, float]] = {}
        for cat, rate in per_category_current.items():
            base_rate = float(baseline_cats.get(cat, 1.0))
            if rate < self.min_category_pass_rate:
                category_regressions[cat] = {
                    "current": round(rate, 4),
                    "baseline": round(base_rate, 4),
                    "min_required": self.min_category_pass_rate,
                }

        per_judge_current = {
            name: sum(vals) / len(vals) for name, vals in sorted(judge_buckets.items())
        }
        judge_warnings = {
            name: round(score, 4)
            for name, score in per_judge_current.items()
            if score < self.min_judge_score
        }

        return RegressionReport(
            is_regression=is_regression,
            current_pass_rate=current_pass_rate,
            baseline_pass_rate=baseline_pass_rate,
            degradation_pct=degradation_pct,
            statistical_significance=p_value,
            threshold_breached=threshold_breached,
            degradation_abs=degradation_abs,
            chi2_statistic=chi2_stat,
            test_method=method,
            min_pass_rate_breached=min_pass_rate_breached,
            category_regressions=category_regressions,
            judge_warnings=judge_warnings,
            details={
                "current_pass_count": current_pass_count,
                "current_fail_count": current_fail_count,
                "current_total": current_total,
                "baseline_pass_count": baseline_pass_count,
                "baseline_fail_count": baseline_fail_count,
                "baseline_total": baseline_total,
                "baseline_pass_rate": baseline_pass_rate,
                "threshold": self.degradation_threshold,
                "alpha": self.alpha,
                "min_pass_rate": self.min_pass_rate,
                "per_category_pass_rates": {
                    k: round(v, 4) for k, v in per_category_current.items()
                },
                "judge_scores": {k: round(v, 4) for k, v in per_judge_current.items()},
            },
        )
