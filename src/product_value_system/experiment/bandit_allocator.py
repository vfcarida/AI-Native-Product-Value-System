"""Multi-armed bandit allocation algorithms for adaptive experimentation (W6-02)."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Any, Literal

BanditAlgorithmKind = Literal["thompson_sampling", "ucb1", "epsilon_greedy"]
RewardKind = Literal["binary", "continuous"]
DecayScheduleKind = Literal["none", "linear", "exponential"]


@dataclass
class ArmState:
    """Running statistics for a single bandit arm."""

    arm_id: str
    successes: int = 0
    failures: int = 0
    mean_reward: float = 0.0
    allocation_count: int = 0
    total_reward: float = 0.0
    sum_sq_reward: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``ArmState`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "arm_id": self.arm_id,
            "successes": self.successes,
            "failures": self.failures,
            "mean_reward": round(self.mean_reward, 6),
            "allocation_count": self.allocation_count,
            "total_reward": round(self.total_reward, 6),
        }


@dataclass
class BanditState:
    """Snapshot of overall multi-armed bandit state for diagnostics and MLflow logging."""

    arms: list[ArmState]
    cumulative_regret: float
    total_rounds: int
    algorithm: str
    allocation_proportions: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``BanditState`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "algorithm": self.algorithm,
            "total_rounds": self.total_rounds,
            "cumulative_regret": round(self.cumulative_regret, 6),
            "allocation_proportions": {
                k: round(v, 6) for k, v in self.allocation_proportions.items()
            },
            "arms": [a.to_dict() for a in self.arms],
        }


class BanditAllocator:
    """
    Low-latency (<1ms) multi-armed bandit allocator supporting:
    - **Thompson Sampling**: Beta-Binomial (binary rewards) & Gaussian NIG (continuous rewards)
    - **UCB1**: Frequentist upper confidence bound with configurable exploration parameter
    - **Epsilon-Greedy**: Constant, linear-decay, or exponential-decay exploration
    - **Delayed rewards**: Pending observation buffer resolved asynchronously
    """

    def __init__(
        self,
        arm_ids: list[str],
        algorithm: BanditAlgorithmKind = "thompson_sampling",
        epsilon: float = 0.10,
        *,
        reward_type: RewardKind = "binary",
        prior_alpha: float = 1.0,
        prior_beta: float = 1.0,
        exploration_parameter: float = 1.0,
        final_epsilon: float = 0.05,
        decay_schedule: DecayScheduleKind = "none",
        decay_rounds: int = 1000,
        optimal_reward: float | None = None,
        seed: int | None = None,
    ) -> None:
        if len(arm_ids) < 2:
            raise ValueError(f"BanditAllocator requires at least 2 arms, got {len(arm_ids)}")
        if len(set(arm_ids)) != len(arm_ids):
            raise ValueError("arm_ids must be unique")
        if algorithm not in ("thompson_sampling", "ucb1", "epsilon_greedy"):
            raise ValueError(f"Unsupported bandit algorithm: {algorithm!r}")
        if not (0.0 <= epsilon <= 1.0):
            raise ValueError(f"epsilon must be in [0, 1], got {epsilon}")
        if not (0.0 <= final_epsilon <= epsilon):
            raise ValueError(f"final_epsilon ({final_epsilon}) must be in [0, epsilon={epsilon}]")
        if prior_alpha <= 0.0 or prior_beta <= 0.0:
            raise ValueError("prior_alpha and prior_beta must be strictly positive")
        if exploration_parameter <= 0.0:
            raise ValueError("exploration_parameter must be strictly positive")

        self.arm_ids = list(arm_ids)
        self.algorithm: BanditAlgorithmKind = algorithm
        self.initial_epsilon = float(epsilon)
        self.final_epsilon = float(final_epsilon)
        self.decay_schedule: DecayScheduleKind = decay_schedule
        self.decay_rounds = max(1, int(decay_rounds))
        self.reward_type: RewardKind = reward_type
        self.prior_alpha = float(prior_alpha)
        self.prior_beta = float(prior_beta)
        self.exploration_parameter = float(exploration_parameter)
        self.optimal_reward = float(optimal_reward) if optimal_reward is not None else None

        self._rng = random.Random(seed)
        self._arms: dict[str, ArmState] = {aid: ArmState(arm_id=aid) for aid in self.arm_ids}
        self._total_rounds = 0
        self._total_observed_reward = 0.0
        self._cumulative_regret = 0.0
        self._delayed_buffer: dict[str, str] = {}

    @property
    def current_epsilon(self) -> float:
        """Effective exploration rate under the configured epsilon decay schedule."""
        if self.decay_schedule == "none":
            return self.initial_epsilon
        frac = min(1.0, self._total_rounds / float(self.decay_rounds))
        if self.decay_schedule == "linear":
            return self.initial_epsilon - frac * (self.initial_epsilon - self.final_epsilon)
        # Exponential decay from initial_epsilon down to final_epsilon
        if self.initial_epsilon <= 0.0:
            return 0.0
        ratio = max(1e-6, self.final_epsilon / self.initial_epsilon)
        return float(max(self.final_epsilon, self.initial_epsilon * (ratio**frac)))

    @property
    def pending_delayed_count(self) -> int:
        """Number of buffered allocations awaiting delayed reward resolution."""
        return len(self._delayed_buffer)

    def select_arm(self) -> str:
        """Select next arm in <1ms using the configured bandit algorithm."""
        if self.algorithm == "thompson_sampling":
            return self._select_thompson()
        if self.algorithm == "ucb1":
            return self._select_ucb1()
        return self._select_epsilon_greedy()

    def _select_thompson(self) -> str:
        best_arm = self.arm_ids[0]
        best_sample = -float("inf")
        rng = self._rng
        if self.reward_type == "binary":
            a0 = self.prior_alpha
            b0 = self.prior_beta
            for aid in self.arm_ids:
                st = self._arms[aid]
                sample = rng.betavariate(a0 + st.successes, b0 + st.failures)
                if sample > best_sample:
                    best_sample = sample
                    best_arm = aid
            return best_arm

        # Gaussian Thompson Sampling with Normal-Inverse-Gamma conjugate posterior
        for aid in self.arm_ids:
            if self._arms[aid].allocation_count == 0:
                return aid
        for aid in self.arm_ids:
            st = self._arms[aid]
            n = st.allocation_count
            ss = max(0.0, st.sum_sq_reward - (st.total_reward**2) / n)
            var_est = (1.0 + ss) / (n + 1.0)
            sd = math.sqrt(max(1e-9, var_est / n))
            sample = rng.gauss(st.mean_reward, sd)
            if sample > best_sample:
                best_sample = sample
                best_arm = aid
        return best_arm

    def _select_ucb1(self) -> str:
        # Force initial exploration of every unpulled arm
        for aid in self.arm_ids:
            if self._arms[aid].allocation_count == 0:
                return aid

        log_t = math.log(max(2, self._total_rounds))
        c = self.exploration_parameter
        best_arm = self.arm_ids[0]
        best_score = -float("inf")
        for aid in self.arm_ids:
            st = self._arms[aid]
            bonus = c * math.sqrt(2.0 * log_t / st.allocation_count)
            score = st.mean_reward + bonus
            if score > best_score:
                best_score = score
                best_arm = aid
        return best_arm

    def _select_epsilon_greedy(self) -> str:
        if self._rng.random() < self.current_epsilon:
            return self._rng.choice(self.arm_ids)
        # Exploit arm with highest empirical mean (break ties randomly)
        best_val = max(self._arms[aid].mean_reward for aid in self.arm_ids)
        best_arms = [aid for aid in self.arm_ids if self._arms[aid].mean_reward >= best_val - 1e-12]
        return self._rng.choice(best_arms)

    def update(self, arm_id: str, reward: float) -> None:
        """Record an observed reward for ``arm_id`` and update posterior & cumulative regret."""
        if arm_id not in self._arms:
            raise ValueError(f"Unrecognized arm_id {arm_id!r}; expected one of {self.arm_ids}")
        if not math.isfinite(reward):
            raise ValueError(f"reward must be finite, got {reward}")
        if self.reward_type == "binary" and not (0.0 <= reward <= 1.0):
            raise ValueError(
                f"Binary reward must be in [0, 1], got {reward}. "
                "Use reward_type='continuous' for unbounded metrics."
            )

        st = self._arms[arm_id]
        st.allocation_count += 1
        st.total_reward += float(reward)
        st.sum_sq_reward += float(reward) ** 2
        st.mean_reward = st.total_reward / st.allocation_count
        if self.reward_type == "binary":
            if reward >= 0.5:
                st.successes += 1
            else:
                st.failures += 1

        self._total_rounds += 1
        self._total_observed_reward += float(reward)
        ref_best = (
            self.optimal_reward
            if self.optimal_reward is not None
            else max(a.mean_reward for a in self._arms.values())
        )
        self._cumulative_regret = max(
            0.0,
            self._total_rounds * ref_best - self._total_observed_reward,
        )

    def enqueue_delayed_reward(self, event_id: str, arm_id: str) -> None:
        """Buffer an allocation awaiting delayed reward observation (FR-5.6)."""
        if arm_id not in self._arms:
            raise ValueError(f"Unrecognized arm_id {arm_id!r}; expected one of {self.arm_ids}")
        if not event_id:
            raise ValueError("event_id must be non-empty")
        self._delayed_buffer[event_id] = arm_id

    def resolve_delayed_reward(self, event_id: str, reward: float) -> str:
        """Apply a delayed reward once observed and remove it from the pending buffer."""
        if event_id not in self._delayed_buffer:
            raise KeyError(f"Unknown delayed reward event_id: {event_id!r}")
        arm_id = self._delayed_buffer.pop(event_id)
        self.update(arm_id, reward)
        return arm_id

    def get_state(self) -> BanditState:
        """Return an immutable-style snapshot of current arm counts, proportions, and regret."""
        total = max(1, self._total_rounds)
        proportions = {
            aid: self._arms[aid].allocation_count / float(total) if self._total_rounds > 0 else 0.0
            for aid in self.arm_ids
        }
        arm_copies = [
            ArmState(
                arm_id=st.arm_id,
                successes=st.successes,
                failures=st.failures,
                mean_reward=st.mean_reward,
                allocation_count=st.allocation_count,
                total_reward=st.total_reward,
                sum_sq_reward=st.sum_sq_reward,
            )
            for st in (self._arms[aid] for aid in self.arm_ids)
        ]
        return BanditState(
            arms=arm_copies,
            cumulative_regret=self._cumulative_regret,
            total_rounds=self._total_rounds,
            algorithm=self.algorithm,
            allocation_proportions=proportions,
        )

    def get_convergence_diagnostics(self) -> dict[str, Any]:
        """Compute convergence diagnostics: arm share, regret rate, and theoretical bound."""
        state = self.get_state()
        if state.total_rounds == 0:
            return {
                "best_arm": self.arm_ids[0],
                "best_arm_allocation_share": 0.0,
                "regret_rate": 0.0,
                "theoretical_ts_bound": 0.0,
                "converged": False,
                "pending_delayed_rewards": self.pending_delayed_count,
            }
        best_arm_state = max(state.arms, key=lambda a: a.mean_reward)
        best_share = state.allocation_proportions[best_arm_state.arm_id]
        k = len(self.arm_ids)
        t = state.total_rounds
        # Standard O(sqrt(K * T * log T)) scaling envelope (Agrawal & Goyal, 2012)
        ts_bound = math.sqrt(k * t * max(1.0, math.log(t)))
        return {
            "best_arm": best_arm_state.arm_id,
            "best_arm_allocation_share": round(best_share, 4),
            "regret_rate": round(state.cumulative_regret / t, 6),
            "theoretical_ts_bound": round(ts_bound, 4),
            "converged": best_share >= 0.60 and t >= 500,
            "pending_delayed_rewards": self.pending_delayed_count,
        }


__all__ = [
    "ArmState",
    "BanditAlgorithmKind",
    "BanditAllocator",
    "BanditState",
    "DecayScheduleKind",
    "RewardKind",
]
