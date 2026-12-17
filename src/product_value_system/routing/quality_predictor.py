"""Calibrated output quality predictor for model/task routing pairs (W6-04 / FR-2)."""

from __future__ import annotations

import math
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from product_value_system.routing.model_registry import ModelRegistry
from product_value_system.routing.types import (
    ComplexityAnalysis,
    ComplexityTier,
    QualityPrediction,
)

_TIER_RANK: dict[ComplexityTier, int] = {
    ComplexityTier.SIMPLE: 0,
    ComplexityTier.MEDIUM: 1,
    ComplexityTier.COMPLEX: 2,
}

_HARD_DOMAINS: frozenset[str] = frozenset({"math", "coding", "reasoning"})


@dataclass
class _HistoryStats:
    count: int = 0
    total_quality: float = 0.0
    total_sq: float = 0.0

    @property
    def mean(self) -> float:
        """Return the mean attribute for ``_HistoryStats``.

        Returns:
            float: Computed result of ``mean``.
        """
        return self.total_quality / self.count if self.count > 0 else 0.0


class QualityPredictor:
    """
    Fast (<3ms) Bayesian-shrunk quality estimator for ``(model, complexity_tier, domain)`` pairs.

    Blends calibrated benchmark priors from :class:`ModelRegistry` with observed online
    production quality scores, producing calibrated confidence intervals that narrow with
    sample size and wider intervals for cold-start models.
    """

    def __init__(
        self,
        model_registry: ModelRegistry | None = None,
        *,
        prior_strength: float = 3.0,
        established_prior_samples: int = 25,
        cold_start_quality: float = 0.72,
        domain_requirements: Mapping[str, float] | None = None,
        complexity_requirements: Mapping[str, float] | None = None,
        default_min_quality: float = 0.80,
    ) -> None:
        self.registry = model_registry or ModelRegistry()
        self.prior_strength = max(0.5, float(prior_strength))
        self.established_prior_samples = max(1, int(established_prior_samples))
        self.cold_start_quality = max(0.0, min(1.0, float(cold_start_quality)))
        self.default_min_quality = max(0.0, min(1.0, float(default_min_quality)))
        self.domain_requirements: dict[str, float] = (
            {k.lower(): float(v) for k, v in domain_requirements.items()}
            if domain_requirements is not None
            else {
                "coding": 0.85,
                "math": 0.90,
                "reasoning": 0.80,
                "creative": 0.70,
                "extraction": 0.90,
            }
        )
        self.complexity_requirements: dict[str, float] = (
            {k.lower(): float(v) for k, v in complexity_requirements.items()}
            if complexity_requirements is not None
            else {
                "simple": 0.75,
                "medium": 0.80,
                "complex": 0.85,
            }
        )
        self._lock = threading.RLock()
        self._history: dict[tuple[str, str, str], _HistoryStats] = {}

    @staticmethod
    def _history_key(model: str, tier: ComplexityTier, domain: str) -> tuple[str, str, str]:
        return (model, tier.value, (domain or "general").strip().lower() or "general")

    def resolve_min_quality(
        self,
        complexity: ComplexityAnalysis,
        explicit_min_quality: float | None = None,
    ) -> float:
        """Resolve effective quality threshold from explicit override or domain/tier policies."""
        if explicit_min_quality is not None:
            return max(0.0, min(1.0, float(explicit_min_quality)))
        dom_req = self.domain_requirements.get(complexity.domain.lower())
        tier_req = self.complexity_requirements.get(complexity.tier.value)
        if dom_req is not None and tier_req is not None:
            return max(dom_req, tier_req)
        if dom_req is not None:
            return dom_req
        if tier_req is not None:
            return tier_req
        return self.default_min_quality

    def _prior_quality(self, model: str, complexity: ComplexityAnalysis) -> tuple[float, int]:
        meta = self.registry.get_model(model)
        if meta is None:
            # Cold-start unknown model: conservative estimate, zero historical samples
            return self.cold_start_quality, 0

        domain = (complexity.domain or "general").strip().lower()
        base_q = meta.quality_for_domain(domain)

        model_rank = _TIER_RANK[meta.complexity_tier]
        task_rank = _TIER_RANK[complexity.tier]
        gap = task_rank - model_rank

        if gap <= 0:
            # Adequate or over-provisioned model for this task complexity
            adjustment = 0.03 if complexity.tier == ComplexityTier.SIMPLE else 0.0
        elif gap == 1:
            adjustment = -0.08 - (0.04 if domain in _HARD_DOMAINS else 0.0)
        else:
            # SIMPLE model asked to solve a COMPLEX task
            adjustment = -0.18 - (0.06 if domain in _HARD_DOMAINS else 0.0)

        # Mild continuous score sensitivity inside the tier
        score_delta = (complexity.score - 50.0) / 1000.0
        if gap > 0:
            adjustment -= max(0.0, score_delta)

        adjusted = max(0.10, min(0.99, base_q + adjustment))
        return adjusted, self.established_prior_samples

    def predict(
        self,
        model: str,
        complexity: ComplexityAnalysis,
        min_quality: float = 0.80,
    ) -> QualityPrediction:
        """Predict output quality, 95% confidence interval, and threshold compliance (<3ms)."""
        prior_q, prior_n = self._prior_quality(model, complexity)
        hkey = self._history_key(model, complexity.tier, complexity.domain)

        with self._lock:
            stats = self._history.get(hkey)
            obs_n = stats.count if stats is not None else 0
            obs_mean = stats.mean if stats is not None else 0.0

        if obs_n > 0:
            # Shrinkage toward benchmark prior; rapidly adapts as observations accumulate
            weight_prior = self.prior_strength if prior_n > 0 else 1.0
            predicted = (weight_prior * prior_q + obs_n * obs_mean) / (weight_prior + obs_n)
        else:
            predicted = prior_q

        predicted = max(0.0, min(1.0, predicted))
        effective_n = prior_n + obs_n

        # Calibrated 95% confidence interval: wide for cold-start, narrow with more samples
        if effective_n <= 0:
            half_width = 0.25
        else:
            se = math.sqrt(max(0.01, predicted * (1.0 - predicted)) / float(effective_n))
            half_width = min(0.25, max(0.015, 1.96 * se))

        lower = max(0.0, round(predicted - half_width, 4))
        upper = min(1.0, round(predicted + half_width, 4))
        pred_rounded = round(predicted, 4)

        return QualityPrediction(
            model=model,
            predicted_quality=pred_rounded,
            confidence_interval=(lower, upper),
            sample_size=effective_n,
            meets_threshold=pred_rounded >= float(min_quality),
        )

    def predict_batch(
        self,
        models: Sequence[str],
        complexity: ComplexityAnalysis,
        min_quality: float = 0.80,
    ) -> dict[str, QualityPrediction]:
        """Predict output quality across all candidate models."""
        return {
            model: self.predict(model, complexity, min_quality=min_quality) for model in models
        }

    def update_history(
        self,
        model: str,
        complexity_tier: ComplexityTier,
        domain: str,
        quality_score: float,
    ) -> None:
        """Incorporate observed production quality score into historical statistics (FR-2.2)."""
        q = max(0.0, min(1.0, float(quality_score)))
        hkey = self._history_key(model, complexity_tier, domain)
        with self._lock:
            stats = self._history.get(hkey)
            if stats is None:
                stats = _HistoryStats()
                self._history[hkey] = stats
            stats.count += 1
            stats.total_quality += q
            stats.total_sq += q * q

    def get_history_summary(self) -> dict[str, dict[str, Any]]:
        """Export recorded online quality history for observability and debugging."""
        with self._lock:
            return {
                f"{m}:{t}:{d}": {
                    "samples": s.count,
                    "mean_quality": round(s.mean, 4),
                }
                for (m, t, d), s in self._history.items()
            }


__all__ = ["QualityPredictor"]
