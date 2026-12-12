"""Unit tests for CacheModels and L1MemoryCache (26+ tests)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from product_value_system.caching.l1_memory_cache import L1MemoryCache
from product_value_system.caching.models import CacheEntry, CacheKey, CacheMetrics


def _entry(
    response: str = "Test response",
    *,
    prompt_hash: str = "abc123",
    ttl: int = 3600,
    tokens_in: int = 12,
    tokens_out: int = 24,
    age_seconds: float = 0.0,
) -> CacheEntry:
    ts = datetime.now(UTC) - timedelta(seconds=age_seconds)
    return CacheEntry(
        prompt_hash=prompt_hash,
        response=response,
        tokens_input=tokens_in,
        tokens_output=tokens_out,
        ttl=ttl,
        created_at=ts,
        last_accessed=ts,
        access_count=0,
        cache_tier="L1",
    )


class TestCacheKeyAndModels:
    def test_cache_key_deterministic_normalization(self) -> None:
        k1 = CacheKey.generate("  What is   Python?  ")
        k2 = CacheKey.generate("what is python?")
        assert k1 == k2
        assert len(k1) == 64

    def test_cache_key_without_normalization_preserves_case(self) -> None:
        assert CacheKey.generate("Hello", normalize=False) != CacheKey.generate(
            "hello", normalize=False
        )

    def test_cache_key_includes_kwargs_deterministically_and_ignores_bypass(self) -> None:
        k1 = CacheKey.generate("prompt", kwargs={"temp": 0.2, "model": "a", "bypass": True})
        k2 = CacheKey.generate("prompt", kwargs={"model": "a", "temp": 0.2, "bypass_cache": False})
        k3 = CacheKey.generate("prompt", kwargs={"model": "b", "temp": 0.2})
        assert k1 == k2
        assert k1 != k3

    def test_cache_entry_dict_and_bytes_roundtrip_compressed_and_raw(self) -> None:
        e = _entry("Hello world " * 50)
        assert e.verify_checksum() is True
        assert CacheEntry.from_dict(e.to_dict()).response == e.response
        raw = e.to_bytes(compress=False)
        comp = e.to_bytes(compress=True, compression_level=6)
        assert len(comp) < len(raw)
        assert CacheEntry.from_bytes(raw).response == e.response
        assert CacheEntry.from_bytes(comp).response == e.response

    def test_cache_entry_detects_corruption_on_deserialize(self) -> None:
        d = _entry("original").to_dict()
        d["response"] = "tampered"
        with pytest.raises(ValueError, match="checksum mismatch"):
            CacheEntry.from_dict(d)

    def test_cache_entry_non_object_payload_rejected(self) -> None:
        with pytest.raises(ValueError, match="JSON object"):
            CacheEntry.from_bytes(b"[1, 2, 3]")

    def test_cache_entry_expiration_and_remaining_ttl(self) -> None:
        fresh = _entry(ttl=60, age_seconds=5)
        assert fresh.is_expired() is False
        assert 50 <= fresh.remaining_ttl() <= 56
        expired = _entry(ttl=10, age_seconds=15)
        assert expired.is_expired() is True
        assert expired.remaining_ttl() == 0
        eternal = _entry(ttl=0, age_seconds=99999)
        assert eternal.is_expired() is False
        assert eternal.remaining_ttl() == 0

    def test_cache_metrics_properties_and_to_dict(self) -> None:
        m = CacheMetrics(hit_count=3, miss_count=1, hit_rate=0.75, similarity_score=0.981)
        assert m.miss_rate == pytest.approx(0.25)
        d = m.to_dict()
        assert d["hit_rate"] == 0.75
        assert d["miss_rate"] == 0.25
        assert d["similarity_score"] == 0.981


class TestL1MemoryCache:
    @pytest.mark.parametrize("bad_size,bad_ttl", [(0, 60), (-5, 60), (10, -1)])
    def test_invalid_init_rejected(self, bad_size: int, bad_ttl: int) -> None:
        with pytest.raises(ValueError):
            L1MemoryCache(max_size=bad_size, default_ttl=bad_ttl)

    @pytest.mark.asyncio
    async def test_store_and_retrieve_updates_access_count(self) -> None:
        cache = L1MemoryCache(max_size=100)
        await cache.set("k1", _entry("answer 1"))
        hit1 = await cache.get("k1")
        hit2 = await cache.get("k1")
        assert hit1 is not None and hit2 is not None
        assert hit2.response == "answer 1"
        assert hit2.access_count == 2
        assert hit2.cache_tier == "L1"

    @pytest.mark.asyncio
    async def test_miss_returns_none_and_updates_metrics(self) -> None:
        cache = L1MemoryCache(max_size=10)
        assert await cache.get("missing") is None
        m = await cache.metrics()
        assert m.miss_count == 1
        assert m.hit_count == 0
        assert m.hit_rate == 0.0

    @pytest.mark.asyncio
    async def test_lru_eviction_respects_recency_on_get(self) -> None:
        cache = L1MemoryCache(max_size=2)
        await cache.set("k1", _entry("r1"))
        await cache.set("k2", _entry("r2"))
        # Touch k1 so k2 becomes least recently used
        assert await cache.get("k1") is not None
        await cache.set("k3", _entry("r3"))
        assert await cache.get("k1") is not None
        assert await cache.get("k2") is None
        assert await cache.get("k3") is not None
        assert (await cache.metrics()).eviction_count == 1

    @pytest.mark.asyncio
    async def test_overwrite_existing_key_does_not_evict(self) -> None:
        cache = L1MemoryCache(max_size=2)
        await cache.set("k1", _entry("v1"))
        await cache.set("k2", _entry("v2"))
        await cache.set("k1", _entry("v1_updated"))
        assert await cache.size() == 2
        got = await cache.get("k1")
        assert got is not None and got.response == "v1_updated"
        assert (await cache.metrics()).eviction_count == 0

    @pytest.mark.asyncio
    async def test_ttl_expiration_lazy_and_proactive_cleanup(self) -> None:
        cache = L1MemoryCache(max_size=50)
        await cache.set("expired_1", _entry("old", ttl=5, age_seconds=10))
        await cache.set("expired_2", _entry("old2", ttl=5, age_seconds=10))
        await cache.set("fresh", _entry("new", ttl=3600))
        assert await cache.get("expired_1") is None
        removed = await cache.cleanup_expired()
        assert removed == 1
        assert await cache.keys() == ["fresh"]

    @pytest.mark.asyncio
    async def test_default_ttl_applied_when_entry_ttl_zero(self) -> None:
        cache = L1MemoryCache(max_size=10, default_ttl=120)
        e = _entry("resp", ttl=0)
        await cache.set("k", e)
        got = await cache.get("k")
        assert got is not None and got.ttl == 120

    @pytest.mark.asyncio
    async def test_delete_and_clear(self) -> None:
        cache = L1MemoryCache(max_size=10)
        await cache.set("k1", _entry("r1"))
        await cache.set("k2", _entry("r2"))
        await cache.delete("k1")
        await cache.delete("nonexistent")
        assert await cache.get("k1") is None
        assert await cache.get("k2") is not None
        await cache.clear()
        assert await cache.size() == 0

    @pytest.mark.asyncio
    async def test_concurrent_100_writes_and_reads_thread_safe(self) -> None:
        cache = L1MemoryCache(max_size=500)

        async def _write(i: int) -> None:
            await cache.set(f"key_{i}", _entry(f"resp_{i}", prompt_hash=f"h_{i}"))

        await asyncio.gather(*(_write(i) for i in range(120)))
        results = await asyncio.gather(*(cache.get(f"key_{i}") for i in range(120)))
        assert all(r is not None for r in results)
        m = await cache.metrics()
        assert m.hit_count == 120
        assert m.hit_rate == 1.0
        assert m.avg_latency_ms < 5.0
        assert m.cache_size_mb > 0.0

    @pytest.mark.asyncio
    @pytest.mark.parametrize("n_entries", [1, 5, 25, 100])
    async def test_capacity_enforcement_various_sizes(self, n_entries: int) -> None:
        cap = max(1, n_entries // 2)
        cache = L1MemoryCache(max_size=cap)
        for i in range(n_entries):
            await cache.set(f"k_{i}", _entry(f"r_{i}"))
        assert await cache.size() == cap

    @pytest.mark.asyncio
    async def test_keys_prunes_expired_entries(self) -> None:
        cache = L1MemoryCache(max_size=10)
        await cache.set("stale", _entry("r", ttl=1, age_seconds=5))
        await cache.set("live", _entry("r", ttl=600))
        assert await cache.keys() == ["live"]

    @pytest.mark.asyncio
    async def test_zero_ttl_entry_never_expires_when_default_ttl_zero(self) -> None:
        cache = L1MemoryCache(max_size=10, default_ttl=0)
        await cache.set("immortal", _entry("forever", ttl=0, age_seconds=999_999))
        got = await cache.get("immortal")
        assert got is not None and got.response == "forever"

    @pytest.mark.parametrize(
        "corrupt_payload",
        [
            b"not-valid-json",
            b"PVZC\x00\x01\x02broken-gzip",
            b'{"prompt_hash":"h","response":"r","checksum":"deadbeef"}',
        ],
    )
    def test_cache_entry_from_bytes_rejects_corrupt_payloads(
        self, corrupt_payload: bytes
    ) -> None:
        with pytest.raises(Exception):
            CacheEntry.from_bytes(corrupt_payload)

    def test_cache_key_dict_and_kwargs_order_invariance(self) -> None:
        k1 = CacheKey.generate(
            "Explain  caching",
            kwargs={"model": "claude-3-5-sonnet", "b": 2, "a": 1, "bypass": True},
        )
        k2 = CacheKey.generate(
            "  explain caching  ",
            kwargs={"a": 1, "b": 2, "model": "claude-3-5-sonnet"},
        )
        assert k1 == k2
        assert len(k1) == 64

    @pytest.mark.asyncio
    async def test_metrics_to_dict_serializable(self) -> None:
        cache = L1MemoryCache(max_size=10)
        await cache.set("k", _entry("v"))
        await cache.get("k")
        data = (await cache.metrics()).to_dict()
        assert data["hit_count"] == 1
        assert data["miss_count"] == 0
        assert "hit_rate" in data and "avg_latency_ms" in data
