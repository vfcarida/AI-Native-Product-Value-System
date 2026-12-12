"""Unit tests for W6-02 StatisticalTests: frequentist, Bayesian, sequential & async (45+ tests)."""

from __future__ import annotations

import numpy as np
import pytest

from product_value_system.experiment.statistical_tests import (
    BayesianTestResult,
    StatisticalTests,
    TestResult,
)


class TestFrequentistTTests:
    def test_welch_t_test_detects_true_lift(self) -> None:
        rng = np.random.default_rng(42)
        treat = rng.normal(5.0, 1.0, 150).tolist()
        ctrl = rng.normal(4.4, 1.4, 150).tolist()
        res = StatisticalTests().welch_t_test(treat, ctrl, alpha=0.05)
        assert isinstance(res, TestResult)
        assert res.significant is True
        assert res.p_value < 0.05
        assert res.effect_size > 0.3
        assert res.effect_size_type == "cohen_d"
        assert res.confidence_interval[0] > 0.0
        assert "significant" in res.summary.lower()
        assert res.to_dict()["test_type"] == "welch_t_test"

    def test_welch_t_test_no_difference(self) -> None:
        rng = np.random.default_rng(7)
        treat = rng.normal(10.0, 2.0, 80).tolist()
        ctrl = rng.normal(10.0, 2.0, 80).tolist()
        res = StatisticalTests().welch_t_test(treat, ctrl, alpha=0.05)
        assert res.p_value > 0.05
        assert res.significant is False

    def test_welch_t_test_zero_variance_equal_and_different(self) -> None:
        tests = StatisticalTests()
        eq = tests.welch_t_test([5.0, 5.0, 5.0], [5.0, 5.0, 5.0])
        assert eq.p_value == 1.0
        assert eq.significant is False
        assert any("Zero variance" in w for w in eq.warnings)

        diff = tests.welch_t_test([6.0, 6.0, 6.0], [5.0, 5.0, 5.0])
        assert diff.p_value == 0.0
        assert diff.significant is True

    def test_nan_policy_raise_vs_omit(self) -> None:
        with pytest.raises(ValueError, match="NaN"):
            StatisticalTests(nan_policy="raise").welch_t_test([1.0, float("nan"), 2.0], [1.0, 2.0])

        res = StatisticalTests(nan_policy="omit").welch_t_test(
            [1.0, float("nan"), 2.0, 3.0],
            [1.0, 2.0, 2.5],
        )
        assert any("Dropped 1 NaN" in w for w in res.warnings)

    def test_independent_t_test_and_levene_unequal_variance_warning(self) -> None:
        rng = np.random.default_rng(12)
        treat = rng.normal(10.0, 5.0, 120).tolist()
        ctrl = rng.normal(8.0, 0.5, 120).tolist()
        res = StatisticalTests().independent_t_test(treat, ctrl)
        assert res.significant is True
        assert any("Levene" in w for w in res.warnings)

        # Degenerate zero-variance equal case
        deg = StatisticalTests().independent_t_test([3.0, 3.0, 3.0], [3.0, 3.0, 3.0])
        assert deg.p_value == 1.0

    def test_99_percent_ci_wider_than_95_percent_ci(self) -> None:
        rng = np.random.default_rng(99)
        t = rng.normal(5.0, 1.0, 100).tolist()
        c = rng.normal(4.6, 1.0, 100).tolist()
        tests = StatisticalTests()
        r95 = tests.welch_t_test(t, c, alpha=0.05)
        r99 = tests.welch_t_test(t, c, alpha=0.01)
        w95 = r95.confidence_interval[1] - r95.confidence_interval[0]
        w99 = r99.confidence_interval[1] - r99.confidence_interval[0]
        assert w99 > w95


