"""Performance benchmarks for W6-02 Experiment Design Framework (NFR-1.1..1.4)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import pytest

from product_value_system.experiment.bandit_allocator import BanditAllocator
from product_value_system.experiment.power_analysis import PowerAnalysis
from product_value_system.experiment.statistical_tests import StatisticalTests
from product_value_system.experiment.stratified_sampler import StratifiedSampler, StratumDefinition


@pytest.mark.benchmark
def test_benchmark_power_analysis_under_10ms(benchmark: Any) -> None:
    """NFR-1.1: Single power analysis scenario completes in < 10ms."""
    pa = PowerAnalysis()
    res = benchmark(
        lambda: pa.calculate_sample_size(
            effect_size=0.50,
            alpha=0.05,
            power=0.80,
            test_type="t_test",
        )
    )
    assert res.sample_size_per_group == 64
    if benchmark.stats is not None:
        assert benchmark.stats["mean"] < 0.010


@pytest.mark.benchmark
def test_benchmark_stratified_sampling_1m_users_under_1s(benchmark: Any) -> None:
    """NFR-1.2: Stratified sampling of 1,000,000 users completes in < 1.0 second."""
    rng = np.random.default_rng(42)
    data = pd.DataFrame(
        {
            "user_id": np.arange(1_000_000, dtype=np.int64),
            "segment": rng.choice(["new", "existing"], size=1_000_000),
        }
    )
    sampler = StratifiedSampler()
    strata = [StratumDefinition(name="segment", column="segment")]

    treat, ctrl, plan = benchmark(lambda: sampler.sample(data=data, strata=strata, seed=42))
    assert len(treat) + len(ctrl) == 1_000_000
    assert plan.is_balanced is True
    if benchmark.stats is not None:
        assert benchmark.stats["mean"] < 1.0


@pytest.mark.benchmark
def test_benchmark_statistical_test_under_5ms(benchmark: Any) -> None:
    """NFR-1.3: Welch's t-test on 20K samples completes in < 5ms."""
    rng = np.random.default_rng(7)
    t = rng.normal(5.2, 1.0, 10_000)
    c = rng.normal(5.0, 1.0, 10_000)
    tests = StatisticalTests()

    res = benchmark(lambda: tests.welch_t_test(t, c))
    assert res.significant is True
    if benchmark.stats is not None:
        assert benchmark.stats["mean"] < 0.005


@pytest.mark.benchmark
def test_benchmark_bandit_arm_selection_under_1ms(benchmark: Any) -> None:
    """NFR-1.4: Bandit arm selection completes in < 1ms for real-time serving."""
    rng = np.random.default_rng(42)
    bandit = BanditAllocator(arm_ids=["A", "B", "C"], algorithm="thompson_sampling", seed=42)
    for _ in range(100):
        arm = bandit.select_arm()
        bandit.update(arm, 1.0 if rng.random() < 0.3 else 0.0)

    selected = benchmark(bandit.select_arm)
    assert selected in {"A", "B", "C"}
    if benchmark.stats is not None:
        assert benchmark.stats["mean"] < 0.001
