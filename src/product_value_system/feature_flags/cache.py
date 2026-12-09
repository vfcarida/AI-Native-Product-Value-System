"""
Thread-safe in-memory TTL + LRU cache for feature flag definitions (W3-03).

Supports stale-read fallback (``get_stale_flag``) so the SDK degrades safely
when the upstream feature flag service is temporarily unreachable after TTL
expiration.
"""

from __future__ import annotations

import copy
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class CacheStats:
    """Point-in-time snapshot of local feature flag cache metrics."""

    hits: int
    misses: int
    stale_hits: int
    evictions: int
    size: int
    max_size: int
    ttl_seconds: float

    @property
    def hit_rate(self) -> float:
        """Fraction of lookups served from non-expired cache entries in [0.0, 1.0]."""
        total = self.hits + self.misses
        if total == 0:
            return 0.0
        return self.hits / total

    def to_dict(self) -> dict[str, Any]:
        """Serialize snapshot to JSON-friendly dictionary."""
        return {
            "hits": self.hits,
            "misses": self.misses,
            "stale_hits": self.stale_hits,
            "evictions": self.evictions,
            "size": self.size,
            "max_size": self.max_size,
            "ttl_seconds": self.ttl_seconds,
            "hit_rate": round(self.hit_rate, 6),
        }


@dataclass
class _CacheEntry:
    value: dict[str, Any]
    expires_at: float


class FlagCache:
    """Bounded LRU in-memory cache with monotonic TTL and stale-entry fallback."""

    def __init__(
        self,
        ttl: float = 10.0,
        max_size: int = 10_000,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if ttl < 0:
            raise ValueError(f"ttl must be >= 0, got {ttl}")
        if max_size < 1:
            raise ValueError(f"max_size must be >= 1, got {max_size}")
        self.ttl = float(ttl)
        self.max_size = int(max_size)
        self._clock = clock
        self._lock = threading.RLock()
        self._entries: OrderedDict[str, _CacheEntry] = OrderedDict()
        self._hits = 0
        self._misses = 0
        self._stale_hits = 0
        self._evictions = 0

    def get_flag(self, flag_key: str) -> dict[str, Any] | None:
        """Return a fresh cached flag mapping, or ``None`` on miss/expiration."""
        now = self._clock()
        with self._lock:
            entry = self._entries.get(flag_key)
            if entry is None or now >= entry.expires_at:
                self._misses += 1
                return None
            self._entries.move_to_end(flag_key)
            self._hits += 1
            return entry.value

    def get_stale_flag(self, flag_key: str) -> dict[str, Any] | None:
        """Return the last cached definition even if expired (graceful degradation)."""
        with self._lock:
            entry = self._entries.get(flag_key)
            if entry is None:
                return None
            self._entries.move_to_end(flag_key)
            self._stale_hits += 1
            return entry.value

    def set_flag(self, flag: Mapping[str, Any], flag_key: str | None = None) -> None:
        """Store a defensive copy of ``flag`` with a fresh TTL deadline."""
        resolved_key = flag_key or str(flag.get("key") or flag.get("name") or "").strip()
        if not resolved_key:
            raise ValueError("Cannot cache feature flag without a non-empty 'key' or 'name'")
        stored = copy.deepcopy(dict(flag))
        expires_at = self._clock() + self.ttl
        with self._lock:
            if resolved_key in self._entries:
                self._entries.move_to_end(resolved_key)
            self._entries[resolved_key] = _CacheEntry(value=stored, expires_at=expires_at)
            while len(self._entries) > self.max_size:
                self._entries.popitem(last=False)
                self._evictions += 1

    def set_flags(self, flags: Iterable[Mapping[str, Any]]) -> int:
        """Bulk-populate cache entries and return the number of stored flags."""
        count = 0
        for flag in flags:
            self.set_flag(flag)
            count += 1
        return count

    def invalidate(self, flag_key: str) -> bool:
        """Evict ``flag_key`` immediately (including stale copy)."""
        with self._lock:
            return self._entries.pop(flag_key, None) is not None

    def clear(self) -> None:
        """Remove all cached entries."""
        with self._lock:
            self._entries.clear()

    def reset_stats(self) -> None:
        """Reset hit, miss, stale-hit, and eviction counters to zero."""
        with self._lock:
            self._hits = 0
            self._misses = 0
            self._stale_hits = 0
            self._evictions = 0

    @property
    def size(self) -> int:
        """Current number of stored entries (including expired fallback entries)."""
        with self._lock:
            return len(self._entries)

    @property
    def hit_rate(self) -> float:
        """Current fresh cache hit ratio in [0.0, 1.0]."""
        return self.stats().hit_rate

    def stats(self) -> CacheStats:
        """Return an immutable snapshot of cache utilization counters."""
        with self._lock:
            return CacheStats(
                hits=self._hits,
                misses=self._misses,
                stale_hits=self._stale_hits,
                evictions=self._evictions,
                size=len(self._entries),
                max_size=self.max_size,
                ttl_seconds=self.ttl,
            )


__all__ = ["CacheStats", "FlagCache"]
