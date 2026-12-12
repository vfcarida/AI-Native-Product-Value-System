"""Quality preservation validation on 500-sample eval set (AR-2 / AC-12)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from product_value_system.routing.advanced_router import AdvancedRouter
from product_value_system.routing.types import ComplexityTier

EVAL_PATH = Path("tests/fixtures/routing_eval_dataset.jsonl")


def _load_eval_set() -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in EVAL_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


@pytest.mark.validation
def test_quality_degradation_under_5_percent_vs_always_best_baseline() -> None:
    """AR-2 / AC-12: Validate <5% quality degradation vs. always-use-best on 500 eval samples."""
    eval_samples = _load_eval_set()
    assert len(eval_samples) == 500

    async def _run() -> tuple[float, float, float, float]:
        router = AdvancedRouter.from_config("config/routing/routing_config.yaml", seed=42)
        baseline_opus_scores: list[float] = []
        baseline_gpt4_scores: list[float] = []
        routed_scores: list[float] = []

        for sample in eval_samples:
            gt = sample["ground_truth_quality"]
            decision = await router.route(sample["prompt"], min_quality=0.80)
            baseline_opus_scores.append(float(gt["claude-opus-4"]))
            baseline_gpt4_scores.append(float(gt["gpt-4-turbo"]))
            routed_scores.append(float(gt[decision.selected_model]))

        mean_opus = float(np.mean(baseline_opus_scores))
        mean_gpt4 = float(np.mean(baseline_gpt4_scores))
        mean_routed = float(np.mean(routed_scores))
        deg_vs_opus = (mean_opus - mean_routed) / mean_opus
        deg_vs_gpt4 = (mean_gpt4 - mean_routed) / mean_gpt4
        return mean_opus, mean_routed, deg_vs_opus, deg_vs_gpt4

    mean_opus, mean_routed, deg_opus, deg_gpt4 = asyncio.run(_run())
    assert mean_routed >= 0.88
    assert deg_opus <= 0.05, f"Quality degradation vs Opus {deg_opus:.2%} exceeded 5%"
    assert deg_gpt4 <= 0.05, f"Quality degradation vs GPT-4 {deg_gpt4:.2%} exceeded 5%"


@pytest.mark.validation
def test_quality_breakdown_by_complexity_tier() -> None:
    """AR-2.5: Verify quality preservation across SIMPLE, MEDIUM, and COMPLEX tiers."""
    eval_samples = _load_eval_set()

    async def _run() -> dict[ComplexityTier, float]:
        router = AdvancedRouter.from_config("config/routing/routing_config.yaml", seed=42)
        by_tier_base: dict[ComplexityTier, list[float]] = {t: [] for t in ComplexityTier}
        by_tier_routed: dict[ComplexityTier, list[float]] = {t: [] for t in ComplexityTier}

        for sample in eval_samples:
            tier = ComplexityTier(sample["expected_tier"])
            gt = sample["ground_truth_quality"]
            decision = await router.route(sample["prompt"], min_quality=0.80)
            by_tier_base[tier].append(float(gt["claude-opus-4"]))
            by_tier_routed[tier].append(float(gt[decision.selected_model]))

        degradations: dict[ComplexityTier, float] = {}
        for tier in ComplexityTier:
            b = float(np.mean(by_tier_base[tier]))
            r = float(np.mean(by_tier_routed[tier]))
            degradations[tier] = (b - r) / b
        return degradations

    degradations = asyncio.run(_run())
    for tier, deg in degradations.items():
        assert deg <= 0.06, f"Tier {tier.value} degradation {deg:.2%} too high"
    # Complex tasks route to frontier models -> minimal degradation (<3%)
    assert degradations[ComplexityTier.COMPLEX] <= 0.03
