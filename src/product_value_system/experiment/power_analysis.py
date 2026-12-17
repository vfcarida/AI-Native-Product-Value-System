"""
Statistical power analysis and sample size calculators for A/B experiments (EVO-016 & W6-02).

Preserves the full EVO-016 :class:`PowerAnalyzer` static API while adding the W6-02
:class:`PowerAnalysis` engine backed by exact ``scipy.stats`` non-central ``t``,
two-proportion ``z`` (Cohen's ``h`` / proportion lift), and non-central chi-square
distributions matching R's ``pwr`` package (``pwr.t.test``, ``pwr.2p.test``,
``pwr.chisq.test``) without requiring ``statsmodels`` at runtime.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from typing import Literal

from scipy.optimize import brentq
from scipy.stats import chi2, nct, ncx2, norm

from product_value_system.experiment.models import ExperimentHypothesis

logger = logging.getLogger(__name__)

TestKind = Literal["t_test", "paired_t_test", "z_test_proportions", "chi_square"]
AlternativeKind = Literal["two_sided", "greater", "less"]

_MAX_FEASIBLE_SAMPLE_SIZE = 1_000_000_000


def cohen_h(p1: float, p2: float) -> float:
    """Compute Cohen's ``h`` effect size between two proportions in ``(0, 1)``."""
    if not (0.0 <= p1 <= 1.0 and 0.0 <= p2 <= 1.0):
        raise ValueError(f"Proportions must be in [0, 1], got p1={p1}, p2={p2}")
    return abs(2.0 * math.asin(math.sqrt(p2)) - 2.0 * math.asin(math.sqrt(p1)))


def interpret_effect_size(effect_size: float, test_type: TestKind) -> str:
    """Return Cohen (1988) magnitude label (small/medium/large) for the given test type."""
    val = abs(effect_size)
    if test_type == "chi_square":
        if val < 0.20:
            return "small effect (Cohen's w ~ 0.10)"
        if val < 0.40:
            return "medium effect (Cohen's w ~ 0.30)"
        return "large effect (Cohen's w >= 0.50)"
    if test_type == "z_test_proportions":
        if val < 0.35:
            return "small effect (Cohen's h ~ 0.20)"
        if val < 0.65:
            return "medium effect (Cohen's h ~ 0.50)"
        return "large effect (Cohen's h >= 0.80)"
    if val < 0.35:
        return "small effect (Cohen's d ~ 0.20)"
    if val < 0.65:
        return "medium effect (Cohen's d ~ 0.50)"
    return "large effect (Cohen's d >= 0.80)"


@dataclass
class PowerAnalysisResult:
    """Structured outcome from a power, sample-size, or detectable-effect calculation."""

    sample_size_per_group: int
    effect_size: float
    alpha: float
    power: float
    test_type: str
    interpretation: str
    alternative: str = "two_sided"
    total_sample_size: int = 0
    exact_n: float = 0.0
    warnings: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.total_sample_size <= 0:
            if self.test_type == "paired_t_test":
                self.total_sample_size = self.sample_size_per_group
            else:
                self.total_sample_size = self.sample_size_per_group * 2


def _validate_alpha_power(alpha: float, power: float | None = None) -> None:
    if not (0.0 < alpha < 1.0):
        raise ValueError(f"alpha must be strictly in (0, 1), got {alpha}")
    if power is not None and not (0.0 < power < 1.0):
        raise ValueError(f"power must be strictly in (0, 1), got {power}")


def _validate_effect_size(effect_size: float) -> None:
    if not math.isfinite(effect_size) or effect_size <= 0.0:
        raise ValueError(
            f"effect_size must be a positive finite number (got {effect_size}). "
            "Cohen's guidelines: small=0.20, medium=0.50, large=0.80 (t-test/h); "
            "small=0.10, medium=0.30, large=0.50 (chi-square w)."
        )


