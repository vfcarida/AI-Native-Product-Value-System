"""Statistical verification tests for PSM, DiD, RDD, ITS, and Auto Attribution (W7-03)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from product_value_system.outcomes import (
    AttributionMethod,
    CausalAttributionModel,
)


def _make_psm_dataset(true_effect: float = 10.0, n: int = 240, seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    company_size = rng.normal(0.0, 1.0, n)
    prior_success = rng.uniform(0.3, 0.9, n)
    team_exp = rng.normal(5.0, 1.5, n)
    complexity = rng.uniform(1.0, 5.0, n)
    industry = rng.choice(["saas", "fintech", "health"], size=n)

    # Treatment probability depends on covariates (selection bias)
    logits = 0.5 * company_size + 1.2 * (prior_success - 0.6) + 0.1 * (team_exp - 5.0)
    probs = 1.0 / (1.0 + np.exp(-logits))
    treated = rng.random(n) < probs

    baseline_y = (
        50.0
        + 4.0 * company_size
        + 12.0 * prior_success
        + 1.5 * team_exp
        - 1.0 * complexity
        + rng.normal(0.0, 3.0, n)
    )
    outcome_y = baseline_y + treated.astype(float) * true_effect

    return pd.DataFrame(
        {
            "outcome_type": "product_launch",
            "company_size": company_size,
            "industry": industry,
            "prior_success_rate": prior_success,
            "team_experience": team_exp,
            "product_complexity": complexity,
            "used_ai_recommendation": treated,
            "outcome_value": outcome_y,
        }
    )


def _make_did_dataset(
    true_effect: float = 8.0, n_per_cell: int = 60, seed: int = 11
) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    # Treated has +5 level offset, common secular time trend is +3, true causal DiD = +true_effect
    c_pre = rng.normal(40.0, 4.0, n_per_cell)
    c_post = rng.normal(43.0, 4.0, n_per_cell)
    t_pre = rng.normal(45.0, 4.0, n_per_cell)
    t_post = rng.normal(48.0 + true_effect, 4.0, n_per_cell)

    return pd.DataFrame(
        {
            "outcome_type": "feature_adoption",
            "used_ai_recommendation": (
                [False] * (2 * n_per_cell) + [True] * (2 * n_per_cell)
            ),
            "period": (
                ["pre"] * n_per_cell
                + ["post"] * n_per_cell
                + ["pre"] * n_per_cell
                + ["post"] * n_per_cell
            ),
            "outcome_value": np.concatenate([c_pre, c_post, t_pre, t_post]),
        }
    )


def _make_rdd_dataset(true_jump: float = 12.0, n: int = 260, seed: int = 23) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    cutoff = 50.0
    scores = rng.uniform(35.0, 65.0, n)
    treated = (scores >= cutoff).astype(float)
    noise = rng.normal(0.0, 2.0, n)
    # Different linear slopes below & above cutoff plus sharp discontinuity at cutoff
    y = (
        30.0
        + 0.6 * (scores - cutoff)
        + true_jump * treated
        + 0.25 * treated * (scores - cutoff)
        + noise
    )
    return pd.DataFrame(
        {
            "outcome_type": "time_to_market",
            "assignment_score": scores,
            "cutoff_threshold": cutoff,
            "outcome_value": y,
        }
    )


def _make_its_dataset(
    level_shift: float = -1.1,
    slope_change: float = -0.01,
    seed: int = 31,
) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    start = datetime(2026, 1, 1, tzinfo=UTC)
    dates = [start + timedelta(days=i) for i in range(60)]
    intervention = start + timedelta(days=30)
    t = np.arange(60, dtype=float)
    post = (t >= 30.0).astype(float)
    y = (
        2.6
        + 0.005 * t
        + level_shift * post
        + slope_change * np.maximum(0.0, t - 30.0) * post
        + rng.normal(0.0, 0.12, 60)
    )
    return pd.DataFrame(
        {
            "outcome_type": "quality_improvement",
            "date": dates,
            "intervention_date": intervention,
            "outcome_value": y,
        }
    )


class TestCausalAttributionModel:
    """Validate parameter recovery, CIs, p-values, confidence, and auto-selection."""

    def test_propensity_score_matching_recovers_true_effect(self) -> None:
        df = _make_psm_dataset(true_effect=10.0)
        original_cols = list(df.columns)
        model = CausalAttributionModel(random_seed=42, n_bootstrap=400)
        res = model.compute_attribution("rec-psm-1", df, method="psm")

        assert list(df.columns) == original_cols  # caller DataFrame not mutated
        assert res.attribution_method == AttributionMethod.PSM.value
        assert 7.5 < res.treatment_effect < 12.5
        assert res.confidence_interval[0] < res.treatment_effect < res.confidence_interval[1]
        assert res.p_value < 0.05
        assert res.is_statistically_significant() is True
        assert res.attribution_confidence > 0.70
        assert res.sample_size > 50

    def test_psm_without_covariates_and_validation_errors(self) -> None:
        rng = np.random.default_rng(5)
        df = pd.DataFrame(
            {
                "used_ai_recommendation": [True] * 30 + [False] * 30,
                "outcome_value": np.concatenate([rng.normal(20, 2, 30), rng.normal(12, 2, 30)]),
            }
        )
        model = CausalAttributionModel()
        res = model.compute_attribution("rec-psm-nocov", df, method="propensity_score_matching")
        assert 6.0 < res.treatment_effect < 10.0
        assert res.outcome_type == "unspecified"

        with pytest.raises(ValueError, match="Missing requested PSM covariate"):
            model.compute_attribution("rec-err", df, method="psm", covariates=["unknown_col"])

        only_treated = df[df["used_ai_recommendation"]].copy()
        with pytest.raises(ValueError, match="both treatment and control"):
            model.compute_attribution("rec-err2", only_treated, method="psm")

    def test_difference_in_differences_recovers_true_effect(self) -> None:
        df = _make_did_dataset(true_effect=8.0)
        model = CausalAttributionModel()
        res = model.compute_attribution("rec-did-1", df, method="did")

        assert res.attribution_method == AttributionMethod.DID.value
        assert 5.5 < res.treatment_effect < 10.5
        assert res.p_value < 0.01
        assert res.attribution_confidence > 0.80
        assert res.counterfactual_outcome == pytest.approx(
            res.baseline_outcome + res.diagnostics["control_delta"], abs=1e-6
        )

    def test_did_derives_period_from_dates_and_rejects_empty_cell(self) -> None:
        rng = np.random.default_rng(19)
        start = datetime(2026, 1, 1, tzinfo=UTC)
        int_dt = start + timedelta(days=15)
        rows = []
        for treated in (False, True):
            for day in range(30):
                post = day >= 15
                val = 10.0 + (2.0 if post else 0.0) + (6.0 if (treated and post) else 0.0)
                rows.append(
                    {
                        "outcome_type": "user_retention",
                        "used_ai_recommendation": treated,
                        "date": start + timedelta(days=day),
                        "intervention_date": int_dt,
                        "outcome_value": val + float(rng.normal(0.0, 0.5)),
                    }
                )
        df = pd.DataFrame(rows)
        res = CausalAttributionModel().compute_attribution("rec-did-dt", df, method="auto")
        assert res.attribution_method == AttributionMethod.DID.value
        assert 5.0 < res.treatment_effect < 7.0
        assert res.attribution_confidence > 0.85

        broken = df[df["used_ai_recommendation"]].copy()
        with pytest.raises(ValueError, match="all 4"):
            CausalAttributionModel().compute_attribution("rec-bad-did", broken, method="did")

    def test_regression_discontinuity_recovers_sharp_jump(self) -> None:
        df = _make_rdd_dataset(true_jump=12.0)
        model = CausalAttributionModel(default_rdd_bandwidth=10.0)
        res = model.compute_attribution("rec-rdd-1", df, method="rdd")

        assert res.attribution_method == AttributionMethod.RDD.value
        assert 10.0 < res.treatment_effect < 14.0
        assert res.p_value < 0.001
        assert res.attribution_confidence > 0.80
        assert res.diagnostics["cutoff"] == 50.0
        assert res.actual_outcome - res.counterfactual_outcome == pytest.approx(
            res.treatment_effect, abs=1e-6
        )

    def test_rdd_rejects_insufficient_bandwidth_points(self) -> None:
        df = _make_rdd_dataset(true_jump=10.0, n=20)
        with pytest.raises(ValueError, match="Insufficient observations"):
            CausalAttributionModel().compute_attribution(
                "rec-rdd-err", df, method="rdd", bandwidth=0.01
            )

    def test_interrupted_time_series_recovers_defect_reduction(self) -> None:
        df = _make_its_dataset(level_shift=-1.1, slope_change=-0.01)
        model = CausalAttributionModel()
        res = model.compute_attribution("rec-its-1", df, method="its")

        assert res.attribution_method == AttributionMethod.ITS.value
        # Expected average effect across days 0..29 post = -1.1 + (-0.01 * 14.5) = -1.245
        assert -1.55 < res.treatment_effect < -0.95
        assert res.p_value < 0.001
        assert res.attribution_confidence > 0.75
        assert res.diagnostics["level_shift"] < -0.8
        assert res.actual_outcome < res.counterfactual_outcome

    def test_its_rejects_short_series(self) -> None:
        start = datetime(2026, 1, 1, tzinfo=UTC)
        short = pd.DataFrame(
            {
                "date": [start, start + timedelta(days=1), start + timedelta(days=2)],
                "intervention_date": start + timedelta(days=1),
                "outcome_value": [2.0, 1.5, 1.4],
            }
        )
        with pytest.raises(ValueError, match="at least 3 pre-intervention"):
            CausalAttributionModel().compute_attribution("rec-its-short", short, method="its")

    def test_auto_method_selection_and_serialization(self) -> None:
        model = CausalAttributionModel()
        r_rdd = model.compute_attribution("a1", _make_rdd_dataset(), method=AttributionMethod.AUTO)
        r_did = model.compute_attribution("a2", _make_did_dataset(), method="auto")
        r_psm = model.compute_attribution("a3", _make_psm_dataset(), method="auto")
        r_its = model.compute_attribution("a4", _make_its_dataset(), method="auto")

        assert r_rdd.attribution_method == "regression_discontinuity"
        assert r_did.attribution_method == "difference_in_differences"
        assert r_psm.attribution_method == "propensity_score_matching"
        assert r_its.attribution_method == "interrupted_time_series"
        assert len(model.historical_outcomes) == 4

        payload = r_psm.to_dict()
        assert payload["recommendation_id"] == "a3"
        assert payload["ci_lower"] <= payload["treatment_effect"] <= payload["ci_upper"]

    def test_invalid_inputs_and_unknown_method_raise(self) -> None:
        model = CausalAttributionModel()
        with pytest.raises(ValueError, match="non-empty"):
            model.compute_attribution("x", pd.DataFrame(), method="auto")
        with pytest.raises(ValueError, match="Unknown attribution method"):
            model.compute_attribution(
                "x", pd.DataFrame({"outcome_value": [1.0]}), method="ols_magic"
            )
        with pytest.raises(ValueError, match="Insufficient data"):
            model.compute_attribution(
                "x", pd.DataFrame({"outcome_value": [1.0, 2.0]}), method="auto"
            )

    @pytest.mark.parametrize(
        "method_name,expected_enum",
        [
            ("psm", "propensity_score_matching"),
            ("propensity_score_matching", "propensity_score_matching"),
            ("did", "difference_in_differences"),
            ("difference_in_differences", "difference_in_differences"),
            ("rdd", "regression_discontinuity"),
            ("regression_discontinuity", "regression_discontinuity"),
            ("its", "interrupted_time_series"),
            ("interrupted_time_series", "interrupted_time_series"),
        ],
    )
    def test_all_method_aliases_dispatch_correctly(
        self,
        method_name: str,
        expected_enum: str,
    ) -> None:
        generators = {
            "propensity_score_matching": _make_psm_dataset,
            "difference_in_differences": _make_did_dataset,
            "regression_discontinuity": _make_rdd_dataset,
            "interrupted_time_series": _make_its_dataset,
        }
        df = generators[expected_enum]()
        res = CausalAttributionModel().compute_attribution("alias-test", df, method=method_name)
        assert res.attribution_method == expected_enum
        assert 0.0 <= res.attribution_confidence <= 1.0
        assert 0.0 <= res.p_value <= 1.0

    def test_zero_effect_placebo_is_not_statistically_significant(self) -> None:
        did_null = _make_did_dataset(true_effect=0.0, seed=99)
        res_did = CausalAttributionModel().compute_attribution("null-did", did_null, method="did")
        assert abs(res_did.treatment_effect) < 2.0
        assert res_did.is_statistically_significant(alpha=0.01) is False

        rdd_null = _make_rdd_dataset(true_jump=0.0, seed=99)
        res_rdd = CausalAttributionModel().compute_attribution("null-rdd", rdd_null, method="rdd")
        assert abs(res_rdd.treatment_effect) < 2.0
        assert res_rdd.is_statistically_significant(alpha=0.01) is False

    def test_deterministic_zero_variance_series_handled_without_nan(self) -> None:
        df = pd.DataFrame(
            {
                "outcome_type": ["feature_adoption"] * 8,
                "used_ai_recommendation": [False, False, False, False, True, True, True, True],
                "period": ["pre", "pre", "post", "post", "pre", "pre", "post", "post"],
                "outcome_value": [10.0, 10.0, 12.0, 12.0, 15.0, 15.0, 22.0, 22.0],
            }
        )
        res = CausalAttributionModel().compute_attribution("exact-did", df, method="did")
        assert res.treatment_effect == pytest.approx(5.0)
        assert res.p_value == 0.0
        assert np.isfinite(res.attribution_confidence)

    def test_missing_required_columns_per_method_raise(self) -> None:
        base = pd.DataFrame({"outcome_value": [1.0, 2.0, 3.0]})
        model = CausalAttributionModel()
        with pytest.raises(ValueError, match="used_ai_recommendation"):
            model.compute_attribution("e1", base, method="psm")
        with pytest.raises(ValueError, match="used_ai_recommendation"):
            model.compute_attribution("e2", base, method="did")
        with pytest.raises(ValueError, match="assignment_score"):
            model.compute_attribution("e3", base, method="rdd")
        with pytest.raises(ValueError, match="date"):
            model.compute_attribution("e4", base, method="its")
