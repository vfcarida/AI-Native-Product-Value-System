"""
Contextual Bandit ML Model Router closing the online FinOps cost x quality
feedback loop (EVO-P3-11).

Uses Upper Confidence Bound (UCB1) partitioned by ``(complexity_tier, task_type)``
context buckets, optimizing a composite reward:

    reward = quality_score - cost_weight * normalized_cost - latency_weight * normalized_latency

Cold-start candidates are explored deterministically before converging onto the
highest-utility model for each task context.
"""

from __future__ import annotations

import json
import logging
import math
import os
import random
import threading
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from product_value_system.routing.types import BanditContext, BanditState

logger = logging.getLogger(__name__)


class _StdlibRng:
    """Pure-stdlib RNG adapter matching numpy's ``Generator`` methods used by the bandit."""

    def __init__(self, seed: int | None = None) -> None:
        self._rand = random.Random(seed)

    def random(self) -> float:
        """Return a uniform float in [0.0, 1.0)."""
        return self._rand.random()

    def integers(self, low: int, high: int) -> int:
        """Return a random integer in [low, high)."""
        return self._rand.randrange(low, high)

    def beta(self, alpha: float, beta: float) -> float:
        """Sample from Beta(alpha, beta)."""
        return self._rand.betavariate(alpha, beta)


