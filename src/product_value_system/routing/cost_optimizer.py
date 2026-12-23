"""Cost optimizer and 3D Pareto frontier solver for W6-04 Advanced Model Routing (FR-3)."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

from product_value_system.routing.model_registry import ModelRegistry
from product_value_system.routing.types import (
    ComplexityAnalysis,
    ComplexityTier,
    CostEstimate,
    NoEligibleModelError,
    ParetoModel,
    QualityPrediction,
)

_EXPECTED_COMPLETION_BY_TIER: dict[ComplexityTier, int] = {
    ComplexityTier.SIMPLE: 180,
    ComplexityTier.MEDIUM: 450,
    ComplexityTier.COMPLEX: 900,
}


def estimate_token_count(text: str) -> int:
    """Fast deterministic token estimator (~4 chars/token, minimum 1)."""
    cleaned = (text or "").strip()
    if not cleaned:
        return 1
    return max(1, int(math.ceil(len(cleaned) / 4.0)))


class CostOptimizer:
    """
    Multi-objective LLM cost optimizer computing the 3D Pareto frontier over
    ``(quality, cost, latency)`` and selecting optimal models under quality, budget,
    and latency constraints.
    """

    def __init__(
        self,
        model_registry: ModelRegistry | None = None,
        *,
        default_completion_tokens: int = 500,
        quality_weight: float = 0.50,
        cost_weight: float = 0.35,
        latency_weight: float = 0.15,
    ) -> None:
        self.registry = model_registry or ModelRegistry()
        self.default_completion_tokens = max(1, int(default_completion_tokens))
        w_sum = max(1e-9, float(quality_weight) + float(cost_weight) + float(latency_weight))
        self.quality_weight = float(quality_weight) / w_sum
        self.cost_weight = float(cost_weight) / w_sum
        self.latency_weight = float(latency_weight) / w_sum

    @staticmethod
    def _fallback_cost_and_latency(model: str) -> tuple[float, float]:
        """Deterministic fallback for unregistered/synthetic models in tests."""
        lower = model.lower()
        tier_rules: tuple[tuple[tuple[str, ...], float, float], ...] = (
            (("cheap", "haiku", "mini", "3.5"), 0.001, 600.0),
            (("mid", "sonnet", "pro"), 0.004, 1500.0),
            (("expensive", "opus", "gpt-4"), 0.015, 3200.0),
        )
        for tokens, cost, latency in tier_rules:
            if any(tok in lower for tok in tokens):
                return cost, latency
        return 0.005, 1500.0

    def _resolve_cost_and_latency(
        self,
        model: str,
        *,
        cost_overrides: Mapping[str, float] | None = None,
        latency_overrides: Mapping[str, float] | None = None,
    ) -> tuple[float, float]:
        meta = self.registry.get_model(model)
        if meta is not None:
            cost_per_1k, latency_ms = meta.cost_per_1k_tokens, meta.latency_p95_ms
        else:
            cost_per_1k, latency_ms = self._fallback_cost_and_latency(model)

        if cost_overrides and model in cost_overrides:
            cost_per_1k = float(cost_overrides[model])
        if latency_overrides and model in latency_overrides:
            latency_ms = float(latency_overrides[model])
        return cost_per_1k, latency_ms

    def estimate_cost(
        self,
        model: str,
        prompt: str,
        expected_completion_tokens: int | None = None,
        *,
        complexity: ComplexityAnalysis | None = None,
    ) -> CostEstimate:
        """Compute expected USD cost: ``(prompt_tokens + completion_tokens) / 1000 * price``."""
        prompt_tokens = estimate_token_count(prompt)
        if expected_completion_tokens is not None:
            completion_tokens = max(0, int(expected_completion_tokens))
        elif complexity is not None:
            completion_tokens = _EXPECTED_COMPLETION_BY_TIER.get(
                complexity.tier, self.default_completion_tokens
            )
        else:
            completion_tokens = self.default_completion_tokens

        total_tokens = prompt_tokens + completion_tokens
        cost_per_1k, _ = self._resolve_cost_and_latency(model)
        estimated_cost = (total_tokens / 1000.0) * cost_per_1k
        return CostEstimate(
            model=model,
            estimated_cost=round(estimated_cost, 6),
            estimated_tokens=total_tokens,
            cost_per_1k_tokens=cost_per_1k,
        )

    @staticmethod
    def _dominates(a: ParetoModel, b: ParetoModel) -> bool:
        """Return ``True`` if model ``a`` Pareto-dominates model ``b`` on (Q↑, C↓, L↓)."""
        at_least_as_good = (
            a.quality >= b.quality and a.cost <= b.cost and a.latency <= b.latency
        )
        strictly_better = (
            a.quality > b.quality or a.cost < b.cost or a.latency < b.latency
        )
        return at_least_as_good and strictly_better

    def compute_pareto_frontier(
        self,
        models: Sequence[str],
        quality_predictions: Mapping[str, QualityPrediction],
        complexity: ComplexityAnalysis,
        *,
        prompt: str = "",
        expected_completion_tokens: int | None = None,
        cost_overrides: Mapping[str, float] | None = None,
        latency_overrides: Mapping[str, float] | None = None,
    ) -> list[ParetoModel]:
        """
        Evaluate candidate models across ``(quality, cost, latency)`` and mark dominated models.

        Returns all evaluated :class:`ParetoModel` instances sorted with non-dominated frontier
        models first (ascending cost).
        """
        candidates: list[ParetoModel] = []
        prompt_tokens = estimate_token_count(prompt) if prompt else 100
        comp_tokens = (
            max(0, int(expected_completion_tokens))
            if expected_completion_tokens is not None
            else _EXPECTED_COMPLETION_BY_TIER.get(complexity.tier, self.default_completion_tokens)
        )
        total_tokens = prompt_tokens + comp_tokens

        for model in models:
            pred = quality_predictions.get(model)
            quality = pred.predicted_quality if pred is not None else 0.75
            cost_per_1k, latency_ms = self._resolve_cost_and_latency(
                model,
                cost_overrides=cost_overrides,
                latency_overrides=latency_overrides,
            )
            est_cost = (total_tokens / 1000.0) * cost_per_1k
            candidates.append(
                ParetoModel(
                    model=model,
                    quality=round(quality, 4),
                    cost=round(est_cost, 6),
                    latency=round(latency_ms, 2),
                    is_dominated=False,
                )
            )

        for i, cand in enumerate(candidates):
            for j, other in enumerate(candidates):
                if i != j and self._dominates(other, cand):
                    cand.is_dominated = True
                    break

        return sorted(candidates, key=lambda p: (p.is_dominated, p.cost, -p.quality, p.latency))

    @staticmethod
    def _filter_models(
        pool: Sequence[ParetoModel],
        *,
        min_quality: float,
        max_latency: float | None,
        max_cost: float | None,
    ) -> list[ParetoModel]:
        out: list[ParetoModel] = []
        for pm in pool:
            if pm.quality < float(min_quality):
                continue
            if max_latency is not None and pm.latency > float(max_latency):
                continue
            if max_cost is not None and pm.cost > float(max_cost):
                continue
            out.append(pm)
        return out

    def _eligible_models(
        self,
        pareto_models: Sequence[ParetoModel],
        *,
        min_quality: float,
        max_latency: float | None,
        max_cost: float | None,
        prefer_frontier: bool = True,
    ) -> list[ParetoModel]:
        frontier_pool = [p for p in pareto_models if not p.is_dominated]
        eligible = (
            self._filter_models(
                frontier_pool,
                min_quality=min_quality,
                max_latency=max_latency,
                max_cost=max_cost,
            )
            if prefer_frontier
            else self._filter_models(
                pareto_models,
                min_quality=min_quality,
                max_latency=max_latency,
                max_cost=max_cost,
            )
        )
        if not eligible and prefer_frontier:
            eligible = self._filter_models(
                pareto_models,
                min_quality=min_quality,
                max_latency=max_latency,
                max_cost=max_cost,
            )
        return eligible

    def select_cheapest(
        self,
        pareto_models: Sequence[ParetoModel],
        min_quality: float = 0.80,
        max_latency: float | None = None,
        max_cost: float | None = None,
        *,
        prefer_frontier: bool = True,
    ) -> str:
        """
        Select the lowest-cost model satisfying quality, latency, and budget constraints (FR-3.3).

        Prefers non-dominated Pareto-frontier models; falls back to all models if none on the
        frontier match, and raises :class:`NoEligibleModelError` when constraints are infeasible.
        """
        if not pareto_models:
            raise NoEligibleModelError("No candidate models supplied to CostOptimizer")

        eligible = self._eligible_models(
            pareto_models,
            min_quality=min_quality,
            max_latency=max_latency,
            max_cost=max_cost,
            prefer_frontier=prefer_frontier,
        )
        if not eligible:
            raise NoEligibleModelError(
                f"No model satisfies constraints: min_quality={min_quality}, "
                f"max_cost={max_cost}, max_latency={max_latency}"
            )

        best = min(eligible, key=lambda p: (p.cost, -p.quality, p.latency, p.model))
        return best.model

    @staticmethod
    def _weighted_utility(
        model: ParetoModel,
        bounds: tuple[float, float, float, float, float, float],
        weights: tuple[float, float, float],
    ) -> float:
        min_q, max_q, min_c, max_c, min_l, max_l = bounds
        qw, cw, lw = weights
        q_norm = (model.quality - min_q) / (max_q - min_q) if max_q > min_q else 1.0
        c_norm = 1.0 - ((model.cost - min_c) / (max_c - min_c)) if max_c > min_c else 1.0
        l_norm = 1.0 - ((model.latency - min_l) / (max_l - min_l)) if max_l > min_l else 1.0
        return qw * q_norm + cw * c_norm + lw * l_norm

    def select_weighted(
        self,
        pareto_models: Sequence[ParetoModel],
        *,
        min_quality: float = 0.80,
        max_latency: float | None = None,
        max_cost: float | None = None,
        quality_weight: float | None = None,
        cost_weight: float | None = None,
        latency_weight: float | None = None,
    ) -> str:
        """
        Select the optimal model on the Pareto frontier using user preference weights (FR-3.4).
        """
        if not pareto_models:
            raise NoEligibleModelError("No candidate models supplied to CostOptimizer")

        qw = self.quality_weight if quality_weight is None else float(quality_weight)
        cw = self.cost_weight if cost_weight is None else float(cost_weight)
        lw = self.latency_weight if latency_weight is None else float(latency_weight)
        w_sum = max(1e-9, qw + cw + lw)
        weights = (qw / w_sum, cw / w_sum, lw / w_sum)

        eligible = self._eligible_models(
            pareto_models,
            min_quality=min_quality,
            max_latency=max_latency,
            max_cost=max_cost,
            prefer_frontier=True,
        )
        if not eligible:
            raise NoEligibleModelError(
                f"No model satisfies Pareto weighted constraints: min_quality={min_quality}, "
                f"max_cost={max_cost}, max_latency={max_latency}"
            )
        if len(eligible) == 1:
            return eligible[0].model

        bounds = (
            min(p.quality for p in eligible),
            max(p.quality for p in eligible),
            min(p.cost for p in eligible),
            max(p.cost for p in eligible),
            min(p.latency for p in eligible),
            max(p.latency for p in eligible),
        )
        best = max(
            eligible,
            key=lambda p: (self._weighted_utility(p, bounds, weights), -p.cost, p.quality),
        )
        return best.model


__all__ = [
    "CostOptimizer",
    "estimate_token_count",
]