def _ttest_power(
    n: float,
    d: float,
    alpha: float,
    alternative: AlternativeKind,
    *,
    paired: bool = False,
) -> float:
    """Exact non-central t power matching R ``pwr::pwr.t.test`` (normal asymptote at huge df)."""
    df = (n - 1.0) if paired else (2.0 * n - 2.0)
    if df <= 0.0:
        return 0.0
    ncp = d * math.sqrt(n) if paired else d * math.sqrt(n / 2.0)
    if df >= 5000.0 or ncp > 35.0:
        if alternative == "two_sided":
            z_crit = float(norm.ppf(1.0 - alpha / 2.0))
            return float(norm.sf(z_crit - ncp) + norm.cdf(-z_crit - ncp))
        z_crit = float(norm.ppf(1.0 - alpha))
        return float(norm.sf(z_crit - ncp))
    if alternative == "two_sided":
        t_crit = float(nct.ppf(1.0 - alpha / 2.0, df, 0.0))
        right = float(nct.sf(t_crit, df, ncp))
        left = float(nct.cdf(-t_crit, df, ncp))
        if not math.isfinite(left):
            left = float(norm.cdf(-t_crit - ncp))
        val = (right if math.isfinite(right) else float(norm.sf(t_crit - ncp))) + left
    else:
        t_crit = float(nct.ppf(1.0 - alpha, df, 0.0))
        right = float(nct.sf(t_crit, df, ncp))
        val = right if math.isfinite(right) else float(norm.sf(t_crit - ncp))
    return max(0.0, min(1.0, val))


def _proportion_z_power(
    n: float,
    h: float,
    alpha: float,
    alternative: AlternativeKind,
) -> float:
    """Exact two-proportion power matching R ``pwr::pwr.2p.test`` using Cohen's ``h``."""
    delta = h * math.sqrt(n / 2.0)
    if alternative == "two_sided":
        z_crit = float(norm.ppf(1.0 - alpha / 2.0))
        return float(norm.sf(z_crit - delta) + norm.cdf(-z_crit - delta))
    z_crit = float(norm.ppf(1.0 - alpha))
    return float(norm.sf(z_crit - delta))


def _chisq_power(total_n: float, w: float, alpha: float, df: int) -> float:
    """Exact non-central chi-square power matching R ``pwr::pwr.chisq.test``."""
    if total_n <= 0.0:
        return 0.0
    crit = float(chi2.ppf(1.0 - alpha, df))
    ncp = total_n * (w**2)
    return float(ncx2.sf(crit, df, ncp))


