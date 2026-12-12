"""L1 in-memory LRU prompt cache with async lock and TTL expiration (W6-03)."""

from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from datetime import UTC, datetime

from product_value_system.caching.models import BaseCache, CacheEntry, CacheMetrics


class L1MemoryCache(BaseCache):
    """
    Sub-millisecond (<5ms P95, <1ms P50) in-memory LRU cache backed by ``OrderedDict``.

    Thread-safe for concurrent ``asyncio`` tasks via ``asyncio.Lock``.
    """

    tier_name: str = "L1"

    def __init__(self, max_size: int = 10_000, default_ttl: int = 3600) -> None:
        if max_size < 1:
            raise ValueError(f"max_size must be >= 1, got {max_size}")
        if default_ttl < 0:
            raise ValueError(f"default_ttl must be >= 0, got {default_ttl}")
        self.max_size = int(max_size)
        self.default_ttl = int(default_ttl)
        self._store: OrderedDict[str, CacheEntry] = OrderedDict()
        self._lock = asyncio.Lock()
        self._hits = 0
        self._misses = 0
        self._evictions = 0
        self._total_latency_ms = 0.0
        self._lookup_count = 0

    async def get(self, key: str) -> CacheEntry | None:
        """Retrieve cached entry by key, evicting expired items lazily."""
        started = time.perf_counter()
        async with self._lock:
            entry = self._store.get(key)
            if entry is None:
                self._misses += 1
                self._record_latency(started)
                return None
            if entry.is_expired():
                del self._store[key]
                self._misses += 1
                self._record_latency(started)
                return None
            self._store.move_to_end(key)
            entry.touch(tier=self.tier_name)
            self._hits += 1
            self._record_latency(started)
            return entry

    async def set(self, key: str, entry: CacheEntry) -> None:
        """Insert or update an entry, applying LRU eviction when ``max_size`` is exceeded."""
        async with self._lock:
            if entry.ttl == 0 and self.default_ttl > 0:
                entry.ttl = self.default_ttl
            entry.cache_tier = self.tier_name
            if key in self._store:
                self._store.move_to_end(key)
                self._store[key] = entry
                return
            while len(self._store) >= self.max_size:
                self._store.popitem(last=False)
                self._evictions += 1
            self._store[key] = entry

    async def delete(self, key: str) -> None:
        """Delete a single entry if present."""
        async with self._lock:
            self._store.pop(key, None)

    async def clear(self) -> None:
        """Remove all entries from L1 memory cache."""
        async with self._lock:
            self._store.clear()

    async def keys(self) -> list[str]:
        """Return currently stored non-expired keys."""
        now = datetime.now(UTC)
        async with self._lock:
            expired = [k for k, v in self._store.items() if v.is_expired(now)]
            for k in expired:
                del self._store[k]
            return list(self._store.keys())

    async def cleanup_expired(self) -> int:
        """Proactively purge all expired entries and return removed count."""
        now = datetime.now(UTC)
        async with self._lock:
            expired = [k for k, v in self._store.items() if v.is_expired(now)]
            for k in expired:
                del self._store[k]
            return len(expired)

    async def size(self) -> int:
        """Return current number of entries stored in L1."""
        async with self._lock:
            return len(self._store)

    async def metrics(self) -> CacheMetrics:
        """Return current hit rate, average lookup latency, footprint, and eviction count."""
        async with self._lock:
            total = self._hits + self._misses
            hit_rate = (self._hits / total) if total > 0 else 0.0
            avg_lat = (
                (self._total_latency_ms / self._lookup_count) if self._lookup_count > 0 else 0.0
            )
            size_bytes = sum(e.estimated_size_bytes() for e in self._store.values())
            return CacheMetrics(
                hit_count=self._hits,
                miss_count=self._misses,
                hit_rate=hit_rate,
                avg_latency_ms=avg_lat,
                cache_size_mb=size_bytes / (1024.0 * 1024.0),
                eviction_count=self._evictions,
                tier_distribution={"L1": self._hits},
                cache_tier="L1",
            )

    def _record_latency(self, started: float) -> None:
        self._total_latency_ms += (time.perf_counter() - started) * 1000.0
        self._lookup_count += 1


__all__ = ["L1MemoryCache"]
