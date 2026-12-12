"""Routing latency, throughput, and memory footprint benchmarks (AR-4, NFR-1, AC-16..20)."""

from __future__ import annotations

import asyncio
import time
import tracemalloc
from typing import Any

import numpy as np
import pytest

from product_value_system.routing.advanced_router import AdvancedRouter
from product_value_system.routing.complexity_analyzer import TaskComplexityAnalyzer
from product_value_system.routing.quality_predictor import QualityPredictor
from product_value_system.routing.types import (
    BanditContext,
    ComplexityAnalysis,
    ComplexityTier,
    RoutingStrategy,
)


@pytest.mark.benchmark
def test_benchmark_complexity_analysis_under_5ms(benchmark: Any) -> None:
    """AC-16: Complexity analysis mean/p95 well under 5ms."""
    analyzer = TaskComplexityAnalyzer()
    prompt = "Compare Redis and PostgreSQL caching strategies for our checkout API service."
    result = benchmark(analyzer.analyze, prompt)
    assert result.tier in {ComplexityTier.SIMPLE, ComplexityTier.MEDIUM, ComplexityTier.COMPLEX}
    assert benchmark.stats.stats.mean < 0.005


@pytest.mark.benchmark
def test_benchmark_quality_prediction_under_3ms(benchmark: Any) -> None:
    """AC-18: Quality prediction table lookup well under 3ms."""
    predictor = QualityPredictor()
    comp = ComplexityAnalysis(50.0, ComplexityTier.MEDIUM, {}, "coding", 0.9)
    models = ["claude-haiku-4", "gpt-3.5-turbo", "claude-sonnet-4", "gpt-4-turbo", "claude-opus-4"]
    preds = benchmark(predictor.predict_batch, models, comp, 0.80)
    assert len(preds) == 5
    assert benchmark.stats.stats.mean < 0.003


@pytest.mark.benchmark
def test_benchmark_end_to_end_routing_under_10ms(benchmark: Any) -> None:
    """AC-17: Complete end-to-end routing decision well under 10ms."""
    router = AdvancedRouter(strategy=RoutingStrategy.COST_OPTIMIZED)
    prompt = "Extract email addresses and invoice totals from support ticket #42."
    decision = benchmark(router._route_sync, prompt)
    assert decision.selected_model
    assert benchmark.stats.stats.mean < 0.010


@pytest.mark.performance
def test_routing_latency_percentiles_10000_requests_and_1000_rps() -> None:
    """AR-4 / AC-16,17,19: 10,000 requests meet p50<5ms, p95<10ms, p99<20ms and >=1,000 rps."""
    router = AdvancedRouter.from_config("config/routing/routing_config.yaml", seed=42)
    prompts = [
        "Summarize this release note in 3 lines.",
        "Compare canary vs blue-green rollouts and explain rollback triggers.",
        "Design a distributed Raft consensus storage engine with formal proofs and latency bounds.",
    ]

    async def _run() -> tuple[list[float], list[float], float]:
        comp_lats: list[float] = []
        route_lats: list[float] = []
        t0 = time.perf_counter()
        for i in range(10_000):
            p = prompts[i % 3]
            c0 = time.perf_counter()
            router.complexity_analyzer.analyze(p)
            comp_lats.append((time.perf_counter() - c0) * 1000.0)

            r0 = time.perf_counter()
            await router.route(p)
            route_lats.append((time.perf_counter() - r0) * 1000.0)
        elapsed_s = time.perf_counter() - t0
        return comp_lats, route_lats, elapsed_s

    comp_lats, route_lats, elapsed_s = asyncio.run(_run())

    comp_p50, comp_p95, comp_p99 = np.percentile(comp_lats, [50, 95, 99])
    p50, p95, p99 = np.percentile(route_lats, [50, 95, 99])
    # Effective routing throughput (excluding separate standalone complexity micro-timing)
    routing_rps = 10_000.0 / (sum(route_lats) / 1000.0)

    assert comp_p50 < 2.0 and comp_p95 < 5.0 and comp_p99 < 10.0
    assert p50 < 5.0 and p95 < 10.0 and p99 < 20.0
    assert routing_rps >= 1000.0, f"Throughput {routing_rps:.0f} rps below 1000 rps target"
    assert elapsed_s < 30.0


@pytest.mark.performance
def test_memory_footprint_under_50mb() -> None:
    """AC-20 / NFR-1.5: Bandit state + model registry memory footprint stays well under 50MB."""
    tracemalloc.start()
    try:
        router = AdvancedRouter.from_config("config/routing/routing_config.yaml", seed=42)
        for tier in ComplexityTier:
            for dom in ("coding", "math", "reasoning", "creative", "extraction"):
                for hr in range(24):
                    ctx = BanditContext(tier, dom, hr)
                    for model in ("claude-haiku-4", "claude-sonnet-4", "gpt-4-turbo"):
                        router.bandit_router.update(model, ctx, success=True, quality_score=0.9)
        _, peak_bytes = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    peak_mb = peak_bytes / (1024.0 * 1024.0)
    assert peak_mb < 50.0, f"Peak routing memory {peak_mb:.2f} MB exceeded 50 MB target"
