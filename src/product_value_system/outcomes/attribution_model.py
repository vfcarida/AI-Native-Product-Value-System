"""
Causal Attribution Engine for AI Product Recommendations (W7-03 / CAP-003).

Implements four statistically rigorous quasi-experimental estimators:
- Propensity Score Matching (PSM) with nearest-neighbor matching and seeded bootstrap CI
- Difference-in-Differences (DiD) with 4-cell Welch / OLS standard error and exact t-test
- Regression Discontinuity Design (RDD) via local linear interaction regression at cutoff
- Interrupted Time Series (ITS) via segmented OLS regression (level + slope contrast)

References:
- Pearl, Glymour, Jewell (2016), "Causal Inference in Statistics: A Primer"
- Angrist & Pischke (2009), "Mostly Harmless Econometrics"
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats
from sklearn.linear_model import LogisticRegression
from sklearn.neighbors import NearestNeighbors
from sklearn.preprocessing import StandardScaler

logger = logging.getLogger(__name__)

_METHOD_ALIASES: dict[str, str] = {
    "auto": "auto",
    "psm": "psm",
    "propensity_score_matching": "psm",
    "did": "did",
    "difference_in_differences": "did",
    "rdd": "rdd",
    "regression_discontinuity": "rdd",
    "its": "its",
    "interrupted_time_series": "its",
}

_DEFAULT_COVARIATES: tuple[str, ...] = (
    "company_size",
    "industry",
    "prior_success_rate",
    "team_experience",
    "product_complexity",
)

_RESERVED_COLUMNS: frozenset[str] = frozenset(
    {
        "recommendation_id",
        "used_ai_recommendation",
        "outcome_value",
        "outcome_type",
        "period",
        "date",
        "intervention_date",
        "assignment_score",
        "cutoff_threshold",
        "propensity_score",
    }
)


class AttributionMethod(Enum):
    """Supported causal inference attribution methods."""

    AUTO = "auto"
    PSM = "propensity_score_matching"
    DID = "difference_in_differences"
    RDD = "regression_discontinuity"
    ITS = "interrupted_time_series"


@dataclass
class AttributionResult:
    """Result of a causal attribution analysis linking an AI recommendation to an outcome."""

    recommendation_id: str
    outcome_type: str
    treatment_effect: float
    confidence_interval: tuple[float, float]
    p_value: float
    attribution_confidence: float
    attribution_method: str
    baseline_outcome: float
    actual_outcome: float
    counterfactual_outcome: float
    measurement_date: datetime
    sample_size: int
    notes: str
    standard_error: float = 0.0
    balance_score: float = 1.0
    diagnostics: dict[str, float] = field(default_factory=dict)

    def is_statistically_significant(self, alpha: float = 0.05) -> bool:
        """Return True when the estimated effect is statistically significant at ``alpha``."""
        return self.p_value < alpha

    def to_dict(self) -> dict[str, Any]:
        """Serialize attribution result into JSON/DB-friendly dictionary."""
        return {
            "recommendation_id": self.recommendation_id,
            "outcome_type": self.outcome_type,
            "treatment_effect": self.treatment_effect,
            "ci_lower": self.confidence_interval[0],
            "ci_upper": self.confidence_interval[1],
            "p_value": self.p_value,
            "attribution_confidence": self.attribution_confidence,
            "attribution_method": self.attribution_method,
            "baseline_outcome": self.baseline_outcome,
            "actual_outcome": self.actual_outcome,
            "counterfactual_outcome": self.counterfactual_outcome,
            "measurement_date": self.measurement_date.isoformat(),
            "sample_size": self.sample_size,
            "standard_error": self.standard_error,
            "balance_score": self.balance_score,
            "notes": self.notes,
            "diagnostics": dict(self.diagnostics),
        }


def _ols_contrast(
    design: np.ndarray[Any, Any],
    target: np.ndarray[Any, Any],
    contrast: np.ndarray[Any, Any],
) -> tuple[np.ndarray[Any, Any], float, float, float, tuple[float, float]]:
    """
    Solve OLS ``target ~ design`` and compute exact linear contrast ``contrast @ beta``,
    standard error, two-sided t-test p-value, and 95% confidence interval.
    """
    n_obs, n_params = design.shape
    beta, _, _, _ = np.linalg.lstsq(design, target, rcond=None)
    residuals = target - design @ beta
    df = max(1, n_obs - n_params)
    sigma2 = float(np.sum(residuals**2) / df)
    xtx_inv = np.linalg.pinv(design.T @ design)
    var_est = float(max(0.0, sigma2 * float(contrast @ xtx_inv @ contrast)))
    se = float(np.sqrt(var_est))
    effect = float(contrast @ beta)

    if se <= 1e-12:
        p_value = 0.0 if abs(effect) > 1e-12 else 1.0
        ci = (effect, effect)
    else:
        t_stat = abs(effect) / se
        p_value = float(2.0 * stats.t.sf(t_stat, df=df))
        t_crit = float(stats.t.ppf(0.975, df=df))
        ci = (effect - t_crit * se, effect + t_crit * se)

    return beta, effect, se, float(np.clip(p_value, 0.0, 1.0)), ci


def _extract_outcome_type(df: pd.DataFrame) -> str:
    if "outcome_type" in df.columns and len(df) > 0:
        return str(df["outcome_type"].iloc[0])
    return "unspecified"


class CausalAttributionModel:
    """
    Causal attribution engine supporting PSM, DiD, RDD, ITS, and automatic method selection.
    """

    def __init__(
        self,
        *,
        random_seed: int = 42,
        n_bootstrap: int = 500,
        default_rdd_bandwidth: float = 10.0,
    ) -> None:
        self.random_seed = int(random_seed)
        self.n_bootstrap = max(50, int(n_bootstrap))
        self.default_rdd_bandwidth = float(default_rdd_bandwidth)
        self.historical_outcomes: list[AttributionResult] = []

    def compute_attribution(
        self,
        recommendation_id: str,
        outcome_data: pd.DataFrame,
        method: str | AttributionMethod = "auto",
        *,
        covariates: Sequence[str] | None = None,
        bandwidth: float | None = None,
    ) -> AttributionResult:
        """
        Estimate the causal effect of an AI recommendation on observed outcomes.

        Args:
            recommendation_id: Identifier of the AI recommendation being evaluated.
            outcome_data: Tabular dataset containing outcome values and design columns.
            method: One of ``auto``, ``psm``, ``did``, ``rdd``, ``its`` (or full enum names).
            covariates: Optional explicit covariate column names for PSM.
            bandwidth: Optional cutoff bandwidth override for RDD.
        """
        if outcome_data.empty or "outcome_value" not in outcome_data.columns:
            raise ValueError("outcome_data must be non-empty and contain 'outcome_value'")

        method_key = method.value if isinstance(method, AttributionMethod) else str(method).lower()
        canonical = _METHOD_ALIASES.get(method_key)
        if canonical is None:
            raise ValueError(f"Unknown attribution method: {method!r}")

        if canonical == "auto":
            canonical = self._select_best_method(outcome_data)

        logger.info("Computing causal attribution for %s via %s", recommendation_id, canonical)

        if canonical == "psm":
            result = self._propensity_score_matching(
                recommendation_id, outcome_data, covariates=covariates
            )
        elif canonical == "did":
            result = self._difference_in_differences(recommendation_id, outcome_data)
        elif canonical == "rdd":
            result = self._regression_discontinuity(
                recommendation_id, outcome_data, bandwidth=bandwidth
            )
        else:
            result = self._interrupted_time_series(recommendation_id, outcome_data)

        self.historical_outcomes.append(result)
        return result

    def _select_best_method(self, outcome_data: pd.DataFrame) -> str:
        """Automatically select the strongest valid identification strategy for ``outcome_data``."""
        has_discontinuity = (
            "assignment_score" in outcome_data.columns
            and "cutoff_threshold" in outcome_data.columns
        )
        has_control = (
            "used_ai_recommendation" in outcome_data.columns
            and bool((outcome_data["used_ai_recommendation"] == True).any())  # noqa: E712
            and bool((outcome_data["used_ai_recommendation"] == False).any())  # noqa: E712
        )
        has_pre_post = (
            "period" in outcome_data.columns
            and set(outcome_data["period"].astype(str).str.lower().unique()) >= {"pre", "post"}
        )
        has_time_series = (
            "date" in outcome_data.columns
            and "intervention_date" in outcome_data.columns
            and int(outcome_data["date"].nunique()) >= 6
        )

        if has_discontinuity:
            return "rdd"
        if has_control and (has_pre_post or has_time_series):
            return "did"
        if has_control:
            return "psm"
        if has_time_series:
            return "its"
        raise ValueError("Insufficient data for causal attribution")

    def _resolve_covariates(
        self,
        df: pd.DataFrame,
        covariates: Sequence[str] | None,
    ) -> list[str]:
        if covariates is not None:
            missing = [c for c in covariates if c not in df.columns]
            if missing:
                raise ValueError(f"Missing requested PSM covariate columns: {missing}")
            return list(covariates)
        defaults = [c for c in _DEFAULT_COVARIATES if c in df.columns]
        if defaults:
            return defaults
        return [c for c in df.columns if c not in _RESERVED_COLUMNS]

    def _propensity_score_matching(
        self,
        recommendation_id: str,
        outcome_data: pd.DataFrame,
        *,
        covariates: Sequence[str] | None = None,
    ) -> AttributionResult:
        if "used_ai_recommendation" not in outcome_data.columns:
            raise ValueError("PSM requires 'used_ai_recommendation' column")

        df = outcome_data.copy().reset_index(drop=True)
        treatment_mask = df["used_ai_recommendation"].astype(bool)
        if not treatment_mask.any() or treatment_mask.all():
            raise ValueError("Need both treatment and control groups for PSM")

        cov_cols = self._resolve_covariates(df, covariates)
        if cov_cols:
            cov_frame = pd.get_dummies(df[cov_cols], drop_first=True, dtype=float)
            cov_frame = cov_frame.fillna(cov_frame.median(numeric_only=True)).fillna(0.0)
            scaler = StandardScaler()
            x_scaled = scaler.fit_transform(cov_frame.to_numpy(dtype=float))
            prop_model = LogisticRegression(max_iter=1000, random_state=self.random_seed)
            prop_model.fit(x_scaled, treatment_mask.astype(int).to_numpy())
            propensity_scores = prop_model.predict_proba(x_scaled)[:, 1]
        else:
            propensity_scores = np.full(len(df), float(treatment_mask.mean()), dtype=float)

        df["propensity_score"] = propensity_scores
        treated = df[treatment_mask].reset_index(drop=True)
        control = df[~treatment_mask].reset_index(drop=True)

        treated_scores = treated["propensity_score"].to_numpy(dtype=float).reshape(-1, 1)
        control_scores = control["propensity_score"].to_numpy(dtype=float).reshape(-1, 1)

        treated_outcomes = treated["outcome_value"].to_numpy(dtype=float)
        n_treated = len(treated_outcomes)
        rng = np.random.default_rng(self.random_seed)

        if not cov_cols or float(np.std(control_scores)) < 1e-12:
            # Constant propensity (unconfounded / no covariates): compare full treated vs control
            control_outcomes = control["outcome_value"].to_numpy(dtype=float)
            n_control = len(control_outcomes)
            treatment_effect = float(np.mean(treated_outcomes) - np.mean(control_outcomes))
            var_t = float(np.var(treated_outcomes, ddof=1)) if n_treated > 1 else 0.0
            var_c = float(np.var(control_outcomes, ddof=1)) if n_control > 1 else 0.0
            se = float(np.sqrt((var_t / n_treated) + (var_c / n_control)))
            boot_t = rng.integers(0, n_treated, size=(self.n_bootstrap, n_treated))
            boot_c = rng.integers(0, n_control, size=(self.n_bootstrap, n_control))
            boot_effects = np.mean(treated_outcomes[boot_t], axis=1) - np.mean(
                control_outcomes[boot_c], axis=1
            )
            ci_lower = float(np.percentile(boot_effects, 2.5))
            ci_upper = float(np.percentile(boot_effects, 97.5))
            if se > 1e-12 and n_treated > 1 and n_control > 1:
                _, p_raw = stats.ttest_ind(treated_outcomes, control_outcomes, equal_var=False)
                p_value = float(np.clip(p_raw, 0.0, 1.0)) if np.isfinite(p_raw) else 1.0
            else:
                p_value = 0.0 if abs(treatment_effect) > 1e-12 else 1.0
            mean_dist = 0.0
            counterfactual_mean = float(np.mean(control_outcomes))
            matched_count = n_control
        else:
            nn = NearestNeighbors(n_neighbors=1, metric="euclidean")
            nn.fit(control_scores)
            distances, indices = nn.kneighbors(treated_scores)
            matched_control = control.iloc[indices.flatten()].reset_index(drop=True)
            matched_control_outcomes = matched_control["outcome_value"].to_numpy(dtype=float)
            diffs = treated_outcomes - matched_control_outcomes
            treatment_effect = float(np.mean(diffs))
            se = float(np.std(diffs, ddof=1) / np.sqrt(n_treated)) if n_treated > 1 else 0.0
            boot_indices = rng.integers(0, n_treated, size=(self.n_bootstrap, n_treated))
            boot_effects = np.mean(diffs[boot_indices], axis=1)
            ci_lower = float(np.percentile(boot_effects, 2.5))
            ci_upper = float(np.percentile(boot_effects, 97.5))
            if n_treated > 1 and float(np.std(diffs, ddof=1)) > 1e-12:
                _, p_raw = stats.ttest_rel(treated_outcomes, matched_control_outcomes)
                p_value = float(np.clip(p_raw, 0.0, 1.0)) if np.isfinite(p_raw) else 1.0
            else:
                p_value = 0.0 if abs(treatment_effect) > 1e-12 else 1.0
            mean_dist = float(np.mean(np.abs(distances)))
            counterfactual_mean = float(np.mean(matched_control_outcomes))
            matched_count = len(matched_control)

        balance_score = float(np.clip(1.0 - mean_dist, 0.0, 1.0))
        attribution_confidence = float(np.clip((1.0 - p_value) * balance_score, 0.0, 1.0))

        return AttributionResult(
            recommendation_id=recommendation_id,
            outcome_type=_extract_outcome_type(df),
            treatment_effect=treatment_effect,
            confidence_interval=(ci_lower, ci_upper),
            p_value=p_value,
            attribution_confidence=attribution_confidence,
            attribution_method=AttributionMethod.PSM.value,
            baseline_outcome=counterfactual_mean,
            actual_outcome=float(np.mean(treated_outcomes)),
            counterfactual_outcome=counterfactual_mean,
            measurement_date=datetime.now(UTC),
            sample_size=n_treated,
            standard_error=se,
            balance_score=balance_score,
            notes=(
                f"Matched {n_treated} treated units to {matched_count} control units "
                f"(mean propensity distance={mean_dist:.4f})"
            ),
            diagnostics={
                "mean_propensity_distance": mean_dist,
                "covariate_count": float(len(cov_cols)),
                "bootstrap_samples": float(self.n_bootstrap),
            },
        )

    def _difference_in_differences(
        self,
        recommendation_id: str,
        outcome_data: pd.DataFrame,
    ) -> AttributionResult:
        if "used_ai_recommendation" not in outcome_data.columns:
            raise ValueError("DiD requires 'used_ai_recommendation' column")

        df = outcome_data.copy()
        if "period" in df.columns:
            period_norm = df["period"].astype(str).str.lower()
            is_post = period_norm == "post"
            is_pre = period_norm == "pre"
        elif "date" in df.columns and "intervention_date" in df.columns:
            dates = pd.to_datetime(df["date"])
            cutoff_date = pd.to_datetime(df["intervention_date"].iloc[0])
            is_post = dates >= cutoff_date
            is_pre = dates < cutoff_date
        else:
            raise ValueError("DiD requires 'period' ('pre'/'post') or 'date' + 'intervention_date'")

        is_treated = df["used_ai_recommendation"].astype(bool)

        t_pre = df[is_treated & is_pre]["outcome_value"].to_numpy(dtype=float)
        t_post = df[is_treated & is_post]["outcome_value"].to_numpy(dtype=float)
        c_pre = df[(~is_treated) & is_pre]["outcome_value"].to_numpy(dtype=float)
        c_post = df[(~is_treated) & is_post]["outcome_value"].to_numpy(dtype=float)

        if min(len(t_pre), len(t_post), len(c_pre), len(c_post)) == 0:
            raise ValueError("DiD requires observations in all 4 treated/control x pre/post cells")

        mean_t_pre = float(np.mean(t_pre))
        mean_t_post = float(np.mean(t_post))
        mean_c_pre = float(np.mean(c_pre))
        mean_c_post = float(np.mean(c_post))

        treated_diff = mean_t_post - mean_t_pre
        control_diff = mean_c_post - mean_c_pre
        treatment_effect = treated_diff - control_diff

        def _cell_var(arr: np.ndarray[Any, Any]) -> float:
            return float(np.var(arr, ddof=1)) if len(arr) > 1 else 0.0

        var_sum = (
            _cell_var(t_post) / len(t_post)
            + _cell_var(t_pre) / len(t_pre)
            + _cell_var(c_post) / len(c_post)
            + _cell_var(c_pre) / len(c_pre)
        )
        se = float(np.sqrt(max(0.0, var_sum)))
        n_total = len(t_pre) + len(t_post) + len(c_pre) + len(c_post)
        df_resid = max(1, n_total - 4)

        if se <= 1e-12:
            p_value = 0.0 if abs(treatment_effect) > 1e-12 else 1.0
            ci_lower, ci_upper = treatment_effect, treatment_effect
        else:
            t_stat = abs(treatment_effect) / se
            p_value = float(np.clip(2.0 * stats.t.sf(t_stat, df=df_resid), 0.0, 1.0))
            t_crit = float(stats.t.ppf(0.975, df=df_resid))
            ci_lower = treatment_effect - t_crit * se
            ci_upper = treatment_effect + t_crit * se

        sample_factor = float(min(1.0, np.sqrt(min(len(t_post), len(c_post)) / 20.0)))
        attribution_confidence = float(
            np.clip((1.0 - p_value) * (0.85 + 0.15 * sample_factor), 0.0, 1.0)
        )
        counterfactual = mean_t_pre + control_diff

        return AttributionResult(
            recommendation_id=recommendation_id,
            outcome_type=_extract_outcome_type(df),
            treatment_effect=treatment_effect,
            confidence_interval=(ci_lower, ci_upper),
            p_value=p_value,
            attribution_confidence=attribution_confidence,
            attribution_method=AttributionMethod.DID.value,
            baseline_outcome=mean_t_pre,
            actual_outcome=mean_t_post,
            counterfactual_outcome=counterfactual,
            measurement_date=datetime.now(UTC),
            sample_size=len(t_post),
            standard_error=se,
            balance_score=1.0,
            notes=(
                f"DiD: Treated delta={treated_diff:.3f}, Control delta={control_diff:.3f}, "
                f"n_total={n_total}"
            ),
            diagnostics={
                "treated_delta": treated_diff,
                "control_delta": control_diff,
                "n_treated_post": float(len(t_post)),
                "n_control_post": float(len(c_post)),
            },
        )

    def _regression_discontinuity(
        self,
        recommendation_id: str,
        outcome_data: pd.DataFrame,
        *,
        bandwidth: float | None = None,
    ) -> AttributionResult:
        if (
            "assignment_score" not in outcome_data.columns
            or "cutoff_threshold" not in outcome_data.columns
        ):
            raise ValueError("RDD requires 'assignment_score' and 'cutoff_threshold' columns")

        df = outcome_data.copy()
        running_var = df["assignment_score"].to_numpy(dtype=float)
        cutoff = float(df["cutoff_threshold"].iloc[0])
        bw = float(bandwidth if bandwidth is not None else self.default_rdd_bandwidth)

        in_bw = np.abs(running_var - cutoff) <= bw
        below_mask = in_bw & (running_var < cutoff)
        above_mask = in_bw & (running_var >= cutoff)

        if int(np.sum(below_mask)) < 2 or int(np.sum(above_mask)) < 2:
            raise ValueError(
                f"Insufficient observations near cutoff={cutoff} within bandwidth={bw} for RDD"
            )

        local = df[in_bw].reset_index(drop=True)
        x_centered = local["assignment_score"].to_numpy(dtype=float) - cutoff
        treated_ind = (x_centered >= 0.0).astype(float)
        y = local["outcome_value"].to_numpy(dtype=float)

        # Local linear regression with interaction at cutoff: Y = b0 + tau*D + b1*xc + b2*(D*xc)
        design = np.column_stack(
            [
                np.ones(len(local), dtype=float),
                treated_ind,
                x_centered,
                treated_ind * x_centered,
            ]
        )
        contrast = np.array([0.0, 1.0, 0.0, 0.0], dtype=float)
        beta, effect, se, p_value, (ci_lower, ci_upper) = _ols_contrast(design, y, contrast)

        predicted_below = float(beta[0])
        predicted_above = float(beta[0] + beta[1])
        n_below = int(np.sum(below_mask))
        n_above = int(np.sum(above_mask))
        symmetry = float(min(n_below, n_above) / max(n_below, n_above))
        attribution_confidence = float(
            np.clip((1.0 - p_value) * (0.80 + 0.20 * symmetry), 0.0, 1.0)
        )

        return AttributionResult(
            recommendation_id=recommendation_id,
            outcome_type=_extract_outcome_type(df),
            treatment_effect=effect,
            confidence_interval=(ci_lower, ci_upper),
            p_value=p_value,
            attribution_confidence=attribution_confidence,
            attribution_method=AttributionMethod.RDD.value,
            baseline_outcome=predicted_below,
            actual_outcome=predicted_above,
            counterfactual_outcome=predicted_below,
            measurement_date=datetime.now(UTC),
            sample_size=n_above,
            standard_error=se,
            balance_score=symmetry,
            notes=(
                f"RDD local linear at cutoff={cutoff:.2f}, bandwidth={bw:.2f} "
                f"(n_below={n_below}, n_above={n_above})"
            ),
            diagnostics={
                "cutoff": cutoff,
                "bandwidth": bw,
                "slope_below": float(beta[2]),
                "slope_above": float(beta[2] + beta[3]),
                "n_below": float(n_below),
                "n_above": float(n_above),
            },
        )

    def _interrupted_time_series(
        self,
        recommendation_id: str,
        outcome_data: pd.DataFrame,
    ) -> AttributionResult:
        if "date" not in outcome_data.columns or "intervention_date" not in outcome_data.columns:
            raise ValueError("ITS requires 'date' and 'intervention_date' columns")

        df = outcome_data.copy()
        df["date"] = pd.to_datetime(df["date"])
        intervention_date = pd.to_datetime(df["intervention_date"].iloc[0])
        df = df.sort_values("date").reset_index(drop=True)

        pre_mask = df["date"] < intervention_date
        post_mask = df["date"] >= intervention_date
        if int(pre_mask.sum()) < 3 or int(post_mask.sum()) < 2:
            raise ValueError(
                "ITS requires at least 3 pre-intervention and 2 post-intervention rows"
            )

        t0 = df["date"].min()
        time_days = (df["date"] - t0).dt.total_seconds().to_numpy(dtype=float) / 86400.0
        int_day = float((intervention_date - t0).total_seconds() / 86400.0)
        post_ind = post_mask.astype(float).to_numpy()
        post_elapsed = np.maximum(0.0, time_days - int_day) * post_ind
        y = df["outcome_value"].to_numpy(dtype=float)

        # Segmented regression: Y_t = b0 + b1*t + b2*D_t + b3*(t - t_int)*D_t
        design = np.column_stack(
            [
                np.ones(len(df), dtype=float),
                time_days,
                post_ind,
                post_elapsed,
            ]
        )
        mean_post_elapsed = float(np.mean(post_elapsed[post_mask.to_numpy()]))
        contrast = np.array([0.0, 0.0, 1.0, mean_post_elapsed], dtype=float)
        beta, avg_effect, se, p_value, (ci_lower, ci_upper) = _ols_contrast(design, y, contrast)

        post_days = time_days[post_mask.to_numpy()]
        counterfactual_post = beta[0] + beta[1] * post_days
        actual_post = y[post_mask.to_numpy()]
        mean_counterfactual = float(np.mean(counterfactual_post))
        mean_actual = float(np.mean(actual_post))

        # Penalize slight structural uncertainty for single-series ITS without control group
        pre_y = y[pre_mask.to_numpy()]
        pre_r2_denom = float(np.sum((pre_y - np.mean(pre_y)) ** 2))
        pre_pred = beta[0] + beta[1] * time_days[pre_mask.to_numpy()]
        pre_rss = float(np.sum((pre_y - pre_pred) ** 2))
        pre_fit = 1.0 - (pre_rss / pre_r2_denom) if pre_r2_denom > 1e-12 else 0.9
        stability = float(np.clip(0.80 + 0.15 * max(0.0, pre_fit), 0.75, 0.95))
        attribution_confidence = float(np.clip((1.0 - p_value) * stability, 0.0, 1.0))

        return AttributionResult(
            recommendation_id=recommendation_id,
            outcome_type=_extract_outcome_type(df),
            treatment_effect=avg_effect,
            confidence_interval=(ci_lower, ci_upper),
            p_value=p_value,
            attribution_confidence=attribution_confidence,
            attribution_method=AttributionMethod.ITS.value,
            baseline_outcome=mean_counterfactual,
            actual_outcome=mean_actual,
            counterfactual_outcome=mean_counterfactual,
            measurement_date=datetime.now(UTC),
            sample_size=int(post_mask.sum()),
            standard_error=se,
            balance_score=stability,
            notes=(
                f"ITS segmented regression: level_shift={beta[2]:.3f}, "
                f"pre_slope={beta[1]:.4f}, slope_change={beta[3]:.4f}"
            ),
            diagnostics={
                "level_shift": float(beta[2]),
                "pre_slope": float(beta[1]),
                "slope_change": float(beta[3]),
                "post_slope": float(beta[1] + beta[3]),
                "n_pre": float(int(pre_mask.sum())),
                "n_post": float(int(post_mask.sum())),
            },
        )


__all__ = [
    "AttributionMethod",
    "AttributionResult",
    "CausalAttributionModel",
]