class TestProportionsAndChiSquare:
    def test_z_test_proportions_significant_and_effect_metrics(self) -> None:
        res = StatisticalTests().z_test_proportions(
            conversions_treatment=250,
            total_treatment=1000,
            conversions_control=200,
            total_control=1000,
            alpha=0.05,
        )
        assert res.significant is True
        assert res.p_value < 0.05
        assert abs(res.effect_size - 0.05) < 1e-9
        assert res.confidence_interval[0] < 0.05 < res.confidence_interval[1]
        assert res.confidence_interval[0] > 0.0
        assert res.odds_ratio is not None and res.odds_ratio > 1.2
        assert res.risk_ratio is not None and abs(res.risk_ratio - 1.25) < 1e-6

    def test_z_test_proportions_continuity_correction_more_conservative(self) -> None:
        tests = StatisticalTests()
        raw = tests.z_test_proportions(250, 1000, 200, 1000, continuity_correction=False)
        corr = tests.z_test_proportions(250, 1000, 200, 1000, continuity_correction=True)
        assert corr.p_value >= raw.p_value

    def test_z_test_proportions_boundary_zero_and_all_conversions(self) -> None:
        tests = StatisticalTests()
        deg = tests.z_test_proportions(0, 50, 0, 50)
        assert deg.p_value == 1.0
        assert deg.risk_ratio == 1.0
        assert any("Zero pooled variance" in w for w in deg.warnings)

        low = tests.z_test_proportions(2, 50, 1, 50)
        assert any("fewer than 5" in w for w in low.warnings)

    def test_chi_square_test_significant_and_cramers_v(self) -> None:
        res = StatisticalTests().chi_square_test(
            observed_treatment=[120, 80, 50],
            observed_control=[70, 90, 90],
            alpha=0.05,
        )
        assert res.significant is True
        assert res.p_value < 0.001
        assert res.effect_size_type == "cramers_v"
        assert 0.0 < res.effect_size < 1.0

    def test_chi_square_low_expected_warning_and_degenerate_table(self) -> None:
        tests = StatisticalTests()
        small = tests.chi_square_test([3, 10], [2, 10])
        assert any("< 5" in w for w in small.warnings)

        deg = tests.chi_square_test([10, 0], [12, 0])
        assert deg.p_value == 1.0
        assert deg.significant is False

    @pytest.mark.parametrize(
        "method,raw_p,expected",
        [
            ("bonferroni", [0.01, 0.04, 0.30], [0.03, 0.12, 0.90]),
            ("benjamini_hochberg", [0.01, 0.04, 0.30], [0.03, 0.06, 0.30]),
            ("none", [0.01, 0.04, 0.30], [0.01, 0.04, 0.30]),
        ],
    )
    def test_multiple_comparison_adjustments(
        self,
        method: str,
        raw_p: list[float],
        expected: list[float],
    ) -> None:
        adj = StatisticalTests.adjust_p_values(raw_p, method=method)  # type: ignore[arg-type]
        assert adj == pytest.approx(expected, abs=1e-6)
        assert StatisticalTests.adjust_p_values([], method=method) == []  # type: ignore[arg-type]

    @pytest.mark.parametrize("method", ["obrien_fleming", "pocock"])
    def test_sequential_alpha_spending_monotonic_to_alpha(self, method: str) -> None:
        a_early = StatisticalTests.sequential_alpha_spending(0.25, alpha=0.05, method=method)  # type: ignore[arg-type]
        a_mid = StatisticalTests.sequential_alpha_spending(0.50, alpha=0.05, method=method)  # type: ignore[arg-type]
        a_final = StatisticalTests.sequential_alpha_spending(1.0, alpha=0.05, method=method)  # type: ignore[arg-type]
        assert 0.0 < a_early < a_mid <= a_final <= 0.05
        assert a_final == pytest.approx(0.05, abs=1e-6)


