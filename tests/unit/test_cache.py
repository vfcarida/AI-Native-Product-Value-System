"""Unit tests for the local TTL + LRU feature flag cache (W3-03)."""

from __future__ import annotations

import threading

import pytest

from product_value_system.feature_flags.cache import FlagCache

pytestmark = [pytest.mark.unit]


class _ManualClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_cache_set_get_and_defensive_copy() -> None:
    cache = FlagCache(ttl=10.0)
    source = {"key": "flag_a", "enabled": True, "rollout": {"percentage": 25}}
    cache.set_flag(source)
    source["enabled"] = False
    cached = cache.get_flag("flag_a")
    assert cached is not None
    assert cached["enabled"] is True
    assert cache.size == 1


def test_cache_expiration_and_stale_fallback() -> None:
    clock = _ManualClock()
    cache = FlagCache(ttl=10.0, clock=clock)
    cache.set_flag({"key": "flag_ttl", "enabled": True})
    assert cache.get_flag("flag_ttl") is not None

    clock.advance(9.9)
    assert cache.get_flag("flag_ttl") is not None

    clock.advance(0.2)
    assert cache.get_flag("flag_ttl") is None
    stale = cache.get_stale_flag("flag_ttl")
    assert stale is not None and stale["enabled"] is True
    assert cache.stats().stale_hits == 1


def test_cache_lru_eviction() -> None:
    cache = FlagCache(ttl=60.0, max_size=2)
    cache.set_flag({"key": "f1", "enabled": True})
    cache.set_flag({"key": "f2", "enabled": True})
    assert cache.get_flag("f1") is not None  # promote f1
    cache.set_flag({"key": "f3", "enabled": True})

    assert cache.get_flag("f2") is None
    assert cache.get_flag("f1") is not None
    assert cache.get_flag("f3") is not None
    assert cache.stats().evictions == 1


def test_cache_invalidate_clear_and_bulk_load() -> None:
    cache = FlagCache(ttl=30.0)
    loaded = cache.set_flags([{"key": "a", "enabled": True}, {"name": "b", "enabled": False}])
    assert loaded == 2
    assert cache.invalidate("a") is True
    assert cache.invalidate("missing") is False
    assert cache.get_stale_flag("a") is None
    cache.clear()
    assert cache.size == 0


def test_cache_validation_errors() -> None:
    with pytest.raises(ValueError, match="ttl"):
        FlagCache(ttl=-1.0)
    with pytest.raises(ValueError, match="max_size"):
        FlagCache(max_size=0)
    cache = FlagCache()
    with pytest.raises(ValueError, match="key"):
        cache.set_flag({"enabled": True})


def test_cache_hit_rate_exceeds_99_percent_over_10k_lookups() -> None:
    cache = FlagCache(ttl=60.0)
    assert cache.hit_rate == 0.0
    assert cache.get_flag("hot_flag") is None  # single cold miss
    cache.set_flag({"key": "hot_flag", "enabled": True})
    for _ in range(9_999):
        assert cache.get_flag("hot_flag") is not None
    stats = cache.stats()
    assert stats.hit_rate > 0.99
    assert stats.to_dict()["hits"] == 9_999
    cache.reset_stats()
    assert cache.stats().hits == 0 and cache.stats().misses == 0


def test_cache_thread_safety_under_concurrent_reads_and_writes() -> None:
    cache = FlagCache(ttl=60.0, max_size=500)
    errors: list[Exception] = []

    def worker(tid: int) -> None:
        try:
            for i in range(100):
                key = f"flag_{tid}_{i % 20}"
                cache.set_flag({"key": key, "enabled": (i % 2 == 0)})
                _ = cache.get_flag(key)
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(t,)) for t in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
