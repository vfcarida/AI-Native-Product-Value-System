"""Unit and convergence tests for W6-02 BanditAllocator (30+ tests)."""

from __future__ import annotations

import math

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from product_value_system.experiment.bandit_allocator import (
    BanditAllocator,
    BanditState,
)


class TestThompsonSampling:
    def test_binary_thompson_sampling_converges_and_bounds_regret(self) -> None:
        """AR-4: Converges to optimal arm (>90% late allocation) with sub-linear regret."""
        rng = np.random.default_rng(42)
        true_rates = {"A": 0.20, "B": 0.30, "C": 0.15}
        bandit = BanditAllocator(
            arm_ids=["A", "B", "C"],
            algorithm="thompson_sampling",
            optimal_reward=0.30,
            seed=42,
        )
        late_b = 0
        for rnd in range(5000):
            arm = bandit.select_arm()
            reward = 1.0 if rng.random() < true_rates[arm] else 0.0
            bandit.update(arm, reward)
            if rnd >= 4000 and arm == "B":
                late_b += 1

        state = bandit.get_state()
        assert isinstance(state, BanditState)
        assert state.total_rounds == 5000
        assert state.allocation_proportions["B"] > 0.75
        assert late_b / 1000.0 > 0.90

        diag = bandit.get_convergence_diagnostics()
        assert diag["best_arm"] == "B"
        assert diag["converged"] is True
        # Regret within theoretical O(sqrt(K * T * log T)) scaling envelope
        assert state.cumulative_regret < diag["theoretical_ts_bound"] * 1.10

    def test_gaussian_thompson_sampling_continuous_rewards(self) -> None:
        rng = np.random.default_rng(123)
        means = {"low": 5.0, "high": 9.0}
        bandit = BanditAllocator(
            arm_ids=["low", "high"],
            algorithm="thompson_sampling",
            reward_type="continuous",
            optimal_reward=9.0,
            seed=123,
        )
        for _ in range(1000):
            arm = bandit.select_arm()
            bandit.update(arm, float(rng.normal(means[arm], 1.5)))
        state = bandit.get_state()
        assert state.allocation_proportions["high"] > 0.85


class TestUCB1AndEpsilonGreedy:
    def test_ucb1_forces_initial_exploration_of_all_arms(self) -> None:
        bandit = BanditAllocator(arm_ids=["A", "B", "C"], algorithm="ucb1", seed=1)
        first_three = []
        for _ in range(3):
            arm = bandit.select_arm()
            first_three.append(arm)
            bandit.update(arm, 0.5)
        assert set(first_three) == {"A", "B", "C"}

    def test_ucb1_converges_to_best_arm(self) -> None:
        rng = np.random.default_rng(7)
        true_rates = {"A": 0.15, "B": 0.35}
        bandit = BanditAllocator(
            arm_ids=["A", "B"],
            algorithm="ucb1",
            exploration_parameter=0.5,
            optimal_reward=0.35,
            seed=7,
        )
        for _ in range(3000):
            arm = bandit.select_arm()
            reward = 1.0 if rng.random() < true_rates[arm] else 0.0
            bandit.update(arm, reward)
        state = bandit.get_state()
        assert state.allocation_proportions["B"] > 0.70

    @pytest.mark.parametrize("schedule", ["none", "linear", "exponential"])
    def test_epsilon_greedy_schedules_and_convergence(self, schedule: str) -> None:
        rng = np.random.default_rng(19)
        true_rates = {"A": 0.10, "B": 0.40}
        bandit = BanditAllocator(
            arm_ids=["A", "B"],
            algorithm="epsilon_greedy",
            epsilon=0.30,
            final_epsilon=0.05,
            decay_schedule=schedule,  # type: ignore[arg-type]
            decay_rounds=500,
            seed=19,
        )
        eps_start = bandit.current_epsilon
        for _ in range(1500):
            arm = bandit.select_arm()
            reward = 1.0 if rng.random() < true_rates[arm] else 0.0
            bandit.update(arm, reward)
        eps_end = bandit.current_epsilon
        if schedule == "none":
            assert eps_end == pytest.approx(eps_start)
        else:
            assert eps_end < eps_start
            assert eps_end == pytest.approx(0.05, abs=1e-4)
        assert bandit.get_state().allocation_proportions["B"] > 0.70


