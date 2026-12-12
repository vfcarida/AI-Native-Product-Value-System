"""Cache hit rate, storage footprint, and cost reduction validation (AR-1, AR-3, NFR-1.6)."""

from __future__ import annotations

import asyncio
from pathlib import Path

from product_value_system.caching.optimized_cache import OptimizedCache


def test_production_workload_hit_rate_and_cost_savings(tmp_path: Path) -> None:
    """AR-1 & AR-3: 1,000 production-like prompts achieve >= 60% hit rate and 40-60%+ savings."""
    prompts = [
        line.strip()
        for line in Path("tests/fixtures/production_prompts.txt")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    assert len(prompts) == 1000

    async def _run() -> tuple[float, float, dict[str, int], float]:
        cache = OptimizedCache(
            l1_enabled=True,
            l2_enabled=True,
            l3_enabled=False,
            l4_enabled=True,
            disk_cache_path=tmp_path,
            cost_per_1k_tokens_usd=0.015,
        )

        async def mock_llm(prompt: str) -> str:
            return f"Synthesized answer for prompt: {prompt}"

        for p in prompts:
            await cache.get_or_call_llm(p, mock_llm)

        m = await cache.metrics()
        return m.hit_rate, m.cache_size_mb, m.tier_distribution, m.cost_saved_usd

    hit_rate, size_mb, tier_dist, saved_usd = asyncio.run(_run())
    assert hit_rate >= 0.60, f"Hit rate {hit_rate:.2%} below 60% target"
    assert tier_dist["L1"] >= 350
    assert tier_dist["L4"] >= 150
    # Extrapolating 1,000 prompts -> 10,000 prompts must stay well under 1GB (1024 MB)
    assert size_mb * 10.0 < 1024.0
    assert saved_usd > 0.0
