"""Cost reduction & routing accuracy validation on 1,000-sample golden dataset (AR-1, AR-3)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from product_value_system.routing.advanced_router import AdvancedRouter
from product_value_system.routing.bandit_router import ThompsonSamplingRouter
from product_value_system.routing.types import BanditContext, ComplexityTier, RoutingStrategy

GOLDEN_PATH = Path("tests/fixtures/routing_golden_dataset.jsonl")


def _load_golden() -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in GOLDEN_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


@pytest.mark.validation
def test_cost_reduction_exceeds_65_percent_vs_always_use_best_baseline() -> None:
    """AR-1 / AC-11: Cost-optimized routing saves >65% vs. always-use-best frontier baseline."""
    samples = _load_golden()
    assert len(samples) == 1000

    async def _run() -> tuple[float, float, float, float]:
        router = AdvancedRouter.from_config("config/routing/routing_config.yaml", seed=42)
        baseline_best = 0.0
        baseline_cheapest = 0.0
        routed_total = 0.0
        for rec in samples:
            decision = await router.route(rec["prompt"])
            routed_total += decision.cost_estimate.estimated_cost
            baseline_best += router.cost_optimizer.estimate_cost(
                "claude-opus-4", rec["prompt"], complexity=decision.complexity
            ).estimated_cost
            baseline_cheapest += router.cost_optimizer.estimate_cost(
                "claude-haiku-4", rec["prompt"], complexity=decision.complexity
            ).estimated_cost
        reduction = (baseline_best - routed_total) / baseline_best
        return baseline_best, baseline_cheapest, routed_total, reduction

    best_cost, cheap_cost, routed_cost, reduction = asyncio.run(_run())
    assert cheap_cost < routed_cost < best_cost
    assert reduction >= 0.65, f"Cost reduction {reduction:.2%} below 65% target"


@pytest.mark.validation
def test_cost_comparison_across_all_routing_strategies() -> None:
    """AR-1.5: Compare total routed cost across complexity, cost_optimized, cascade, and pareto."""
    samples = _load_golden()[:200]
    strategies = [
        RoutingStrategy.COMPLEXITY_BASED,
        RoutingStrategy.COST_OPTIMIZED,
        RoutingStrategy.CASCADE,
        RoutingStrategy.PARETO_OPTIMAL,
    ]

    async def _run() -> dict[str, float]:
        totals: dict[str, float] = {}
        for strat in strategies:
            router = AdvancedRouter(strategy=strat, seed=42)
            costs = [
                (await router.route(s["prompt"])).cost_estimate.estimated_cost for s in samples
            ]
            totals[strat.value] = sum(costs)
        return totals

    results = asyncio.run(_run())
    assert all(cost > 0.0 for cost in results.values())
    # Cascade always starts at cheapest model; cost_optimized beats or ties pareto_optimal
    assert results[RoutingStrategy.CASCADE.value] <= results[RoutingStrategy.COST_OPTIMIZED.value]
    assert (
        results[RoutingStrategy.COST_OPTIMIZED.value]
        <= results[RoutingStrategy.PARETO_OPTIMAL.value] + 1e-6
    )


@pytest.mark.validation
def test_routing_accuracy_complexity_pareto_and_bandit_convergence() -> None:
    """AR-3 / AC-13..15: >85% complexity, >90% Pareto optimal, >80% bandit convergence."""
    samples = _load_golden()

    async def _eval_static() -> tuple[float, float]:
        comp_router = AdvancedRouter(strategy=RoutingStrategy.COMPLEXITY_BASED)
        cost_router = AdvancedRouter(strategy=RoutingStrategy.COST_OPTIMIZED)
        tier_correct = 0
        pareto_optimal_hits = 0

        for rec in samples:
            dc = await comp_router.route(rec["prompt"])
            if dc.complexity.tier.value == rec["expected_tier"]:
                tier_correct += 1

            do = await cost_router.route(rec["prompt"])
            enabled = [m.name for m in cost_router.model_registry.get_all_enabled_models()]
            preds = cost_router.quality_predictor.predict_batch(enabled, do.complexity)
            frontier = cost_router.cost_optimizer.compute_pareto_frontier(
                enabled, preds, do.complexity, prompt=rec["prompt"]
            )
            frontier_names = {p.model for p in frontier if not p.is_dominated}
            if do.selected_model in frontier_names:
                pareto_optimal_hits += 1

        return tier_correct / len(samples), pareto_optimal_hits / len(samples)

    tier_acc, pareto_rate = asyncio.run(_eval_static())
    assert tier_acc >= 0.85, f"Complexity tier accuracy {tier_acc:.2%} < 85%"
    assert pareto_rate >= 0.90, f"Pareto-optimal rate {pareto_rate:.2%} < 90%"

    # Bandit convergence within 1,000 requests
    rng = np.random.default_rng(7)
    bandit = ThompsonSamplingRouter(
        min_samples_per_model=15, epsilon_greedy_fallback=0.02, seed=7
    )
    ctx = BanditContext(ComplexityTier.SIMPLE, "extraction", 10)
    probs = {"claude-haiku-4": 0.92, "gpt-3.5-turbo": 0.72, "claude-sonnet-4": 0.60}
    models = list(probs.keys())
    tail: list[str] = []
    for step in range(1000):
        chosen = bandit.select_model(models, ctx)
        bandit.update(chosen, ctx, success=bool(rng.random() < probs[chosen]))
        if step >= 800:
            tail.append(chosen)
    assert tail.count("claude-haiku-4") / len(tail) >= 0.80
