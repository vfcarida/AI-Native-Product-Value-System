"""Unit and property-based tests for W6-02 StratifiedSampler (35+ tests)."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from product_value_system.experiment.stratified_sampler import (
    SamplingPlan,
    StratifiedSampler,
    StratumDefinition,
)


def _make_users(n: int = 2000, seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    segments = rng.choice(["new", "existing", "vip"], size=n, p=[0.30, 0.55, 0.15])
    regions = rng.choice(["US", "EU", "APAC", "LATAM"], size=n, p=[0.40, 0.25, 0.20, 0.15])
    spend = np.where(
        segments == "vip",
        rng.normal(250.0, 80.0, n),
        np.where(segments == "existing", rng.normal(70.0, 20.0, n), rng.normal(20.0, 5.0, n)),
    )
    return pd.DataFrame(
        {
            "user_id": np.arange(n),
            "segment": segments,
            "region": regions,
            "prior_spend": np.maximum(0.0, spend),
        }
    )


class TestStratifiedSamplerCore:
    def test_proportional_allocation_preserves_segment_proportions(self) -> None:
        df = _make_users(2000)
        sampler = StratifiedSampler()
        treat, ctrl, plan = sampler.sample(
            data=df,
            strata=[StratumDefinition(name="segment", column="segment")],
            allocation_strategy="proportional",
            treatment_proportion=0.5,
            seed=42,
        )
        assert isinstance(plan, SamplingPlan)
        assert len(treat) + len(ctrl) == len(df)
        assert set(treat["user_id"]).isdisjoint(set(ctrl["user_id"]))
        for seg in ("new", "existing", "vip"):
            t_share = float((treat["segment"] == seg).mean())
            c_share = float((ctrl["segment"] == seg).mean())
            assert abs(t_share - c_share) < 0.01
        assert plan.is_balanced is True
        assert plan.max_imbalance_pct < 10.0

    @pytest.mark.parametrize("treat_prop", [0.2, 0.35, 0.5, 0.7, 0.8])
    def test_custom_treatment_proportions(self, treat_prop: float) -> None:
        df = _make_users(1000)
        sampler = StratifiedSampler()
        treat, ctrl, plan = sampler.sample(
            data=df,
            strata=[StratumDefinition(name="segment", column="segment")],
            treatment_proportion=treat_prop,
            seed=7,
        )
        actual_ratio = len(treat) / (len(treat) + len(ctrl))
        assert abs(actual_ratio - treat_prop) < 0.02
        assert plan.treatment_proportion == treat_prop

    def test_multi_column_stratification_balance(self) -> None:
        df = _make_users(3000)
        sampler = StratifiedSampler()
        strata = [
            StratumDefinition(name="segment", column="segment"),
            StratumDefinition(name="region", column="region"),
        ]
        treat, ctrl, plan = sampler.sample(data=df, strata=strata, seed=101)
        assert plan.is_balanced is True
        assert "segment" in plan.balance_metrics
        assert "region" in plan.balance_metrics
        assert plan.balance_metrics["segment"] < 3.84
        assert plan.balance_metrics["region"] < 7.81

    def test_continuous_column_auto_binning_and_explicit_bins(self) -> None:
        df = _make_users(2000)
        sampler = StratifiedSampler()
        treat, ctrl, plan = sampler.sample(
            data=df,
            strata=[StratumDefinition(name="spend", column="prior_spend", bins=5)],
            seed=42,
        )
        assert plan.is_balanced is True
        assert abs(float(treat["prior_spend"].mean()) - float(ctrl["prior_spend"].mean())) < 5.0
        assert plan.balance_metrics["spend"] < 1.96

    def test_optimal_neyman_allocation_allocates_more_budget_to_high_variance_strata(self) -> None:
        df = _make_users(3000, seed=11)
        sampler = StratifiedSampler()
        treat, ctrl, plan = sampler.sample(
            data=df,
            strata=[StratumDefinition(name="segment", column="segment")],
            allocation_strategy="optimal",
            target_column="prior_spend",
            sample_size=600,
            seed=42,
        )
        sampled = pd.concat([treat, ctrl], ignore_index=True)
        # VIP has 15% population share but much higher SD (80 vs 5/20), so Neyman allocates >25%
        vip_share_sampled = float((sampled["segment"] == "vip").mean())
        assert vip_share_sampled > 0.25
        assert plan.allocation_strategy == "optimal"
        assert plan.is_balanced is True

    def test_optimal_allocation_without_target_column_warns_and_falls_back(self) -> None:
        df = _make_users(500)
        sampler = StratifiedSampler()
        _t, _c, plan = sampler.sample(
            data=df,
            strata=[StratumDefinition(name="segment", column="segment")],
            allocation_strategy="optimal",
            sample_size=200,
            seed=42,
        )
        assert any("target_column" in w for w in plan.warnings)

    def test_proportional_subsampling_respects_sample_size(self) -> None:
        df = _make_users(1000)
        sampler = StratifiedSampler()
        treat, ctrl, _plan = sampler.sample(
            data=df,
            strata=[StratumDefinition(name="segment", column="segment")],
            sample_size=400,
            seed=42,
        )
        assert 395 <= len(treat) + len(ctrl) <= 405

    def test_sample_with_holdout_disjoint_three_way_split(self) -> None:
        df = _make_users(1000)
        sampler = StratifiedSampler()
        treat, ctrl, holdout, plan = sampler.sample_with_holdout(
            data=df,
            strata=[StratumDefinition(name="segment", column="segment")],
            holdout_proportion=0.20,
            treatment_proportion=0.50,
            seed=42,
        )
        assert len(treat) + len(ctrl) + len(holdout) == 1000
        assert 185 <= len(holdout) <= 215
        assert set(treat["user_id"]).isdisjoint(set(holdout["user_id"]))
        assert set(ctrl["user_id"]).isdisjoint(set(holdout["user_id"]))
        assert plan.holdout_proportion == 0.20

    def test_stratum_values_filter(self) -> None:
        df = _make_users(1000)
        sampler = StratifiedSampler()
        treat, ctrl, _plan = sampler.sample(
            data=df,
            strata=[StratumDefinition(name="segment", column="segment", values=["new", "vip"])],
            seed=42,
        )
        combined = pd.concat([treat, ctrl])
        assert set(combined["segment"].unique()) == {"new", "vip"}

    def test_seed_reproducibility(self) -> None:
        df = _make_users(500)
        sampler = StratifiedSampler()
        t1, c1, _ = sampler.sample(df, [StratumDefinition("s", "segment")], seed=99)
        t2, c2, _ = sampler.sample(df, [StratumDefinition("s", "segment")], seed=99)
        assert t1["user_id"].tolist() == t2["user_id"].tolist()
        assert c1["user_id"].tolist() == c2["user_id"].tolist()

    def test_sampling_plan_json_export(self) -> None:
        df = _make_users(300)
        sampler = StratifiedSampler()
        _, _, plan = sampler.sample(df, [StratumDefinition("s", "segment")], seed=5)
        parsed = json.loads(plan.to_json())
        assert parsed["seed"] == 5
        assert parsed["allocation_strategy"] == "proportional"
        assert parsed["is_balanced"] is True

    def test_empty_strata_performs_unstratified_random_split(self) -> None:
        df = _make_users(200)
        sampler = StratifiedSampler()
        treat, ctrl, plan = sampler.sample(df, strata=[], seed=1)
        assert len(treat) == 100 and len(ctrl) == 100
        assert plan.balance_metrics == {}


class TestBalanceValidationAndErrors:
    def test_validate_balance_detects_categorical_imbalance(self) -> None:
        treatment = pd.DataFrame({"segment": ["new"] * 100 + ["existing"] * 400})
        control = pd.DataFrame({"segment": ["new"] * 50 + ["existing"] * 450})
        sampler = StratifiedSampler()
        balance = sampler.validate_balance(
            treatment,
            control,
            strata=[StratumDefinition(name="segment", column="segment")],
        )
        assert balance["segment"] > 3.84

    def test_validate_balance_detects_continuous_imbalance(self) -> None:
        rng = np.random.default_rng(1)
        treatment = pd.DataFrame({"score": rng.normal(10.0, 1.0, 200)})
        control = pd.DataFrame({"score": rng.normal(8.0, 1.0, 200)})
        sampler = StratifiedSampler()
        balance = sampler.validate_balance(
            treatment,
            control,
            strata=[StratumDefinition(name="score", column="score")],
        )
        assert balance["score"] > 5.0

    def test_small_stratum_emits_warning_eh21(self) -> None:
        df = pd.DataFrame(
            {
                "user_id": range(106),
                "segment": ["common"] * 100 + ["rare"] * 6,
            }
        )
        sampler = StratifiedSampler(min_stratum_size=10)
        _t, _c, plan = sampler.sample(df, [StratumDefinition("seg", "segment")], seed=1)
        assert any("consider merging rare strata" in w for w in plan.warnings)

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"treatment_proportion": 0.0},
            {"treatment_proportion": 1.0},
            {"holdout_proportion": -0.1},
            {"holdout_proportion": 1.0},
        ],
    )
    def test_invalid_proportions_raise(self, kwargs: dict[str, float]) -> None:
        df = _make_users(50)
        sampler = StratifiedSampler()
        with pytest.raises(ValueError):
            sampler.sample(df, [StratumDefinition("s", "segment")], **kwargs)  # type: ignore[arg-type]

    def test_missing_column_and_insufficient_data_errors(self) -> None:
        df = _make_users(50)
        sampler = StratifiedSampler()
        with pytest.raises(KeyError, match="missing_col"):
            sampler.sample(df, [StratumDefinition("bad", "missing_col")])
        with pytest.raises(ValueError, match="Insufficient data"):
            sampler.sample(pd.DataFrame({"segment": ["a"]}), [StratumDefinition("s", "segment")])
        with pytest.raises(ValueError, match="exceeds available"):
            sampler.sample(df, [StratumDefinition("s", "segment")], sample_size=100)
        with pytest.raises(ValueError, match="filtering"):
            sampler.sample(df, [StratumDefinition("s", "segment", values=["nonexistent"])])


class TestStratifiedBalanceFiftyDatasetsAndPropertyBased:
    def test_fifty_synthetic_datasets_achieve_under_10pct_imbalance(self) -> None:
        """AR-2: 50 synthetic datasets with categorical & continuous strata -> >95% balanced."""
        sampler = StratifiedSampler()
        balanced_count = 0
        for idx in range(50):
            rng = np.random.default_rng(1000 + idx)
            n = int(rng.integers(400, 1200))
            df = pd.DataFrame(
                {
                    "user_id": np.arange(n),
                    "tier": rng.choice(["free", "pro", "enterprise"], size=n, p=[0.6, 0.3, 0.1]),
                    "activity": rng.gamma(2.0, 15.0, size=n),
                }
            )
            strata = [
                StratumDefinition("tier", "tier"),
                StratumDefinition("activity", "activity", bins=4),
            ]
            _t, _c, plan = sampler.sample(df, strata=strata, seed=idx)
            if plan.max_imbalance_pct < 10.0:
                balanced_count += 1
        assert balanced_count / 50.0 > 0.95

    @settings(max_examples=20, deadline=None)
    @given(
        n_a=st.integers(min_value=20, max_value=200),
        n_b=st.integers(min_value=20, max_value=200),
        seed=st.integers(min_value=0, max_value=10_000),
    )
    def test_hypothesis_stratified_balance_invariant(self, n_a: int, n_b: int, seed: int) -> None:
        df = pd.DataFrame(
            {
                "id": range(n_a + n_b),
                "group": ["A"] * n_a + ["B"] * n_b,
            }
        )
        sampler = StratifiedSampler()
        treat, ctrl, plan = sampler.sample(df, [StratumDefinition("g", "group")], seed=seed)
        assert len(treat) + len(ctrl) == n_a + n_b
        assert plan.max_imbalance_pct < 10.0
