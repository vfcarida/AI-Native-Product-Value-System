"""Statistical behavioral regression detection across agent profiles (W4-04 / ADR-008)."""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

import numpy as np
from scipy import stats

from product_value_system.evaluation.behavioral_metrics import (
    BehavioralProfile,
    BehavioralRegression,
)

logger = logging.getLogger(__name__)

DEFAULT_REGRESSION_THRESHOLDS: dict[str, float] = {
    "tool_usage_redundancy_increase": 0.15,
    "tool_success_rate_decrease": 0.10,
    "consistency_score_decrease": 0.10,
    "error_recovery_rate_decrease": 0.20,
    "resilience_score_decrease": 0.15,
    "pattern_stability_decrease": 0.25,
    "overall_score_decrease": 10.0,
}

StatisticalTestName = Literal["mann_whitney", "kolmogorov_smirnov"]


def _parse_created_at(raw: str) -> datetime | None:
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
    except ValueError:
        return None


def _run_distribution_test(
    baseline_samples: list[float],
    current_samples: list[float],
    *,
    method: StatisticalTestName,
    direction: Literal["increase", "decrease"],
) -> float | None:
    """Compute a non-parametric p-value when both distributions carry >= 5 observations."""
    if len(baseline_samples) < 5 or len(current_samples) < 5:
        return None
    base_arr = np.asarray(baseline_samples, dtype=float)
    curr_arr = np.asarray(current_samples, dtype=float)
    if np.allclose(base_arr, base_arr[0]) and np.allclose(curr_arr, curr_arr[0]):
        if math.isclose(float(base_arr[0]), float(curr_arr[0]), abs_tol=1e-9):
            return 1.0
    if method == "kolmogorov_smirnov":
        res = stats.ks_2samp(base_arr, curr_arr)
        pval = float(res.pvalue)
    else:
        alt = "less" if direction == "increase" else "greater"
        res = stats.mannwhitneyu(base_arr, curr_arr, alternative=alt)
        pval = float(res.pvalue)
    return 1.0 if math.isnan(pval) else round(max(0.0, min(1.0, pval)), 6)


