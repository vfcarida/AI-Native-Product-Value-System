"""Frequentist and Bayesian statistical tests for A/B experimentation (W6-02)."""

from __future__ import annotations

import asyncio
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, cast

import numpy as np
from scipy.stats import chi2_contingency, levene, norm
from scipy.stats import t as student_t

NanPolicyKind = Literal["raise", "omit"]
AdjustmentKind = Literal["bonferroni", "benjamini_hochberg", "none"]
PriorPresetKind = Literal["uninformative", "weakly_informative", "informative"]
AlphaSpendingKind = Literal["obrien_fleming", "pocock"]

_PRIOR_PRESETS: dict[str, tuple[float, float]] = {
    "uninformative": (1.0, 1.0),
    "weakly_informative": (2.0, 2.0),
    "informative": (10.0, 40.0),
}


@dataclass
class TestResult:
    """Frequentist hypothesis test outcome with confidence interval and plain-English summary."""

    __test__ = False

    test_type: str
    statistic: float
    p_value: float
    confidence_interval: tuple[float, float]
    effect_size: float
    effect_size_type: str
    summary: str
    significant: bool
    alpha: float = 0.05
    odds_ratio: float | None = None
    risk_ratio: float | None = None
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``TestResult`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "test_type": self.test_type,
            "statistic": round(self.statistic, 6),
            "p_value": round(self.p_value, 8),
            "confidence_interval": [
                round(self.confidence_interval[0], 6),
                round(self.confidence_interval[1], 6),
            ],
            "effect_size": round(self.effect_size, 6),
            "effect_size_type": self.effect_size_type,
            "summary": self.summary,
            "significant": self.significant,
            "alpha": self.alpha,
            "odds_ratio": round(self.odds_ratio, 6) if self.odds_ratio is not None else None,
            "risk_ratio": round(self.risk_ratio, 6) if self.risk_ratio is not None else None,
            "warnings": list(self.warnings),
        }


@dataclass
class BayesianTestResult:
    """Bayesian A/B test posterior summary with credible interval and lift probability."""

    test_type: str
    posterior_mean_treatment: float
    posterior_mean_control: float
    credible_interval: tuple[float, float]
    prob_treatment_better: float
    expected_lift: float
    summary: str
    credible_level: float = 0.95
    posterior_predictive_p_value: float | None = None
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``BayesianTestResult`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "test_type": self.test_type,
            "posterior_mean_treatment": round(self.posterior_mean_treatment, 6),
            "posterior_mean_control": round(self.posterior_mean_control, 6),
            "credible_interval": [
                round(self.credible_interval[0], 6),
                round(self.credible_interval[1], 6),
            ],
            "prob_treatment_better": round(self.prob_treatment_better, 6),
            "expected_lift": round(self.expected_lift, 6),
            "summary": self.summary,
            "credible_level": self.credible_level,
            "posterior_predictive_p_value": (
                round(self.posterior_predictive_p_value, 6)
                if self.posterior_predictive_p_value is not None
                else None
            ),
            "warnings": list(self.warnings),
        }


def _clean_numeric_array(
    values: Sequence[float],
    name: str,
    nan_policy: NanPolicyKind,
    warnings_list: list[str],
) -> np.ndarray[Any, np.dtype[np.float64]]:
    arr = np.asarray(values, dtype=np.float64)
    if arr.size == 0:
        raise ValueError(f"{name} sample must not be empty")
    bad_mask = ~np.isfinite(arr)
    if np.any(bad_mask):
        n_bad = int(np.sum(bad_mask))
        if nan_policy == "raise":
            raise ValueError(f"{name} contains {n_bad} NaN/Inf value(s) (nan_policy='raise')")
        warnings_list.append(f"Dropped {n_bad} NaN/Inf value(s) from {name}.")
        arr = arr[~bad_mask]
    if arr.size < 2:
        raise ValueError(f"{name} must contain at least 2 finite observations, got {arr.size}")
    return cast(np.ndarray[Any, np.dtype[np.float64]], arr)


