"""Example 11: Combine L1 and L2 tiers through OptimizedCache write-through facade."""

from __future__ import annotations

import asyncio
import tempfile

from product_value_system.caching.l1_memory_cache import L1MemoryCache
from product_value_system.caching.l2_disk_cache import L2DiskCache
from product_value_system.caching.optimized_cache import OptimizedCache


async def main() -> None:
    """Write through L1+L2 via get_or_call_llm and confirm second call hits cache."""
    calls = 0

    async def fake_llm(prompt: str) -> str:
        nonlocal calls
        calls += 1
        return f"Target >= 48% 30-day cohort retention ({len(prompt)} chars)."

    with tempfile.TemporaryDirectory() as tmp:
        cache = OptimizedCache(
            l1_cache=L1MemoryCache(max_size=64),
            l2_cache=L2DiskCache(path=tmp, max_size_mb=10),
        )
        first, _ = await cache.get_or_call_llm("Define retention KPI", fake_llm)
        second, metrics = await cache.get_or_call_llm("Define retention KPI", fake_llm)
        await cache.close()
        assert first == second and calls == 1
        print(
            f"OptimizedCache served cached response "
            f"(llm_calls={calls}, hits={metrics.hit_count})"
        )


if __name__ == "__main__":
    asyncio.run(main())
