"""Monte Carlo Type I error rate, achieved power, and 95% CI coverage validation (AR-3)."""

from __future__ import annotations

import numpy as np

from product_value_system.experiment.power_analysis import PowerAnalysis
from product_value_system.experiment.statistical_tests import StatisticalTests


def test_welch_t_test_type_i_error_and_ci_coverage_1000_sims() -> None:
    """AR-3 / AC-13 / AC-33: 1000 null simulations verify ~5% Type I error and ~95% CI coverage."""
    rng = np.random.default_rng(42)
    tests = StatisticalTests()
    n_sims = 1000
    false_positives = 0
    ci_contains_zero = 0

    for _ in range(n_sims):
        t = rng.normal(5.0, 1.0, 80)
        c = rng.normal(5.0, 1.0, 80)
        res = tests.welch_t_test(t.tolist(), c.tolist(), alpha=0.05)
        if res.significant:
            false_positives += 1
        if res.confidence_interval[0] <= 0.0 <= res.confidence_interval[1]:
            ci_contains_zero += 1

    fpr = false_positives / n_sims
    coverage = ci_contains_zero / n_sims
    assert 0.03 <= fpr <= 0.07, f"Type I error rate {fpr:.3f}, expected ~0.05"
    assert 0.93 <= coverage <= 0.97, f"95% CI coverage {coverage:.3f}, expected ~0.95"


def test_z_test_proportions_type_i_error_1000_sims() -> None:
    """Verify two-proportion z-test false positive rate under H0 across 1000 simulations."""
    rng = np.random.default_rng(101)
    tests = StatisticalTests()
    n_sims = 1000
    false_positives = 0
    for _ in range(n_sims):
        ct = int(rng.binomial(400, 0.25))
        cc = int(rng.binomial(400, 0.25))
        if tests.z_test_proportions(ct, 400, cc, 400, alpha=0.05).significant:
            false_positives += 1
    fpr = false_positives / n_sims
    assert 0.03 <= fpr <= 0.07, f"Proportion z-test Type I error {fpr:.3f}"


def test_achieved_power_matches_power_analysis_prediction() -> None:
    """AR-3.4: Empirical power at PowerAnalysis sample size (d=0.5, power=0.80) matches ~80%."""
    pa = PowerAnalysis()
    n = pa.calculate_sample_size(
        effect_size=0.50, alpha=0.05, power=0.80, test_type="t_test"
    ).sample_size_per_group
    rng = np.random.default_rng(77)
    tests = StatisticalTests()
    detections = 0
    n_sims = 600
    for _ in range(n_sims):
        t = rng.normal(0.50, 1.0, n)
        c = rng.normal(0.0, 1.0, n)
        if tests.welch_t_test(t.tolist(), c.tolist(), alpha=0.05).significant:
            detections += 1
    empirical_power = detections / n_sims
    assert 0.74 <= empirical_power <= 0.86, f"Empirical power {empirical_power:.3f}, expected ~0.80"
