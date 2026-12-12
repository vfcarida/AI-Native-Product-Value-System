"""Latency benchmarks for W6-03 L1/L2/L3/L4 cache tiers (NFR-1.1..1.4)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from product_value_system.caching.l1_memory_cache import L1MemoryCache
from product_value_system.caching.l2_disk_cache import L2DiskCache
from product_value_system.caching.models import CacheEntry
from product_value_system.caching.optimized_cache import OptimizedCache
from product_value_system.caching.redis_cache import RedisCache
from product_value_system.caching.semantic_cache import SemanticCache
from tests.unit.caching.test_redis_cache import _FakeAsyncRedis


def _make_entry(i: int) -> CacheEntry:
    now = datetime.now(UTC)
    return CacheEntry(
        prompt_hash=f"key_{i:04d}",
        response=f"Cached structured response payload #{i} with product recommendations.",
        tokens_input=30,
        tokens_output=80,
        ttl=3600,
        created_at=now,
        last_accessed=now,
        access_count=0,
        cache_tier="L1",
        prompt=f"Analyze product workflow metric scenario {i}",
    )


@pytest.mark.benchmark
def test_benchmark_l1_lookup_under_5ms(benchmark: Any) -> None:
    """NFR-1.1: L1 in-memory LRU lookup completes in < 5ms (target < 1ms)."""
    cache = L1MemoryCache(max_size=10_000)

    async def _seed() -> None:
        for i in range(1000):
            await cache.set(f"key_{i:04d}", _make_entry(i))

    asyncio.run(_seed())
    loop = asyncio.new_event_loop()
    try:
        hit = benchmark(lambda: loop.run_until_complete(cache.get("key_0500")))
        assert hit is not None
        if benchmark.stats is not None:
            assert benchmark.stats["mean"] < 0.005
    finally:
        loop.close()


@pytest.mark.benchmark
def test_benchmark_l2_disk_lookup_under_20ms(benchmark: Any, tmp_path: Path) -> None:
    """NFR-1.2: L2 gzip disk lookup completes in < 20ms."""
    cache = L2DiskCache(path=tmp_path, compression=True)
    asyncio.run(cache.set("key_0500", _make_entry(500)))

    loop = asyncio.new_event_loop()
    try:
        hit = benchmark(lambda: loop.run_until_complete(cache.get("key_0500")))
        assert hit is not None
        if benchmark.stats is not None:
            assert benchmark.stats["mean"] < 0.020
    finally:
        loop.close()


@pytest.mark.benchmark
def test_benchmark_l3_redis_lookup_under_50ms(benchmark: Any) -> None:
    """NFR-1.3: L3 Redis cache lookup completes in < 50ms."""
    cache = RedisCache(client=_FakeAsyncRedis())
    asyncio.run(cache.set("key_0500", _make_entry(500)))

    loop = asyncio.new_event_loop()
    try:
        hit = benchmark(lambda: loop.run_until_complete(cache.get("key_0500")))
        assert hit is not None
        if benchmark.stats is not None:
            assert benchmark.stats["mean"] < 0.050
    finally:
        loop.close()


@pytest.mark.benchmark
def test_benchmark_l4_semantic_lookup_under_100ms(benchmark: Any) -> None:
    """NFR-1.4: L4 semantic lookup across 1,000 entries completes in < 100ms."""
    cache = SemanticCache(similarity_threshold=0.95)

    async def _seed() -> None:
        for i in range(1000):
            await cache.set(f"key_{i:04d}", _make_entry(i))

    asyncio.run(_seed())
    loop = asyncio.new_event_loop()
    try:
        found = benchmark(
            lambda: loop.run_until_complete(
                cache.find_similar("Analyze product workflow metric scenario 500")
            )
        )
        assert found is not None
        if benchmark.stats is not None:
            assert benchmark.stats["mean"] < 0.100
    finally:
        loop.close()


@pytest.mark.benchmark
def test_benchmark_optimized_cache_l1_hit_under_5ms(benchmark: Any, tmp_path: Path) -> None:
    """End-to-end OptimizedCache L1 hit path completes in < 5ms."""
    cache = OptimizedCache(l1_enabled=True, l2_enabled=True, disk_cache_path=tmp_path)

    async def _llm(prompt: str) -> str:
        return "cached response"

    asyncio.run(cache.get_or_call_llm("benchmark hot prompt", _llm))
    loop = asyncio.new_event_loop()
    try:
        resp, m = benchmark(
            lambda: loop.run_until_complete(cache.get_or_call_llm("benchmark hot prompt", _llm))
        )
        assert resp == "cached response" and m.cache_hit is True
        if benchmark.stats is not None:
            assert benchmark.stats["mean"] < 0.005
    finally:
        loop.close()