class TestDelayedRewardsAndDiagnostics:
    def test_delayed_reward_buffer_lifecycle(self) -> None:
        bandit = BanditAllocator(arm_ids=["control", "variant"], seed=1)
        bandit.enqueue_delayed_reward("evt-1", "variant")
        bandit.enqueue_delayed_reward("evt-2", "control")
        assert bandit.pending_delayed_count == 2

        arm = bandit.resolve_delayed_reward("evt-1", 1.0)
        assert arm == "variant"
        assert bandit.pending_delayed_count == 1
        assert bandit.get_state().total_rounds == 1

        with pytest.raises(KeyError):
            bandit.resolve_delayed_reward("missing-evt", 1.0)
        with pytest.raises(ValueError):
            bandit.enqueue_delayed_reward("evt-3", "unknown_arm")
        with pytest.raises(ValueError):
            bandit.enqueue_delayed_reward("", "control")

    def test_empty_bandit_diagnostics_and_serialization(self) -> None:
        bandit = BanditAllocator(arm_ids=["A", "B"], seed=1)
        diag = bandit.get_convergence_diagnostics()
        assert diag["converged"] is False
        assert diag["regret_rate"] == 0.0
        state_dict = bandit.get_state().to_dict()
        assert state_dict["algorithm"] == "thompson_sampling"
        assert len(state_dict["arms"]) == 2


class TestBanditValidationErrorsAndProperties:
    @pytest.mark.parametrize(
        "kwargs",
        [
            {"arm_ids": ["only_one"]},
            {"arm_ids": ["dup", "dup"]},
            {"arm_ids": ["A", "B"], "algorithm": "bad_algo"},
            {"arm_ids": ["A", "B"], "epsilon": 1.5},
            {"arm_ids": ["A", "B"], "epsilon": 0.1, "final_epsilon": 0.2},
            {"arm_ids": ["A", "B"], "prior_alpha": 0.0},
            {"arm_ids": ["A", "B"], "exploration_parameter": 0.0},
        ],
    )
    def test_invalid_init_raises(self, kwargs: dict[str, object]) -> None:
        with pytest.raises(ValueError):
            BanditAllocator(**kwargs)  # type: ignore[arg-type]

    def test_update_errors_eh41_eh42(self) -> None:
        bandit = BanditAllocator(arm_ids=["A", "B"], reward_type="binary")
        with pytest.raises(ValueError, match="Unrecognized arm_id"):
            bandit.update("C", 1.0)
        with pytest.raises(ValueError, match="Binary reward"):
            bandit.update("A", 1.5)
        with pytest.raises(ValueError, match="Binary reward"):
            bandit.update("A", -0.1)
        with pytest.raises(ValueError, match="finite"):
            bandit.update("A", math.nan)

    @settings(max_examples=15, deadline=None)
    @given(
        algo=st.sampled_from(["thompson_sampling", "ucb1", "epsilon_greedy"]),
        seed=st.integers(min_value=0, max_value=10_000),
    )
    def test_hypothesis_bandit_allocation_proportions_sum_to_one(
        self,
        algo: str,
        seed: int,
    ) -> None:
        bandit = BanditAllocator(arm_ids=["A", "B", "C"], algorithm=algo, seed=seed)  # type: ignore[arg-type]
        for i in range(60):
            arm = bandit.select_arm()
            bandit.update(arm, 1.0 if (i % 3 == 0) else 0.0)
        state = bandit.get_state()
        assert state.total_rounds == 60
        assert sum(state.allocation_proportions.values()) == pytest.approx(1.0, abs=1e-6)
        assert state.cumulative_regret >= 0.0