class PowerAnalysis:
    """
    Comprehensive frequentist power analysis engine (W6-02).

    Supports:

    - Independent two-sample t-test (``t_test``)
    - Paired t-test (``paired_t_test``)
    - Two-proportion z-test (``z_test_proportions`` — accepts Cohen's ``h`` or
      absolute proportion lift when ``baseline_rate`` is specified)
    - Chi-square goodness-of-fit / independence test (``chi_square``)
    """

    def calculate_sample_size(
        self,
        effect_size: float,
        alpha: float = 0.05,
        power: float = 0.80,
        test_type: TestKind = "t_test",
        alternative: AlternativeKind = "two_sided",
        *,
        baseline_rate: float | None = None,
        df: int = 1,
    ) -> PowerAnalysisResult:
        """Calculate required sample size per group for the desired power and alpha."""
        _validate_effect_size(effect_size)
        _validate_alpha_power(alpha, power)
        if df < 1:
            raise ValueError(f"df must be >= 1, got {df}")

        warnings_list: list[str] = []
        eff = float(effect_size)
        if test_type == "z_test_proportions" and baseline_rate is not None:
            p2 = baseline_rate + eff
            if not (0.0 < baseline_rate < 1.0) or not (0.0 < p2 < 1.0):
                raise ValueError(
                    f"baseline_rate ({baseline_rate}) and baseline_rate + effect_size ({p2}) "
                    "must lie strictly inside (0, 1)"
                )
            eff = cohen_h(baseline_rate, p2)

        if test_type in ("t_test", "paired_t_test"):
            paired = test_type == "paired_t_test"
            z_a = float(norm.ppf(1.0 - (alpha / 2.0 if alternative == "two_sided" else alpha)))
            z_b = float(norm.ppf(power))
            init = ((1.0 if paired else 2.0) * ((z_a + z_b) / eff) ** 2) + 2.0
            lo = max(2.0, init * 0.75)
            hi = max(lo + 4.0, init * 1.35)
            while lo > 2.0 and _ttest_power(lo, eff, alpha, alternative, paired=paired) > power:
                lo = max(2.0, lo * 0.5)
            while _ttest_power(hi, eff, alpha, alternative, paired=paired) < power:
                hi *= 2.0
                if hi > _MAX_FEASIBLE_SAMPLE_SIZE * 10:
                    break
            if _ttest_power(lo, eff, alpha, alternative, paired=paired) >= power:
                exact_n = lo
            elif _ttest_power(hi, eff, alpha, alternative, paired=paired) < power:
                exact_n = hi
            else:
                exact_n = float(
                    brentq(
                        lambda x: _ttest_power(x, eff, alpha, alternative, paired=paired) - power,
                        lo,
                        hi,
                        xtol=1e-5,
                        rtol=1e-6,
                    )
                )
            n_per_group = max(2, int(math.ceil(exact_n)))
            total_n = n_per_group if paired else n_per_group * 2
        elif test_type == "z_test_proportions":
            z_a = float(norm.ppf(1.0 - (alpha / 2.0 if alternative == "two_sided" else alpha)))
            z_b = float(norm.ppf(power))
            init = 2.0 * ((z_a + z_b) / eff) ** 2
            lo = 1.0
            hi = max(10.0, init * 4.0)
            while _proportion_z_power(hi, eff, alpha, alternative) < power:
                hi *= 2.0
                if hi > _MAX_FEASIBLE_SAMPLE_SIZE * 10:
                    break
            if _proportion_z_power(lo, eff, alpha, alternative) >= power:
                exact_n = lo
            elif _proportion_z_power(hi, eff, alpha, alternative) < power:
                exact_n = hi
            else:
                exact_n = float(
                    brentq(
                        lambda x: _proportion_z_power(x, eff, alpha, alternative) - power,
                        lo,
                        hi,
                        xtol=1e-7,
                        rtol=1e-9,
                    )
                )
            n_per_group = max(2, int(math.ceil(exact_n)))
            total_n = n_per_group * 2
        elif test_type == "chi_square":
            lo = 1.0
            hi = max(20.0, (20.0 / (eff**2)) * math.sqrt(df))
            while _chisq_power(hi, eff, alpha, df) < power:
                hi *= 2.0
                if hi > _MAX_FEASIBLE_SAMPLE_SIZE * 10:
                    break
            if _chisq_power(lo, eff, alpha, df) >= power:
                exact_total = lo
            elif _chisq_power(hi, eff, alpha, df) < power:
                exact_total = hi
            else:
                exact_total = float(
                    brentq(
                        lambda x: _chisq_power(x, eff, alpha, df) - power,
                        lo,
                        hi,
                        xtol=1e-7,
                        rtol=1e-9,
                    )
                )
            exact_n = exact_total
            total_n = max(2, int(math.ceil(exact_total)))
            n_per_group = max(1, int(math.ceil(total_n / 2.0)))
        else:
            raise ValueError(f"Unsupported test_type: {test_type!r}")

        if n_per_group > _MAX_FEASIBLE_SAMPLE_SIZE or total_n > _MAX_FEASIBLE_SAMPLE_SIZE:
            msg = (
                f"Required sample size ({total_n:,}) exceeds 1 billion — effect size "
                f"{effect_size} is likely too small to detect feasibly in practice."
            )
            warnings_list.append(msg)
            logger.warning("experiment.power.infeasible_sample_size %s", msg)

        label = interpret_effect_size(eff, test_type)
        interp = (
            f"Need {n_per_group:,} samples per group ({total_n:,} total) to detect a {label} "
            f"(effect={effect_size:.4g}) using {test_type} at alpha={alpha:.3g} "
            f"with {power * 100:.0f}% power ({alternative})."
        )
        return PowerAnalysisResult(
            sample_size_per_group=n_per_group,
            effect_size=effect_size,
            alpha=alpha,
            power=power,
            test_type=test_type,
            interpretation=interp,
            alternative=alternative,
            total_sample_size=total_n,
            exact_n=exact_n,
            warnings=warnings_list,
        )

    def calculate_detectable_effect(
        self,
        sample_size_per_group: int,
        alpha: float = 0.05,
        power: float = 0.80,
        test_type: TestKind = "t_test",
        alternative: AlternativeKind = "two_sided",
        *,
        df: int = 1,
    ) -> PowerAnalysisResult:
        """Calculate the minimum detectable effect size (MDE) for a fixed sample size."""
        if sample_size_per_group < 2:
            raise ValueError(f"sample_size_per_group must be >= 2, got {sample_size_per_group}")
        _validate_alpha_power(alpha, power)
        if df < 1:
            raise ValueError(f"df must be >= 1, got {df}")

        n = float(sample_size_per_group)
        lo = 1e-6
        hi = 0.5

        def _eval_power(e: float) -> float:
            if test_type in ("t_test", "paired_t_test"):
                return _ttest_power(n, e, alpha, alternative, paired=(test_type == "paired_t_test"))
            if test_type == "z_test_proportions":
                return _proportion_z_power(n, e, alpha, alternative)
            if test_type == "chi_square":
                return _chisq_power(2.0 * n, e, alpha, df)
            raise ValueError(f"Unsupported test_type: {test_type!r}")

        while _eval_power(hi) < power and hi < 1e4:
            hi *= 2.0

        mde = float(brentq(lambda e: _eval_power(e) - power, lo, hi, xtol=1e-8, rtol=1e-9))
        label = interpret_effect_size(mde, test_type)
        total_n = (
            sample_size_per_group if test_type == "paired_t_test" else sample_size_per_group * 2
        )
        interp = (
            f"With {sample_size_per_group:,} samples per group, minimum detectable effect is "
            f"{mde:.4f} ({label}) for {test_type} at alpha={alpha:.3g}, power={power * 100:.0f}%."
        )
        return PowerAnalysisResult(
            sample_size_per_group=sample_size_per_group,
            effect_size=round(mde, 6),
            alpha=alpha,
            power=power,
            test_type=test_type,
            interpretation=interp,
            alternative=alternative,
            total_sample_size=total_n,
            exact_n=n,
        )

    def calculate_power(
        self,
        sample_size_per_group: int,
        effect_size: float,
        alpha: float = 0.05,
        test_type: TestKind = "t_test",
        alternative: AlternativeKind = "two_sided",
        *,
        baseline_rate: float | None = None,
        df: int = 1,
    ) -> PowerAnalysisResult:
        """Calculate achieved statistical power (1 - beta) for a given sample size and effect."""
        if sample_size_per_group < 2:
            raise ValueError(f"sample_size_per_group must be >= 2, got {sample_size_per_group}")
        _validate_effect_size(effect_size)
        _validate_alpha_power(alpha)
        if df < 1:
            raise ValueError(f"df must be >= 1, got {df}")

        eff = float(effect_size)
        if test_type == "z_test_proportions" and baseline_rate is not None:
            p2 = baseline_rate + eff
            if not (0.0 < baseline_rate < 1.0) or not (0.0 < p2 < 1.0):
                raise ValueError("baseline_rate and baseline_rate + effect_size must be in (0, 1)")
            eff = cohen_h(baseline_rate, p2)

        n = float(sample_size_per_group)
        if test_type in ("t_test", "paired_t_test"):
            achieved = _ttest_power(
                n, eff, alpha, alternative, paired=(test_type == "paired_t_test")
            )
        elif test_type == "z_test_proportions":
            achieved = _proportion_z_power(n, eff, alpha, alternative)
        elif test_type == "chi_square":
            achieved = _chisq_power(2.0 * n, eff, alpha, df)
        else:
            raise ValueError(f"Unsupported test_type: {test_type!r}")

        achieved = max(0.0, min(1.0, achieved))
        label = interpret_effect_size(eff, test_type)
        total_n = (
            sample_size_per_group if test_type == "paired_t_test" else sample_size_per_group * 2
        )
        interp = (
            f"Achieved power is {achieved * 100:.1f}% with {sample_size_per_group:,} samples "
            f"per group to detect a {label} (effect={effect_size:.4g}) using {test_type} "
            f"at alpha={alpha:.3g}."
        )
        return PowerAnalysisResult(
            sample_size_per_group=sample_size_per_group,
            effect_size=effect_size,
            alpha=alpha,
            power=round(achieved, 6),
            test_type=test_type,
            interpretation=interp,
            alternative=alternative,
            total_sample_size=total_n,
            exact_n=n,
        )


