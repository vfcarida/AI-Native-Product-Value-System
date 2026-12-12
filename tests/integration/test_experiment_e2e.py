"""End-to-end integration tests for W6-02 Experiment Design Framework (10+ tests)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from product_value_system.contracts.config_schemas import ExperimentConfigFile, validate_config_file
from product_value_system.experiment.bandit_allocator import BanditAllocator
from product_value_system.experiment.design_framework import ExperimentDesignFramework
from product_value_system.experiment.mlflow_tracker import MLflowExperimentTracker
from product_value_system.experiment.statistical_tests import StatisticalTests
from product_value_system.experiment.stratified_sampler import StratifiedSampler, StratumDefinition


def _synthetic_users(n: int, seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    segments = rng.choice(["new", "existing", "vip"], size=n, p=[0.30, 0.55, 0.15])
    regions = rng.choice(["US", "EU", "APAC"], size=n, p=[0.50, 0.30, 0.20])
    prior_spend = np.where(segments == "vip", rng.normal(200, 60, n), rng.normal(50, 15, n))
    return pd.DataFrame(
        {
            "user_id": np.arange(n),
            "segment": segments,
            "region": regions,
            "prior_spend": np.maximum(0.0, prior_spend),
        }
    )


class TestEndToEndExperiments:
    def test_full_checkout_ab_experiment_design_sample_analyze_track(self, tmp_path: Path) -> None:
        fw = ExperimentDesignFramework.from_config()
        design = fw.design_experiment(
            hypothesis="New checkout flow increases conversion by 5pp",
            variants=["control", "new_checkout"],
            expected_effect_size=0.05,
            baseline_rate=0.20,
            metrics=["conversion_rate", "revenue_per_user"],
            stratification=[StratumDefinition(name="user_segment", column="segment")],
            allocation_strategy="fixed",
            alpha=0.05,
            power=0.80,
            duration_days=14,
        )
        validation = fw.validate_design(design)
        assert validation.is_valid is True
        assert validation.warnings == []

        # Sample 2x required per-group size
        users = _synthetic_users(design.sample_size_per_group * 2, seed=42)
        treatment, control, plan = fw.sample_population(design, users, seed=42)
        assert plan.is_balanced is True

        rng = np.random.default_rng(42)
        treat_conv = int(rng.binomial(len(treatment), 0.25))
        ctrl_conv = int(rng.binomial(len(control), 0.20))

        tests = StatisticalTests()
        freq = tests.z_test_proportions(treat_conv, len(treatment), ctrl_conv, len(control))
        bayes = tests.bayesian_ab_test_proportions(
            treat_conv, len(treatment), ctrl_conv, len(control)
        )
        assert freq.significant is True
        assert freq.p_value < 0.05
        assert 0.02 < freq.effect_size < 0.08
        assert bayes.prob_treatment_better > 0.95

        tracker = MLflowExperimentTracker(
            tracking_uri="local",
            experiment_name="product_experiments_checkout_e2e",
            local_fallback_dir=tmp_path,
            async_logging=True,
        )
        try:
            tracker.log_design(design)
            tracker.log_sampling_plan(plan)
            tracker.log_results(
                {
                    "conversion_rate_treatment": treat_conv / len(treatment),
                    "conversion_rate_control": ctrl_conv / len(control),
                    "p_value": freq.p_value,
                    "effect_size": freq.effect_size,
                    "prob_treatment_better": bayes.prob_treatment_better,
                }
            )
            report = tracker.generate_html_report(design, freq.to_dict())
            events = tracker.read_local_events()
        finally:
            tracker.close()

        assert report.is_file()
        assert len(events) == 4

    def test_continuous_revenue_experiment_with_welch_and_bayesian_t_tests(
        self,
        tmp_path: Path,
    ) -> None:
        fw = ExperimentDesignFramework()
        design = fw.design_experiment(
            hypothesis="Smart upsell raises average order value (d=0.35)",
            variants=["control", "upsell"],
            expected_effect_size=0.35,
            metrics=["average_order_value"],
            stratification=[
                StratumDefinition("segment", "segment"),
                StratumDefinition("spend", "prior_spend", bins=4),
            ],
            duration_days=14,
        )
        assert fw.validate_design(design).is_valid is True
        users = _synthetic_users(design.sample_size_per_group * 2, seed=9)
        treat, ctrl, plan = fw.sample_population(design, users, seed=9)
        assert plan.is_balanced is True

        rng = np.random.default_rng(9)
        t_rev = (rng.normal(53.5, 10.0, len(treat))).tolist()
        c_rev = (rng.normal(50.0, 10.0, len(ctrl))).tolist()
        tests = StatisticalTests()
        freq = tests.welch_t_test(t_rev, c_rev)
        bayes = tests.bayesian_t_test(t_rev, c_rev)
        assert freq.significant is True
        assert bayes.prob_treatment_better > 0.95

    def test_adaptive_thompson_sampling_experiment_end_to_end(self, tmp_path: Path) -> None:
        fw = ExperimentDesignFramework()
        design = fw.design_experiment(
            hypothesis="Interactive sandbox beats control and checklist",
            variants=["control", "checklist", "sandbox"],
            expected_effect_size=0.30,
            metrics=["activation_rate"],
            allocation_strategy="thompson_sampling",
            duration_days=21,
        )
        bandit = fw.build_allocator(design, seed=42)
        rng = np.random.default_rng(42)
        rates = {"control": 0.18, "checklist": 0.22, "sandbox": 0.32}
        for _ in range(3000):
            arm = bandit.select_arm()
            bandit.update(arm, 1.0 if rng.random() < rates[arm] else 0.0)

        state = bandit.get_state()
        assert state.allocation_proportions["sandbox"] > 0.70

        tracker = MLflowExperimentTracker(
            tracking_uri="local",
            experiment_name="product_experiments_bandit_e2e",
            local_fallback_dir=tmp_path,
            async_logging=False,
        )
        tracker.log_design(design)
        tracker.log_bandit_state(state)
        assert len(tracker.read_local_events()) == 2

    @pytest.mark.parametrize("algo", ["thompson_sampling", "ucb1", "epsilon_greedy"])
    def test_all_three_bandit_algorithms_identify_winner(self, algo: str) -> None:
        rng = np.random.default_rng(55)
        bandit = BanditAllocator(
            arm_ids=["control", "winner"],
            algorithm=algo,  # type: ignore[arg-type]
            epsilon=0.20,
            final_epsilon=0.05,
            decay_schedule="exponential",
            seed=55,
        )
        for _ in range(2000):
            arm = bandit.select_arm()
            reward = 1.0 if rng.random() < (0.35 if arm == "winner" else 0.15) else 0.0
            bandit.update(arm, reward)
        assert bandit.get_convergence_diagnostics()["best_arm"] == "winner"

    def test_multi_metric_experiment_with_multiple_comparison_and_sequential_spending(self) -> None:
        tests = StatisticalTests()
        r_primary = tests.z_test_proportions(260, 1000, 200, 1000)
        r_secondary = tests.chi_square_test([150, 250, 100], [110, 260, 130])
        r_guardrail = tests.welch_t_test([100.0, 102.0, 99.0, 101.0], [100.5, 101.0, 99.5, 100.0])

        adjusted = tests.adjust_p_values(
            [r_primary.p_value, r_secondary.p_value, r_guardrail.p_value],
            method="benjamini_hochberg",
        )
        assert adjusted[0] < 0.05
        assert adjusted[2] > 0.05

        interim_alpha = tests.sequential_alpha_spending(0.5, alpha=0.05, method="obrien_fleming")
        assert interim_alpha < 0.01

    def test_holdout_and_optimal_neyman_sampling_e2e(self) -> None:
        users = _synthetic_users(3000, seed=13)
        sampler = StratifiedSampler()
        treat, ctrl, holdout, plan = sampler.sample_with_holdout(
            data=users,
            strata=[StratumDefinition("segment", "segment")],
            allocation_strategy="optimal",
            holdout_proportion=0.20,
            target_column="prior_spend",
            sample_size=1500,
            seed=13,
        )
        assert len(holdout) > 250
        assert plan.is_balanced is True
        assert set(treat["user_id"]).isdisjoint(set(ctrl["user_id"]))
        assert set(treat["user_id"]).isdisjoint(set(holdout["user_id"]))

    def test_experiment_config_schema_and_example_yaml_fixtures_valid(self) -> None:
        cfg = validate_config_file(
            Path("config/experiment_config.yaml"), schema=ExperimentConfigFile
        )
        assert isinstance(cfg, ExperimentConfigFile)
        assert cfg.mlflow.enabled is False
        assert cfg.experiment_design.defaults.alpha == 0.05
        assert cfg.experiment_design.defaults.power == 0.80

        fw = ExperimentDesignFramework.from_config()
        for yaml_file in sorted(Path("tests/fixtures/example_experiments").glob("*.yaml")):
            loaded = fw.from_yaml(yaml_file.read_text(encoding="utf-8"))
            assert fw.validate_design(loaded).is_valid is True

    @pytest.mark.asyncio
    async def test_async_statistical_analysis_pipeline(self) -> None:
        tests = StatisticalTests()
        res_freq = await tests.z_test_proportions_async(300, 1000, 230, 1000)
        res_bayes = await tests.bayesian_ab_test_proportions_async(300, 1000, 230, 1000)
        assert res_freq.significant is True
        assert res_bayes.prob_treatment_better > 0.99

    def test_slo_guardrails_loaded_from_monitoring_config(self) -> None:
        fw = ExperimentDesignFramework()
        guardrails = fw.load_monitoring_guardrails()
        design = fw.design_experiment(
            hypothesis="Prompt caching preserves quality while reducing latency",
            variants=["control", "cached"],
            expected_effect_size=0.30,
            metrics=["latency_ms"],
            guardrail_metrics=guardrails[:3],
            duration_days=14,
        )
        assert len(design.guardrail_metrics) == 3
        assert fw.validate_design(design).is_valid is True