class BehavioralRegressionDetector:
    """Detects statistically significant multi-dimensional behavioral regressions."""

    def __init__(
        self,
        baseline: BehavioralProfile | None,
        thresholds: Mapping[str, float] | None = None,
        *,
        statistical_test: StatisticalTestName = "mann_whitney",
        significance_level: float = 0.05,
        blocking_enabled: bool = True,
        severity_to_block: tuple[str, ...] | list[str] = ("critical",),
        max_baseline_age_days: int = 30,
        baseline_path: str | Path | None = None,
    ) -> None:
        if statistical_test not in {"mann_whitney", "kolmogorov_smirnov"}:
            raise ValueError(f"Unsupported statistical_test: {statistical_test!r}")
        if not 0.0 < significance_level < 1.0:
            raise ValueError("significance_level must be in (0.0, 1.0)")
        self.baseline = baseline
        self.thresholds = dict(DEFAULT_REGRESSION_THRESHOLDS)
        if thresholds:
            for k, v in thresholds.items():
                self.thresholds[str(k)] = float(v)
        self.statistical_test: StatisticalTestName = statistical_test
        self.significance_level = float(significance_level)
        self.blocking_enabled = blocking_enabled
        self.severity_to_block = frozenset(s.strip().lower() for s in severity_to_block)
        self.max_baseline_age_days = max(1, int(max_baseline_age_days))
        self.baseline_path = Path(baseline_path) if baseline_path is not None else None

    def reset_baseline(
        self,
        new_baseline: BehavioralProfile,
        *,
        save_path: str | Path | None = None,
    ) -> None:
        """Manually replace the reference baseline and optionally persist it to disk."""
        self.baseline = new_baseline
        target = Path(save_path) if save_path is not None else self.baseline_path
        if target is not None:
            new_baseline.save(target)

    def _is_stale(self, profile: BehavioralProfile, now: datetime) -> bool:
        created = _parse_created_at(profile.created_at)
        if created is None:
            return False
        return (now - created) > timedelta(days=self.max_baseline_age_days)

    def _build_metric_checks(
        self, base: BehavioralProfile, current: BehavioralProfile
    ) -> list[
        tuple[str, float, float, Literal["increase", "decrease"], str, list[float], list[float]]
    ]:
        checks: list[
            tuple[str, float, float, Literal["increase", "decrease"], str, list[float], list[float]]
        ] = [
            (
                "tool_usage_redundancy",
                base.tool_usage.redundancy_rate,
                current.tool_usage.redundancy_rate,
                "increase",
                "tool_usage_redundancy_increase",
                base.tool_usage.per_trajectory_redundancy,
                current.tool_usage.per_trajectory_redundancy,
            ),
            (
                "tool_success_rate",
                base.tool_usage.overall_success_rate,
                current.tool_usage.overall_success_rate,
                "decrease",
                "tool_success_rate_decrease",
                [],
                [],
            ),
            (
                "consistency_score",
                base.consistency.decision_consistency_score,
                current.consistency.decision_consistency_score,
                "decrease",
                "consistency_score_decrease",
                base.consistency.per_group_consistency,
                current.consistency.per_group_consistency,
            ),
            (
                "error_recovery_rate",
                base.error_recovery.recovery_rate,
                current.error_recovery.recovery_rate,
                "decrease",
                "error_recovery_rate_decrease",
                base.error_recovery.per_trajectory_recovery,
                current.error_recovery.per_trajectory_recovery,
            ),
            (
                "resilience_score",
                base.error_recovery.resilience_score,
                current.error_recovery.resilience_score,
                "decrease",
                "resilience_score_decrease",
                [],
                [],
            ),
            (
                "pattern_stability",
                base.reasoning_patterns.pattern_stability_score,
                current.reasoning_patterns.pattern_stability_score,
                "decrease",
                "pattern_stability_decrease",
                [],
                [],
            ),
        ]
        if base.overall_score > 0.0 and current.overall_score > 0.0:
            checks.append(
                (
                    "overall_score",
                    base.overall_score,
                    current.overall_score,
                    "decrease",
                    "overall_score_decrease",
                    [],
                    [],
                )
            )
        return checks

    def _classify_single_metric(
        self,
        b_val: float,
        c_val: float,
        direction: Literal["increase", "decrease"],
        thresh_key: str,
        b_dist: list[float],
        c_dist: list[float],
    ) -> tuple[str | None, float | None]:
        threshold = self.thresholds[thresh_key]
        adverse_delta = (c_val - b_val) if direction == "increase" else (b_val - c_val)
        pval = _run_distribution_test(
            b_dist, c_dist, method=self.statistical_test, direction=direction
        )
        has_rich_samples = len(b_dist) >= 10 and len(c_dist) >= 10 and pval is not None
        stat_ok = (not has_rich_samples) or (pval is not None and pval < self.significance_level)
        if adverse_delta >= threshold - 1e-9 and stat_ok:
            return "critical", pval
        if (
            adverse_delta >= threshold * 0.75
            and pval is not None
            and pval < self.significance_level
        ):
            return "warning", pval
        return None, pval

    def detect_sync(
        self,
        current: BehavioralProfile,
        *,
        now: datetime | None = None,
    ) -> BehavioralRegression:
        """Synchronously compare ``current`` against ``self.baseline``."""
        if self.baseline is None:
            self.reset_baseline(current)
            return BehavioralRegression(
                detected=False,
                severity="none",
                test_method=self.statistical_test,
                explanation=(
                    f"No baseline existed for agent '{current.agent_type}'; "
                    "bootstrapped new baseline from current behavioral profile."
                ),
                bootstrapped=True,
                warnings=["Baseline missing: ran in bootstrap mode with no comparison performed."],
            )

        ref_now = now or datetime.now(UTC)
        if ref_now.tzinfo is None:
            ref_now = ref_now.replace(tzinfo=UTC)
        warnings: list[str] = []
        stale = self._is_stale(self.baseline, ref_now)
        if stale:
            msg = (
                f"Baseline for '{self.baseline.agent_type}' ({self.baseline.created_at}) is older "
                f"than {self.max_baseline_age_days} days; consider refreshing it."
            )
            warnings.append(msg)
            logger.warning("behavioral_regression.stale_baseline %s", msg)

        changed_metrics: list[str] = []
        critical_hits: list[str] = []
        before_values: dict[str, float] = {}
        after_values: dict[str, float] = {}
        deltas: dict[str, float] = {}
        stat_pvals: dict[str, float] = {}

        for name, b_val, c_val, direction, thresh_key, b_dist, c_dist in self._build_metric_checks(
            self.baseline, current
        ):
            level, pval = self._classify_single_metric(
                b_val, c_val, direction, thresh_key, b_dist, c_dist
            )
            if pval is not None:
                stat_pvals[name] = pval
            if level is not None:
                changed_metrics.append(name)
                if level == "critical":
                    critical_hits.append(name)
                before_values[name] = b_val
                after_values[name] = c_val
                deltas[name] = c_val - b_val

        if not changed_metrics:
            return BehavioralRegression(
                detected=False,
                severity="none",
                statistical_tests=stat_pvals,
                test_method=self.statistical_test,
                explanation=(
                    f"No behavioral regression detected for '{current.agent_type}'; "
                    "all monitored dimensions remain within configured tolerances."
                ),
                stale_baseline=stale,
                warnings=warnings,
            )

        severity = "critical" if critical_hits else "warning"
        parts = [
            f"{m}: {before_values[m]:.3f} -> {after_values[m]:.3f} ({deltas[m]:+.3f})"
            for m in changed_metrics
        ]
        explanation = (
            f"Detected {severity} behavioral regression for '{current.agent_type}' across "
            + ", ".join(parts)
            + "."
        )
        return BehavioralRegression(
            detected=True,
            changed_metrics=changed_metrics,
            severity=severity,
            before_values=before_values,
            after_values=after_values,
            deltas=deltas,
            statistical_tests=stat_pvals,
            test_method=self.statistical_test,
            explanation=explanation,
            stale_baseline=stale,
            warnings=warnings,
        )

    async def detect(
        self,
        current: BehavioralProfile,
        *,
        now: datetime | None = None,
    ) -> BehavioralRegression:
        """Asynchronously detect behavioral regressions compared to ``self.baseline``."""
        return self.detect_sync(current, now=now)

    def should_block_deployment(self, regression: BehavioralRegression) -> bool:
        """Return ``True`` when deployment blocking is active for ``regression.severity``."""
        return (
            self.blocking_enabled
            and regression.detected
            and regression.severity.strip().lower() in self.severity_to_block
        )


__all__ = [
    "BehavioralRegressionDetector",
    "DEFAULT_REGRESSION_THRESHOLDS",
    "StatisticalTestName",
]