@dataclass
class ArmStats:
    """Online empirical statistics for a single (context, model) arm."""

    context_key: str
    model_id: str
    pulls: int = 0
    total_reward: float = 0.0
    total_quality: float = 0.0
    total_cost_usd: float = 0.0
    total_latency_ms: float = 0.0

    @property
    def mean_reward(self) -> float:
        """Return the mean reward attribute for ``ArmStats``.

        Returns:
            float: Computed result of ``mean_reward``.
        """
        return self.total_reward / self.pulls if self.pulls > 0 else 0.0

    @property
    def avg_quality(self) -> float:
        """Return the avg quality attribute for ``ArmStats``.

        Returns:
            float: Computed result of ``avg_quality``.
        """
        return self.total_quality / self.pulls if self.pulls > 0 else 0.0

    @property
    def avg_cost_usd(self) -> float:
        """Return the avg cost usd attribute for ``ArmStats``.

        Returns:
            float: Computed result of ``avg_cost_usd``.
        """
        return self.total_cost_usd / self.pulls if self.pulls > 0 else 0.0

    @property
    def avg_latency_ms(self) -> float:
        """Return the avg latency ms attribute for ``ArmStats``.

        Returns:
            float: Computed result of ``avg_latency_ms``.
        """
        return self.total_latency_ms / self.pulls if self.pulls > 0 else 0.0

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``ArmStats`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "context_key": self.context_key,
            "model_id": self.model_id,
            "pulls": self.pulls,
            "mean_reward": round(self.mean_reward, 4),
            "avg_quality": round(self.avg_quality, 4),
            "avg_cost_usd": round(self.avg_cost_usd, 6),
            "avg_latency_ms": round(self.avg_latency_ms, 2),
        }


@dataclass(frozen=True)
class BanditSelection:
    """Result of contextual bandit model ranking."""

    selected_model: str
    ranked_models: list[str]
    ucb_scores: dict[str, float]
    context_key: str
    was_exploration: bool


class ContextualBanditRouter:
    """
    Thread-safe UCB1 contextual bandit balancing LLM quality, USD cost, and latency.
    """

    def __init__(
        self,
        *,
        exploration_weight: float = 0.35,
        cost_penalty_weight: float = 0.25,
        latency_penalty_weight: float = 0.05,
        reference_cost_usd: float = 0.05,
        reference_latency_ms: float = 5000.0,
    ) -> None:
        self.exploration_weight = max(0.0, float(exploration_weight))
        self.cost_penalty_weight = max(0.0, float(cost_penalty_weight))
        self.latency_penalty_weight = max(0.0, float(latency_penalty_weight))
        self.reference_cost_usd = max(1e-6, float(reference_cost_usd))
        self.reference_latency_ms = max(1.0, float(reference_latency_ms))
        self._lock = threading.RLock()
        self._arms: dict[str, dict[str, ArmStats]] = {}

    @staticmethod
    def make_context_key(tier: str, task_type: str | None = None) -> str:
        """Execute make context key for ``ContextualBanditRouter``.

        Args:
            tier: Input value for tier.
            task_type: Input value for task type.

        Returns:
            str: Computed result of ``make_context_key``.
        """
        norm_tier = tier.strip().lower() or "medium"
        norm_task = (task_type or "general").strip().lower() or "general"
        return f"{norm_tier}:{norm_task}"

    def compute_reward(
        self,
        *,
        quality_score: float,
        cost_usd: float,
        latency_ms: float = 0.0,
    ) -> float:
        """Compute bounded composite utility reward in [0.0, 1.0]."""
        q = max(0.0, min(1.0, float(quality_score)))
        norm_cost = min(1.0, max(0.0, float(cost_usd)) / self.reference_cost_usd)
        norm_latency = min(1.0, max(0.0, float(latency_ms)) / self.reference_latency_ms)
        raw = q - self.cost_penalty_weight * norm_cost - self.latency_penalty_weight * norm_latency
        return max(0.0, min(1.0, raw))

    @staticmethod
    def _select_cold_start(
        context_key: str,
        candidates: list[str],
        unpulled: list[str],
        ctx_arms: dict[str, ArmStats],
    ) -> BanditSelection:
        """Deterministically explore the first unpulled candidate arm."""
        chosen = unpulled[0]
        unpulled_set = set(unpulled)
        ranked = [chosen] + [m for m in candidates if m != chosen]
        ucb_scores = {
            m: (1.0 if m in unpulled_set else round(ctx_arms[m].mean_reward, 4))
            for m in candidates
        }
        return BanditSelection(
            selected_model=chosen,
            ranked_models=ranked,
            ucb_scores=ucb_scores,
            context_key=context_key,
            was_exploration=True,
        )

    def select_model(
        self,
        context_key: str,
        candidate_models: Sequence[str],
    ) -> BanditSelection:
        """Rank candidate models using UCB1 over observed outcomes in ``context_key``."""
        candidates = list(dict.fromkeys(candidate_models))
        if not candidates:
            raise ValueError("candidate_models must not be empty")

        with self._lock:
            ctx_arms = self._arms.setdefault(context_key, {})
            unpulled = [m for m in candidates if m not in ctx_arms or ctx_arms[m].pulls == 0]
            if unpulled:
                return self._select_cold_start(context_key, candidates, unpulled, ctx_arms)

            total_pulls = sum(ctx_arms[m].pulls for m in candidates)
            log_n = math.log(max(2, total_pulls))
            ucb_scores = {
                model_id: (
                    ctx_arms[model_id].mean_reward
                    + self.exploration_weight * math.sqrt((2.0 * log_n) / ctx_arms[model_id].pulls)
                )
                for model_id in candidates
            }
            ranked = sorted(candidates, key=lambda m: ucb_scores[m], reverse=True)
            best_mean_model = max(candidates, key=lambda m: ctx_arms[m].mean_reward)
            return BanditSelection(
                selected_model=ranked[0],
                ranked_models=ranked,
                ucb_scores={m: round(s, 4) for m, s in ucb_scores.items()},
                context_key=context_key,
                was_exploration=ranked[0] != best_mean_model,
            )

    def record_outcome(
        self,
        context_key: str,
        model_id: str,
        *,
        quality_score: float,
        cost_usd: float,
        latency_ms: float = 0.0,
    ) -> ArmStats:
        """Update online arm statistics after a validated model invocation."""
        reward = self.compute_reward(
            quality_score=quality_score,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
        )
        with self._lock:
            ctx_arms = self._arms.setdefault(context_key, {})
            arm = ctx_arms.get(model_id)
            if arm is None:
                arm = ArmStats(context_key=context_key, model_id=model_id)
                ctx_arms[model_id] = arm
            arm.pulls += 1
            arm.total_reward += reward
            arm.total_quality += max(0.0, min(1.0, float(quality_score)))
            arm.total_cost_usd += max(0.0, float(cost_usd))
            arm.total_latency_ms += max(0.0, float(latency_ms))
            return arm

    def get_stats(self) -> dict[str, dict[str, dict[str, Any]]]:
        """Export snapshot of all learned contextual bandit arms."""
        with self._lock:
            return {
                ctx: {model_id: arm.to_dict() for model_id, arm in arms.items()}
                for ctx, arms in self._arms.items()
            }


@dataclass
class _BetaPosterior:
    alpha: float = 1.0
    beta: float = 1.0
    sample_count: int = 0
    total_quality: float = 0.0

    @property
    def success_rate(self) -> float:
        """Return the success rate attribute for ``_BetaPosterior``.

        Returns:
            float: Computed result of ``success_rate``.
        """
        denom = self.alpha + self.beta
        return self.alpha / denom if denom > 0.0 else 0.5


class ThompsonSamplingRouter:
    """
    Contextual online-learning router using Beta-Bernoulli Thompson Sampling (W6-04 / FR-4).

    Maintains independent Beta(alpha, beta) posteriors per ``(context, model)`` bucket,
    enforces cold-start exploration via ``min_samples_per_model``, supports optional
    epsilon-greedy fallback, atomic JSON state persistence, and rolling regret metrics.
    """

    def __init__(
        self,
        *,
        alpha_prior: float = 1.0,
        beta_prior: float = 1.0,
        quality_threshold: float = 0.80,
        min_samples_per_model: int = 0,
        epsilon_greedy_fallback: float = 0.05,
        include_hour_in_context: bool = False,
        default_models: Sequence[str] | None = None,
        state_file: str | Path | None = None,
        regret_window_requests: int = 1000,
        seed: int | None = None,
    ) -> None:
        if alpha_prior <= 0.0 or beta_prior <= 0.0:
            raise ValueError("Beta priors alpha_prior and beta_prior must be > 0")
        if not (0.0 <= quality_threshold <= 1.0):
            raise ValueError("quality_threshold must be in [0, 1]")
        if min_samples_per_model < 0:
            raise ValueError("min_samples_per_model must be >= 0")
        if not (0.0 <= epsilon_greedy_fallback <= 1.0):
            raise ValueError("epsilon_greedy_fallback must be in [0, 1]")

        self.alpha_prior = float(alpha_prior)
        self.beta_prior = float(beta_prior)
        self.quality_threshold = float(quality_threshold)
        self.min_samples_per_model = int(min_samples_per_model)
        self.epsilon_greedy_fallback = float(epsilon_greedy_fallback)
        self.include_hour_in_context = bool(include_hour_in_context)
        self.default_models: list[str] = list(
            default_models
            or [
                "claude-haiku-4",
                "gpt-3.5-turbo",
                "claude-sonnet-4",
                "gpt-4-turbo",
                "claude-opus-4",
            ]
        )
        self.state_file: Path | None = Path(state_file) if state_file else None
        self.regret_window_requests = max(1, int(regret_window_requests))

        try:
            import numpy as np

            self._rng: Any = np.random.default_rng(seed)
        except ImportError:
            self._rng = _StdlibRng(seed)
        self._lock = threading.RLock()
        self._posteriors: dict[str, dict[str, _BetaPosterior]] = {}
        self._regret_window: deque[float] = deque(maxlen=self.regret_window_requests)
        self._total_selections = 0
        self._exploration_selections = 0

        if self.state_file is not None and self.state_file.is_file():
            self.load_state(self.state_file)

    def _ctx_key(self, context: BanditContext) -> str:
        return context.bucket_key(include_hour=self.include_hour_in_context)

    def _get_or_init_bucket(
        self,
        context: BanditContext,
        models: Sequence[str] | None = None,
    ) -> dict[str, _BetaPosterior]:
        key = self._ctx_key(context)
        bucket = self._posteriors.get(key)
        if bucket is None:
            bucket = {}
            self._posteriors[key] = bucket
        for model in models or self.default_models:
            if model not in bucket:
                bucket[model] = _BetaPosterior(
                    alpha=self.alpha_prior,
                    beta=self.beta_prior,
                )
        return bucket

    def select_model(
        self,
        models: Sequence[str],
        context: BanditContext,
    ) -> str:
        """
        Sample ``theta ~ Beta(alpha, beta)`` for each candidate model and select the winner.

        Enforces cold-start exploration while any candidate has fewer than
        ``min_samples_per_model`` samples, plus optional epsilon-greedy random exploration.
        """
        candidates = list(dict.fromkeys(models))
        if not candidates:
            raise ValueError("models must not be empty")

        with self._lock:
            bucket = self._get_or_init_bucket(context, candidates)
            self._total_selections += 1

            # 1. Cold-start minimum sample exploration guarantee
            if self.min_samples_per_model > 0:
                under_explored = [
                    m for m in candidates if bucket[m].sample_count < self.min_samples_per_model
                ]
                if under_explored:
                    self._exploration_selections += 1
                    return min(under_explored, key=lambda m: (bucket[m].sample_count, m))

            # 2. Optional epsilon-greedy exploration fallback
            if self.epsilon_greedy_fallback > 0.0 and float(self._rng.random()) < (
                self.epsilon_greedy_fallback
            ):
                self._exploration_selections += 1
                idx = int(self._rng.integers(0, len(candidates)))
                return candidates[idx]

            # 3. Beta-Bernoulli Thompson Sampling draw
            best_model = candidates[0]
            best_sample = -1.0
            best_mean_model = max(candidates, key=lambda m: bucket[m].success_rate)
            for model in candidates:
                post = bucket[model]
                sample = float(self._rng.beta(max(1e-6, post.alpha), max(1e-6, post.beta)))
                if sample > best_sample:
                    best_sample = sample
                    best_model = model

            if best_model != best_mean_model:
                self._exploration_selections += 1
            return best_model

    def update(
        self,
        model: str,
        context: BanditContext,
        success: bool,
        quality_score: float | None = None,
        *,
        oracle_reward: float | None = None,
    ) -> BanditState:
        """Update Beta posterior with an observed routing outcome (FR-4.4)."""
        effective_success = bool(success)
        if effective_success and quality_score is not None:
            effective_success = float(quality_score) >= self.quality_threshold

        with self._lock:
            bucket = self._get_or_init_bucket(context, [model])
            post = bucket[model]
            if effective_success:
                post.alpha += 1.0
            else:
                post.beta += 1.0
            post.sample_count += 1
            if quality_score is not None:
                post.total_quality += max(0.0, min(1.0, float(quality_score)))

            observed_reward = (
                max(0.0, min(1.0, float(quality_score)))
                if quality_score is not None
                else (1.0 if effective_success else 0.0)
            )
            best_possible = (
                max(0.0, min(1.0, float(oracle_reward)))
                if oracle_reward is not None
                else max(p.success_rate for p in bucket.values())
            )
            self._regret_window.append(max(0.0, best_possible - observed_reward))

            return BanditState(
                model=model,
                alpha=post.alpha,
                beta=post.beta,
                sample_count=post.sample_count,
                success_rate=post.success_rate,
            )

    def get_state(
        self,
        context: BanditContext,
        models: Sequence[str] | None = None,
    ) -> dict[str, BanditState]:
        """Return current Beta posterior state per model for ``context``."""
        with self._lock:
            bucket = self._get_or_init_bucket(context, models)
            return {
                model: BanditState(
                    model=model,
                    alpha=post.alpha,
                    beta=post.beta,
                    sample_count=post.sample_count,
                    success_rate=post.success_rate,
                )
                for model, post in bucket.items()
            }

    def reset(self, context: BanditContext | None = None) -> None:
        """Reset posterior state for a single context bucket or globally."""
        with self._lock:
            if context is None:
                self._posteriors.clear()
                self._regret_window.clear()
                self._total_selections = 0
                self._exploration_selections = 0
            else:
                self._posteriors.pop(self._ctx_key(context), None)

    def get_metrics(self) -> dict[str, Any]:
        """Return bandit performance metrics: cumulative/mean regret, exploration rate, buckets."""
        with self._lock:
            n_regret = len(self._regret_window)
            cum_regret = sum(self._regret_window)
            exploration_rate = (
                self._exploration_selections / self._total_selections
                if self._total_selections > 0
                else 0.0
            )
            return {
                "total_selections": self._total_selections,
                "exploration_rate": round(exploration_rate, 4),
                "cumulative_regret": round(cum_regret, 4),
                "mean_regret": round(cum_regret / n_regret, 4) if n_regret > 0 else 0.0,
                "context_buckets": len(self._posteriors),
            }

    def save_state(self, path: str | Path | None = None) -> Path:
        """Persist Beta posteriors atomically to JSON (FR-4 / bandit_config.yaml)."""
        target = Path(path) if path is not None else self.state_file
        if target is None:
            raise ValueError("No state_file path configured for ThompsonSamplingRouter.save_state")
        target.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            payload = {
                "alpha_prior": self.alpha_prior,
                "beta_prior": self.beta_prior,
                "posteriors": {
                    ctx_key: {
                        model: {
                            "alpha": post.alpha,
                            "beta": post.beta,
                            "sample_count": post.sample_count,
                            "total_quality": post.total_quality,
                        }
                        for model, post in models.items()
                    }
                    for ctx_key, models in self._posteriors.items()
                },
            }
        tmp = target.with_suffix(target.suffix + f".tmp.{os.getpid()}")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp, target)
        return target

    def load_state(self, path: str | Path | None = None) -> bool:
        """
        Restore Beta posteriors from JSON; recovers safely with uniform priors if corrupt (EH-1.4).
        """
        target = Path(path) if path is not None else self.state_file
        if target is None or not target.is_file():
            return False
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            posteriors_raw = raw.get("posteriors")
            if not isinstance(posteriors_raw, dict):
                raise ValueError("Missing 'posteriors' mapping in bandit state file")
            loaded: dict[str, dict[str, _BetaPosterior]] = {}
            for ctx_key, models_map in posteriors_raw.items():
                if not isinstance(models_map, dict):
                    raise ValueError(f"Invalid bucket for context {ctx_key!r}")
                loaded[str(ctx_key)] = {}
                for model, vals in models_map.items():
                    alpha = float(vals["alpha"])
                    beta = float(vals["beta"])
                    if alpha <= 0.0 or beta <= 0.0:
                        raise ValueError(f"Non-positive Beta parameters for {model!r}")
                    loaded[str(ctx_key)][str(model)] = _BetaPosterior(
                        alpha=alpha,
                        beta=beta,
                        sample_count=max(0, int(vals.get("sample_count", 0))),
                        total_quality=max(0.0, float(vals.get("total_quality", 0.0))),
                    )
            with self._lock:
                self._posteriors = loaded
            return True
        except Exception as exc:  # EH-1.4: corrupt state -> re-initialize with uniform priors
            logger.warning(
                "routing.bandit.state_corrupt path=%s error=%s resetting_to_uniform_priors",
                target,
                exc,
            )
            self.reset()
            return False


__all__ = [
    "ArmStats",
    "BanditContext",
    "BanditSelection",
    "BanditState",
    "ContextualBanditRouter",
    "ThompsonSamplingRouter",
]