def _validate_alpha(alpha: float) -> None:
    if not (0.0 < alpha < 1.0):
        raise ValueError(f"alpha must be strictly in (0, 1), got {alpha}")


class StatisticalTests:
    """
    Frequentist and Bayesian statistical hypothesis testing suite (W6-02).

    Handles zero-variance groups gracefully (EH-3.2), flags low expected counts
    in chi-square tests (EH-3.1), enforces configurable NaN policy (EH-3.3), and
    provides both synchronous and async-compatible entrypoints.
    """

    def __init__(self, *, nan_policy: NanPolicyKind = "raise") -> None:
        if nan_policy not in ("raise", "omit"):
            raise ValueError(f"nan_policy must be 'raise' or 'omit', got {nan_policy!r}")
        self.nan_policy: NanPolicyKind = nan_policy

    # ------------------------------------------------------------------
    # Frequentist tests
    # ------------------------------------------------------------------

    def welch_t_test(
        self,
        treatment: Sequence[float],
        control: Sequence[float],
        alpha: float = 0.05,
    ) -> TestResult:
        """Two-sample Welch's t-test (does not assume equal variances)."""
        _validate_alpha(alpha)
        warnings_list: list[str] = []
        t_arr = _clean_numeric_array(treatment, "treatment", self.nan_policy, warnings_list)
        c_arr = _clean_numeric_array(control, "control", self.nan_policy, warnings_list)

        n1, n2 = len(t_arr), len(c_arr)
        m1, m2 = float(np.mean(t_arr)), float(np.mean(c_arr))
        v1, v2 = float(np.var(t_arr, ddof=1)), float(np.var(c_arr, ddof=1))
        diff = m1 - m2
        se_sq = v1 / n1 + v2 / n2

        if se_sq <= 1e-18:
            warnings_list.append("Zero variance in both groups; returning degenerate result.")
            stat = 0.0 if abs(diff) <= 1e-12 else math.copysign(float("inf"), diff)
            p_val = 1.0 if abs(diff) <= 1e-12 else 0.0
            ci = (diff, diff)
            cohen_d = 0.0
        else:
            se = math.sqrt(se_sq)
            stat = diff / se
            num = se_sq**2
            denom = ((v1 / n1) ** 2) / (n1 - 1) + ((v2 / n2) ** 2) / (n2 - 1)
            df = num / denom if denom > 0.0 else float(n1 + n2 - 2)
            p_val = float(2.0 * student_t.sf(abs(stat), df))
            t_crit = float(student_t.ppf(1.0 - alpha / 2.0, df))
            ci = (diff - t_crit * se, diff + t_crit * se)
            pooled_var = ((n1 - 1) * v1 + (n2 - 1) * v2) / max(1, n1 + n2 - 2)
            cohen_d = diff / math.sqrt(pooled_var) if pooled_var > 1e-18 else 0.0

        sig = bool(p_val < alpha)
        verdict = "Statistically significant" if sig else "Not statistically significant"
        summary = (
            f"{verdict} difference (Welch's t-test): treatment mean={m1:.4g} vs "
            f"control mean={m2:.4g}, diff={diff:+.4g}, "
            f"{(1.0 - alpha) * 100:.0f}% CI [{ci[0]:.4g}, {ci[1]:.4g}], "
            f"Cohen's d={cohen_d:.3f}, p={p_val:.4g}."
        )
        return TestResult(
            test_type="welch_t_test",
            statistic=stat,
            p_value=p_val,
            confidence_interval=ci,
            effect_size=cohen_d,
            effect_size_type="cohen_d",
            summary=summary,
            significant=sig,
            alpha=alpha,
            warnings=warnings_list,
        )

    def independent_t_test(
        self,
        treatment: Sequence[float],
        control: Sequence[float],
        alpha: float = 0.05,
    ) -> TestResult:
        """Student's independent two-sample t-test (equal variance + Levene variance check)."""
        _validate_alpha(alpha)
        warnings_list: list[str] = []
        t_arr = _clean_numeric_array(treatment, "treatment", self.nan_policy, warnings_list)
        c_arr = _clean_numeric_array(control, "control", self.nan_policy, warnings_list)

        n1, n2 = len(t_arr), len(c_arr)
        m1, m2 = float(np.mean(t_arr)), float(np.mean(c_arr))
        v1, v2 = float(np.var(t_arr, ddof=1)), float(np.var(c_arr, ddof=1))
        diff = m1 - m2

        if v1 > 0.0 or v2 > 0.0:
            _lev_stat, lev_p = levene(t_arr, c_arr)
            if np.isfinite(lev_p) and float(lev_p) < 0.05:
                warnings_list.append(
                    f"Levene's test suggests unequal variances (p={float(lev_p):.4g}); "
                    "prefer welch_t_test."
                )

        df = n1 + n2 - 2
        pooled_var = ((n1 - 1) * v1 + (n2 - 1) * v2) / max(1, df)
        if pooled_var <= 1e-18:
            warnings_list.append("Zero pooled variance; returning degenerate result.")
            stat = 0.0 if abs(diff) <= 1e-12 else math.copysign(float("inf"), diff)
            p_val = 1.0 if abs(diff) <= 1e-12 else 0.0
            ci = (diff, diff)
            cohen_d = 0.0
        else:
            se = math.sqrt(pooled_var * (1.0 / n1 + 1.0 / n2))
            stat = diff / se
            p_val = float(2.0 * student_t.sf(abs(stat), df))
            t_crit = float(student_t.ppf(1.0 - alpha / 2.0, df))
            ci = (diff - t_crit * se, diff + t_crit * se)
            cohen_d = diff / math.sqrt(pooled_var)

        sig = bool(p_val < alpha)
        verdict = "Statistically significant" if sig else "Not statistically significant"
        summary = (
            f"{verdict} difference (Student's t-test): diff={diff:+.4g}, "
            f"{(1.0 - alpha) * 100:.0f}% CI [{ci[0]:.4g}, {ci[1]:.4g}], "
            f"Cohen's d={cohen_d:.3f}, p={p_val:.4g}."
        )
        return TestResult(
            test_type="independent_t_test",
            statistic=stat,
            p_value=p_val,
            confidence_interval=ci,
            effect_size=cohen_d,
            effect_size_type="cohen_d",
            summary=summary,
            significant=sig,
            alpha=alpha,
            warnings=warnings_list,
        )

    def z_test_proportions(
        self,
        conversions_treatment: int,
        total_treatment: int,
        conversions_control: int,
        total_control: int,
        alpha: float = 0.05,
        *,
        continuity_correction: bool = False,
    ) -> TestResult:
        """Two-proportion z-test with Wald confidence interval, odds ratio, and risk ratio."""
        _validate_alpha(alpha)
        if total_treatment < 1 or total_control < 1:
            raise ValueError("total_treatment and total_control must both be >= 1")
        if not (0 <= conversions_treatment <= total_treatment):
            raise ValueError("conversions_treatment must be in [0, total_treatment]")
        if not (0 <= conversions_control <= total_control):
            raise ValueError("conversions_control must be in [0, total_control]")

        warnings_list: list[str] = []
        p_t = conversions_treatment / total_treatment
        p_c = conversions_control / total_control
        diff = p_t - p_c
        p_pool = (conversions_treatment + conversions_control) / (total_treatment + total_control)

        if (
            min(conversions_treatment, total_treatment - conversions_treatment) < 5
            or min(conversions_control, total_control - conversions_control) < 5
        ):
            warnings_list.append(
                "Normal approximation warning: fewer than 5 successes or failures in a group."
            )

        se_pool = math.sqrt(
            max(0.0, p_pool * (1.0 - p_pool) * (1.0 / total_treatment + 1.0 / total_control))
        )
        se_unpooled = math.sqrt(
            max(0.0, p_t * (1.0 - p_t) / total_treatment + p_c * (1.0 - p_c) / total_control)
        )
        z_crit = float(norm.ppf(1.0 - alpha / 2.0))

        if se_pool <= 1e-18:
            warnings_list.append(
                "Zero pooled variance in proportions; returning degenerate result."
            )
            z_stat = 0.0
            p_val = 1.0
            ci = (diff, diff)
        else:
            adj = (
                0.5 * (1.0 / total_treatment + 1.0 / total_control)
                if continuity_correction
                else 0.0
            )
            num = max(0.0, abs(diff) - adj)
            z_stat = math.copysign(num / se_pool, diff)
            p_val = float(2.0 * norm.sf(abs(z_stat)))
            ci = (diff - z_crit * se_unpooled, diff + z_crit * se_unpooled)

        # Haldane-Anscombe 0.5 adjustment when computing odds ratio / risk ratio at zero boundary
        a = conversions_treatment
        b = total_treatment - conversions_treatment
        c = conversions_control
        d = total_control - conversions_control
        if 0 in (a, b, c, d):
            odds_ratio = ((a + 0.5) * (d + 0.5)) / ((b + 0.5) * (c + 0.5))
        else:
            odds_ratio = (a * d) / (b * c)
        risk_ratio = (p_t / p_c) if p_c > 0.0 else (float("inf") if p_t > 0.0 else 1.0)

        sig = bool(p_val < alpha)
        verdict = "Statistically significant" if sig else "Not statistically significant"
        summary = (
            f"{verdict} proportion difference (z-test): treatment={p_t * 100:.2f}% vs "
            f"control={p_c * 100:.2f}% ({diff * 100:+.2f}pp), "
            f"{(1.0 - alpha) * 100:.0f}% CI [{ci[0] * 100:.2f}pp, {ci[1] * 100:.2f}pp], "
            f"OR={odds_ratio:.3f}, RR={risk_ratio:.3f}, p={p_val:.4g}."
        )
        return TestResult(
            test_type="z_test_proportions",
            statistic=z_stat,
            p_value=p_val,
            confidence_interval=ci,
            effect_size=diff,
            effect_size_type="proportion_diff",
            summary=summary,
            significant=sig,
            alpha=alpha,
            odds_ratio=odds_ratio,
            risk_ratio=risk_ratio,
            warnings=warnings_list,
        )

    def chi_square_test(
        self,
        observed_treatment: Sequence[int],
        observed_control: Sequence[int],
        alpha: float = 0.05,
    ) -> TestResult:
        """Pearson chi-square test of independence for categorical outcomes with Cramér's V."""
        _validate_alpha(alpha)
        t_obs = np.asarray(observed_treatment, dtype=np.int64)
        c_obs = np.asarray(observed_control, dtype=np.int64)
        if t_obs.size < 2 or t_obs.size != c_obs.size:
            raise ValueError(
                "observed_treatment and observed_control must have matching length >= 2"
            )
        if np.any(t_obs < 0) or np.any(c_obs < 0):
            raise ValueError("Observed category counts must be non-negative")

        warnings_list: list[str] = []
        table = np.vstack([t_obs, c_obs])
        total = int(table.sum())
        if total == 0 or int(t_obs.sum()) == 0 or int(c_obs.sum()) == 0:
            raise ValueError("Both treatment and control must have positive total counts")

        nonzero_cols = table.sum(axis=0) > 0
        if int(np.sum(nonzero_cols)) < 2:
            warnings_list.append("Degenerate contingency table (< 2 populated categories).")
            return TestResult(
                test_type="chi_square_test",
                statistic=0.0,
                p_value=1.0,
                confidence_interval=(0.0, 0.0),
                effect_size=0.0,
                effect_size_type="cramers_v",
                summary="Not statistically significant (degenerate single-category table), p=1.",
                significant=False,
                alpha=alpha,
                warnings=warnings_list,
            )

        filtered = table[:, nonzero_cols]
        chi2_stat, p_val, _dof, expected = chi2_contingency(filtered, correction=False)
        if float(np.min(expected)) < 5.0:
            warnings_list.append(
                f"Minimum expected cell count is {float(np.min(expected)):.2f} (< 5); "
                "chi-square approximation may be inaccurate."
            )

        min_dim = min(filtered.shape[0] - 1, filtered.shape[1] - 1)
        cramers_v = math.sqrt(float(chi2_stat) / (total * max(1, min_dim)))
        # Asymptotic standard error approximation for Cramér's V CI bounded to [0, 1]
        se_v = math.sqrt((1.0 - cramers_v**2) / max(1, total))
        z_crit = float(norm.ppf(1.0 - alpha / 2.0))
        ci = (max(0.0, cramers_v - z_crit * se_v), min(1.0, cramers_v + z_crit * se_v))

        sig = bool(float(p_val) < alpha)
        verdict = "Statistically significant" if sig else "Not statistically significant"
        summary = (
            f"{verdict} categorical association (chi-square): chi2={float(chi2_stat):.4g}, "
            f"Cramér's V={cramers_v:.4f}, p={float(p_val):.4g}."
        )
        return TestResult(
            test_type="chi_square_test",
            statistic=float(chi2_stat),
            p_value=float(p_val),
            confidence_interval=ci,
            effect_size=cramers_v,
            effect_size_type="cramers_v",
            summary=summary,
            significant=sig,
            alpha=alpha,
            warnings=warnings_list,
        )

    @staticmethod
    def adjust_p_values(
        p_values: Sequence[float],
        method: AdjustmentKind = "bonferroni",
    ) -> list[float]:
        """Adjust p-values for multiple comparisons (Bonferroni or Benjamini-Hochberg FDR)."""
        if not p_values:
            return []
        vals = [float(p) for p in p_values]
        if any(not (0.0 <= p <= 1.0) for p in vals):
            raise ValueError("All p-values must be in [0, 1]")
        if method == "none":
            return vals
        m = len(vals)
        if method == "bonferroni":
            return [min(1.0, p * m) for p in vals]
        if method == "benjamini_hochberg":
            indexed = sorted(enumerate(vals), key=lambda kv: kv[1])
            adjusted = [0.0] * m
            running_min = 1.0
            for rank in range(m, 0, -1):
                orig_idx, p = indexed[rank - 1]
                bh_val = min(running_min, p * m / rank)
                running_min = bh_val
                adjusted[orig_idx] = min(1.0, bh_val)
            return adjusted
        raise ValueError(f"Unsupported multiple comparison adjustment method: {method!r}")

    @staticmethod
    def sequential_alpha_spending(
        information_fraction: float,
        alpha: float = 0.05,
        method: AlphaSpendingKind = "obrien_fleming",
    ) -> float:
        """Compute Lan-DeMets cumulative alpha spent at ``information_fraction`` in ``(0, 1]``."""
        _validate_alpha(alpha)
        if not (0.0 < information_fraction <= 1.0):
            raise ValueError(f"information_fraction must be in (0, 1], got {information_fraction}")
        t = float(information_fraction)
        if method == "obrien_fleming":
            z_a = float(norm.ppf(1.0 - alpha / 2.0))
            return float(min(alpha, 2.0 * (1.0 - norm.cdf(z_a / math.sqrt(t)))))
        if method == "pocock":
            return float(min(alpha, alpha * math.log(1.0 + (math.e - 1.0) * t)))
        raise ValueError(f"Unsupported alpha spending method: {method!r}")

    # ------------------------------------------------------------------
    # Bayesian tests
    # ------------------------------------------------------------------

    def bayesian_ab_test_proportions(
        self,
        conversions_treatment: int,
        total_treatment: int,
        conversions_control: int,
        total_control: int,
        prior_alpha: float = 1.0,
        prior_beta: float = 1.0,
        *,
        credible_level: float = 0.95,
        prior_preset: PriorPresetKind | None = None,
        n_samples: int = 25_000,
        seed: int = 42,
    ) -> BayesianTestResult:
        """Bayesian Beta-Binomial A/B test with credible interval and posterior predictive check."""
        if total_treatment < 1 or total_control < 1:
            raise ValueError("total_treatment and total_control must both be >= 1")
        if not (0 <= conversions_treatment <= total_treatment):
            raise ValueError("conversions_treatment must be in [0, total_treatment]")
        if not (0 <= conversions_control <= total_control):
            raise ValueError("conversions_control must be in [0, total_control]")
        if not (0.5 < credible_level < 1.0):
            raise ValueError(f"credible_level must be in (0.5, 1.0), got {credible_level}")

        if prior_preset is not None:
            if prior_preset not in _PRIOR_PRESETS:
                raise ValueError(f"Unknown prior_preset: {prior_preset!r}")
            prior_alpha, prior_beta = _PRIOR_PRESETS[prior_preset]
        if prior_alpha <= 0.0 or prior_beta <= 0.0:
            raise ValueError("prior_alpha and prior_beta must be strictly positive")

        post_a_t = prior_alpha + conversions_treatment
        post_b_t = prior_beta + (total_treatment - conversions_treatment)
        post_a_c = prior_alpha + conversions_control
        post_b_c = prior_beta + (total_control - conversions_control)

        mean_t = post_a_t / (post_a_t + post_b_t)
        mean_c = post_a_c / (post_a_c + post_b_c)

        rng = np.random.default_rng(seed)
        draws_t = rng.beta(post_a_t, post_b_t, size=n_samples)
        draws_c = rng.beta(post_a_c, post_b_c, size=n_samples)
        diff_draws = draws_t - draws_c

        tail = (1.0 - credible_level) / 2.0
        ci_low, ci_high = (
            float(np.quantile(diff_draws, tail)),
            float(np.quantile(diff_draws, 1.0 - tail)),
        )
        prob_better = float(np.mean(draws_t > draws_c))
        expected_lift = float(np.mean(diff_draws))

        # Posterior predictive check: compare replicated conversion rate diff vs observed diff
        rep_t = rng.binomial(total_treatment, draws_t[:2000]) / total_treatment
        rep_c = rng.binomial(total_control, draws_c[:2000]) / total_control
        obs_diff = (conversions_treatment / total_treatment) - (conversions_control / total_control)
        ppc_p = float(np.mean((rep_t - rep_c) >= obs_diff))

        summary = (
            f"Bayesian Beta-Binomial: {prob_better * 100:.1f}% probability treatment is better "
            f"than control (expected lift {expected_lift * 100:+.2f}pp, "
            f"{credible_level * 100:.0f}% CrI [{ci_low * 100:.2f}pp, {ci_high * 100:.2f}pp])."
        )
        return BayesianTestResult(
            test_type="bayesian_beta_binomial",
            posterior_mean_treatment=mean_t,
            posterior_mean_control=mean_c,
            credible_interval=(ci_low, ci_high),
            prob_treatment_better=prob_better,
            expected_lift=expected_lift,
            summary=summary,
            credible_level=credible_level,
            posterior_predictive_p_value=ppc_p,
        )

    def bayesian_t_test(
        self,
        treatment: Sequence[float],
        control: Sequence[float],
        *,
        credible_level: float = 0.95,
        prior_preset: PriorPresetKind = "uninformative",
        n_samples: int = 25_000,
        seed: int = 42,
    ) -> BayesianTestResult:
        """Conjugate Normal-Inverse-Gamma Bayesian two-sample test for continuous metrics."""
        if not (0.5 < credible_level < 1.0):
            raise ValueError(f"credible_level must be in (0.5, 1.0), got {credible_level}")
        if prior_preset not in _PRIOR_PRESETS:
            raise ValueError(f"Unknown prior_preset: {prior_preset!r}")

        warnings_list: list[str] = []
        t_arr = _clean_numeric_array(treatment, "treatment", self.nan_policy, warnings_list)
        c_arr = _clean_numeric_array(control, "control", self.nan_policy, warnings_list)

        # Weakly-informative / uninformative NIG hyperparameters centered at pooled grand mean
        pooled = np.concatenate([t_arr, c_arr])
        mu0 = float(np.mean(pooled))
        kappa0 = (
            0.01
            if prior_preset == "uninformative"
            else (0.5 if prior_preset == "weakly_informative" else 2.0)
        )
        alpha0 = 0.5 if prior_preset == "uninformative" else 2.0
        pooled_var = max(1e-6, float(np.var(pooled, ddof=1)))
        beta0 = alpha0 * pooled_var

        def _posterior_draws(
            arr: np.ndarray[Any, np.dtype[np.float64]],
            rng: np.random.Generator,
        ) -> tuple[float, np.ndarray[Any, np.dtype[np.float64]]]:
            n = float(len(arr))
            x_bar = float(np.mean(arr))
            ss = float(np.sum((arr - x_bar) ** 2))
            kappa_n = kappa0 + n
            mu_n = (kappa0 * mu0 + n * x_bar) / kappa_n
            alpha_n = alpha0 + n / 2.0
            beta_n = beta0 + 0.5 * ss + (kappa0 * n * (x_bar - mu0) ** 2) / (2.0 * kappa_n)
            df = 2.0 * alpha_n
            scale = math.sqrt(max(1e-12, beta_n / (alpha_n * kappa_n)))
            draws = mu_n + scale * student_t.rvs(df, size=n_samples, random_state=rng)
            return mu_n, np.asarray(draws, dtype=np.float64)

        rng = np.random.default_rng(seed)
        mean_t, draws_t = _posterior_draws(t_arr, rng)
        mean_c, draws_c = _posterior_draws(c_arr, rng)
        diff_draws = draws_t - draws_c

        tail = (1.0 - credible_level) / 2.0
        ci_low, ci_high = (
            float(np.quantile(diff_draws, tail)),
            float(np.quantile(diff_draws, 1.0 - tail)),
        )
        prob_better = float(np.mean(draws_t > draws_c))
        expected_lift = float(np.mean(diff_draws))
        summary = (
            f"Bayesian t-test: {prob_better * 100:.1f}% probability treatment is better than "
            f"control (expected diff {expected_lift:+.4g}, "
            f"{credible_level * 100:.0f}% CrI [{ci_low:.4g}, {ci_high:.4g}])."
        )
        return BayesianTestResult(
            test_type="bayesian_t_test",
            posterior_mean_treatment=mean_t,
            posterior_mean_control=mean_c,
            credible_interval=(ci_low, ci_high),
            prob_treatment_better=prob_better,
            expected_lift=expected_lift,
            summary=summary,
            credible_level=credible_level,
            warnings=warnings_list,
        )

    # ------------------------------------------------------------------
    # Async-compatible wrappers
    # ------------------------------------------------------------------

    async def welch_t_test_async(
        self,
        treatment: Sequence[float],
        control: Sequence[float],
        alpha: float = 0.05,
    ) -> TestResult:
        """Execute welch t test async for ``StatisticalTests``.

        Args:
            treatment: Input value for treatment.
            control: Input value for control.
            alpha: Input value for alpha.

        Returns:
            TestResult: Computed result of ``welch_t_test_async``.
        """
        return await asyncio.to_thread(self.welch_t_test, treatment, control, alpha)

    async def z_test_proportions_async(
        self,
        conversions_treatment: int,
        total_treatment: int,
        conversions_control: int,
        total_control: int,
        alpha: float = 0.05,
        *,
        continuity_correction: bool = False,
    ) -> TestResult:
        """Execute z test proportions async for ``StatisticalTests``.

        Args:
            conversions_treatment: Input value for conversions treatment.
            total_treatment: Input value for total treatment.
            conversions_control: Input value for conversions control.
            total_control: Input value for total control.
            alpha: Input value for alpha.
            continuity_correction: Input value for continuity correction.

        Returns:
            TestResult: Computed result of ``z_test_proportions_async``.
        """
        return await asyncio.to_thread(
            self.z_test_proportions,
            conversions_treatment,
            total_treatment,
            conversions_control,
            total_control,
            alpha,
            continuity_correction=continuity_correction,
        )

    async def chi_square_test_async(
        self,
        observed_treatment: Sequence[int],
        observed_control: Sequence[int],
        alpha: float = 0.05,
    ) -> TestResult:
        """Execute chi square test async for ``StatisticalTests``.

        Args:
            observed_treatment: Input value for observed treatment.
            observed_control: Input value for observed control.
            alpha: Input value for alpha.

        Returns:
            TestResult: Computed result of ``chi_square_test_async``.
        """
        return await asyncio.to_thread(
            self.chi_square_test,
            observed_treatment,
            observed_control,
            alpha,
        )

    async def bayesian_ab_test_proportions_async(
        self,
        conversions_treatment: int,
        total_treatment: int,
        conversions_control: int,
        total_control: int,
        prior_alpha: float = 1.0,
        prior_beta: float = 1.0,
        *,
        credible_level: float = 0.95,
        prior_preset: PriorPresetKind | None = None,
        n_samples: int = 25_000,
        seed: int = 42,
    ) -> BayesianTestResult:
        """Execute bayesian ab test proportions async for ``StatisticalTests``.

        Args:
            conversions_treatment: Input value for conversions treatment.
            total_treatment: Input value for total treatment.
            conversions_control: Input value for conversions control.
            total_control: Input value for total control.
            prior_alpha: Input value for prior alpha.
            prior_beta: Input value for prior beta.
            credible_level: Input value for credible level.
            prior_preset: Input value for prior preset.
            n_samples: Input value for n samples.
            seed: Input value for seed.

        Returns:
            BayesianTestResult: Computed result of ``bayesian_ab_test_proportions_async``.
        """
        return await asyncio.to_thread(
            self.bayesian_ab_test_proportions,
            conversions_treatment,
            total_treatment,
            conversions_control,
            total_control,
            prior_alpha,
            prior_beta,
            credible_level=credible_level,
            prior_preset=prior_preset,
            n_samples=n_samples,
            seed=seed,
        )

    async def bayesian_t_test_async(
        self,
        treatment: Sequence[float],
        control: Sequence[float],
        *,
        credible_level: float = 0.95,
        prior_preset: PriorPresetKind = "uninformative",
        n_samples: int = 25_000,
        seed: int = 42,
    ) -> BayesianTestResult:
        """Execute bayesian t test async for ``StatisticalTests``.

        Args:
            treatment: Input value for treatment.
            control: Input value for control.
            credible_level: Input value for credible level.
            prior_preset: Input value for prior preset.
            n_samples: Input value for n samples.
            seed: Input value for seed.

        Returns:
            BayesianTestResult: Computed result of ``bayesian_t_test_async``.
        """
        return await asyncio.to_thread(
            self.bayesian_t_test,
            treatment,
            control,
            credible_level=credible_level,
            prior_preset=prior_preset,
            n_samples=n_samples,
            seed=seed,
        )


__all__ = [
    "AdjustmentKind",
    "AlphaSpendingKind",
    "BayesianTestResult",
    "NanPolicyKind",
    "PriorPresetKind",
    "StatisticalTests",
    "TestResult",
]