# ---------------------------------------------------------------------------
# Legacy EVO-016 PowerAnalyzer preserved 100% verbatim for compatibility
# ---------------------------------------------------------------------------


class PowerAnalyzer:
    """
    Computes required per-variant sample sizes and experiment durations
    using standard Cohen (1988) / Kohavi et al. (2020) power formulas (EVO-016).
    """

    @staticmethod
    def compute_ttest_sample_size(
        baseline_value: float,
        minimum_detectable_effect: float,
        *,
        confidence_level: float = 0.95,
        statistical_power: float = 0.80,
        std_dev: float | None = None,
    ) -> int:
        """Compute required sample size per variant for a two-sample t-test."""
        if minimum_detectable_effect <= 0.0:
            raise ValueError("minimum_detectable_effect must be positive")
        if not 0.5 < confidence_level < 1.0:
            raise ValueError("confidence_level must be in (0.5, 1.0)")
        if not 0.5 < statistical_power < 1.0:
            raise ValueError("statistical_power must be in (0.5, 1.0)")

        z_alpha = float(norm.ppf(1.0 - (1.0 - confidence_level) / 2.0))
        z_beta = float(norm.ppf(statistical_power))

        base_scale = abs(baseline_value) if abs(baseline_value) > 1e-9 else 1.0
        sigma = float(std_dev) if std_dev is not None else base_scale * 0.1
        delta = minimum_detectable_effect * base_scale

        if sigma <= 0.0 or delta <= 0.0:
            raise ValueError("Standard deviation and absolute effect size must be positive")

        n = 2.0 * ((z_alpha + z_beta) ** 2) * (sigma**2) / (delta**2)
        return max(2, int(math.ceil(n)))

    @staticmethod
    def compute_proportion_sample_size(
        baseline_rate: float,
        minimum_detectable_effect: float,
        *,
        confidence_level: float = 0.95,
        statistical_power: float = 0.80,
    ) -> int:
        """Compute required sample size per variant for a two-proportion chi-square / z-test."""
        if not 0.0 < baseline_rate < 1.0:
            raise ValueError(f"baseline_rate must be in (0, 1), got {baseline_rate}")
        if minimum_detectable_effect <= 0.0:
            raise ValueError("minimum_detectable_effect must be positive")

        p1 = baseline_rate
        p2 = min(0.9999, max(0.0001, p1 * (1.0 + minimum_detectable_effect)))
        delta = abs(p2 - p1)
        if delta <= 1e-9:
            raise ValueError("Effective difference between proportions must be non-zero")

        z_alpha = float(norm.ppf(1.0 - (1.0 - confidence_level) / 2.0))
        z_beta = float(norm.ppf(statistical_power))
        p_pooled = (p1 + p2) / 2.0

        numerator = (
            z_alpha * math.sqrt(2.0 * p_pooled * (1.0 - p_pooled))
            + z_beta * math.sqrt(p1 * (1.0 - p1) + p2 * (1.0 - p2))
        ) ** 2
        n = numerator / (delta**2)
        return max(2, int(math.ceil(n)))

    @classmethod
    def compute_sample_size(
        cls,
        hypothesis: ExperimentHypothesis,
        *,
        std_dev: float | None = None,
    ) -> int:
        """Dispatch sample size calculation based on ``hypothesis.metric_type``."""
        if hypothesis.metric_type == "proportion" and 0.0 < hypothesis.baseline_value < 1.0:
            return cls.compute_proportion_sample_size(
                baseline_rate=hypothesis.baseline_value,
                minimum_detectable_effect=hypothesis.minimum_detectable_effect,
                confidence_level=hypothesis.confidence_level,
                statistical_power=hypothesis.statistical_power,
            )
        return cls.compute_ttest_sample_size(
            baseline_value=hypothesis.baseline_value,
            minimum_detectable_effect=hypothesis.minimum_detectable_effect,
            confidence_level=hypothesis.confidence_level,
            statistical_power=hypothesis.statistical_power,
            std_dev=std_dev,
        )

    @staticmethod
    def estimate_duration_days(
        sample_size_per_variant: int,
        *,
        daily_traffic: int = 1000,
        treatment_allocation: float = 0.5,
        min_days: int = 7,
        max_days: int = 30,
    ) -> int:
        """Estimate required experiment duration in days, clamped to ``[min_days, max_days]``."""
        clamped_alloc = max(0.01, min(0.99, treatment_allocation))
        effective_daily = max(1.0, float(daily_traffic) * clamped_alloc)
        raw_days = int(math.ceil(sample_size_per_variant / effective_daily))
        return max(min_days, min(max_days, raw_days))


__all__ = [
    "AlternativeKind",
    "PowerAnalysis",
    "PowerAnalysisResult",
    "PowerAnalyzer",
    "TestKind",
    "cohen_h",
    "interpret_effect_size",
]