class TestBayesianTestsAndAsync:
    @pytest.mark.parametrize("preset", ["uninformative", "weakly_informative", "informative"])
    def test_bayesian_ab_test_proportions_presets_and_ppc(self, preset: str) -> None:
        res = StatisticalTests().bayesian_ab_test_proportions(
            conversions_treatment=250,
            total_treatment=1000,
            conversions_control=200,
            total_control=1000,
            prior_preset=preset,  # type: ignore[arg-type]
            seed=42,
        )
        assert isinstance(res, BayesianTestResult)
        assert res.prob_treatment_better > 0.95
        assert res.expected_lift > 0.03
        assert res.credible_interval[0] > 0.0
        assert res.posterior_predictive_p_value is not None
        assert 0.0 <= res.posterior_predictive_p_value <= 1.0
        assert "better" in res.summary.lower()
        assert res.to_dict()["test_type"] == "bayesian_beta_binomial"

    @pytest.mark.parametrize("preset", ["uninformative", "weakly_informative", "informative"])
    def test_bayesian_t_test_continuous_metrics(self, preset: str) -> None:
        rng = np.random.default_rng(42)
        treat = rng.normal(5.5, 1.0, 120).tolist()
        ctrl = rng.normal(5.0, 1.0, 120).tolist()
        res = StatisticalTests().bayesian_t_test(treat, ctrl, prior_preset=preset, seed=42)  # type: ignore[arg-type]
        assert res.prob_treatment_better > 0.95
        assert res.expected_lift > 0.2
        assert res.credible_interval[0] > 0.0

    @pytest.mark.asyncio
    async def test_async_wrappers_match_sync_results(self) -> None:
        tests = StatisticalTests()
        rng = np.random.default_rng(3)
        t = rng.normal(2.0, 1.0, 40).tolist()
        c = rng.normal(1.2, 1.0, 40).tolist()

        r1 = await tests.welch_t_test_async(t, c)
        r2 = await tests.z_test_proportions_async(120, 400, 80, 400)
        r3 = await tests.chi_square_test_async([60, 40], [30, 70])
        r4 = await tests.bayesian_ab_test_proportions_async(120, 400, 80, 400)
        r5 = await tests.bayesian_t_test_async(t, c)

        assert r1.significant and r2.significant and r3.significant
        assert r4.prob_treatment_better > 0.99
        assert r5.prob_treatment_better > 0.95


class TestStatisticalTestValidationErrors:
    def test_invalid_inputs_raise_value_errors(self) -> None:
        with pytest.raises(ValueError):
            StatisticalTests(nan_policy="bad")  # type: ignore[arg-type]
        tests = StatisticalTests()
        with pytest.raises(ValueError):
            tests.welch_t_test([], [1.0, 2.0])
        with pytest.raises(ValueError):
            tests.welch_t_test([1.0], [1.0, 2.0])
        with pytest.raises(ValueError):
            tests.welch_t_test([1.0, 2.0], [1.0, 2.0], alpha=1.5)
        with pytest.raises(ValueError):
            tests.z_test_proportions(10, 0, 5, 10)
        with pytest.raises(ValueError):
            tests.z_test_proportions(15, 10, 5, 10)
        with pytest.raises(ValueError):
            tests.z_test_proportions(5, 10, -1, 10)
        with pytest.raises(ValueError):
            tests.chi_square_test([10], [10])
        with pytest.raises(ValueError):
            tests.chi_square_test([-1, 10], [5, 5])
        with pytest.raises(ValueError):
            tests.chi_square_test([0, 0], [5, 5])
        with pytest.raises(ValueError):
            StatisticalTests.adjust_p_values([1.2])
        with pytest.raises(ValueError):
            StatisticalTests.adjust_p_values([0.05], method="bad")  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            StatisticalTests.sequential_alpha_spending(0.0)
        with pytest.raises(ValueError):
            StatisticalTests.sequential_alpha_spending(0.5, method="bad")  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            tests.bayesian_ab_test_proportions(5, 10, 5, 10, prior_alpha=0.0)
        with pytest.raises(ValueError):
            tests.bayesian_ab_test_proportions(5, 10, 5, 10, credible_level=0.4)
        with pytest.raises(ValueError):
            tests.bayesian_ab_test_proportions(5, 10, 5, 10, prior_preset="bad")  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            tests.bayesian_t_test([1.0, 2.0], [1.0, 2.0], credible_level=0.3)
        with pytest.raises(ValueError):
            tests.bayesian_t_test([1.0, 2.0], [1.0, 2.0], prior_preset="bad")  # type: ignore[arg-type]
