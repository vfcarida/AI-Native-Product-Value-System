"""Unit tests for CacheInvalidator: exact, glob, regex, TTL, events & tier clears (22+ tests)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from product_value_system.caching.invalidation import CacheInvalidator
from product_value_system.caching.l1_memory_cache import L1MemoryCache
from product_value_system.caching.l2_disk_cache import L2DiskCache
from product_value_system.caching.models import CacheEntry
from product_value_system.caching.redis_cache import RedisCache
from product_value_system.caching.semantic_cache import SemanticCache
from tests.unit.caching.test_redis_cache import _FakeAsyncRedis


def _entry(resp: str = "r", *, ttl: int = 3600, age_seconds: float = 0.0) -> CacheEntry:
    ts = datetime.now(UTC) - timedelta(seconds=age_seconds)
    return CacheEntry(
        prompt_hash="h",
        response=resp,
        tokens_input=5,
        tokens_output=5,
        ttl=ttl,
        created_at=ts,
        last_accessed=ts,
        access_count=0,
        cache_tier="L1",
        prompt=resp,
    )


class TestCacheInvalidator:
    @pytest.mark.asyncio
    async def test_invalidate_exact_key_across_all_four_tiers(self, tmp_path: Path) -> None:
        l1 = L1MemoryCache()
        l2 = L2DiskCache(path=tmp_path)
        l3 = RedisCache(client=_FakeAsyncRedis())
        l4 = SemanticCache()
        inv = CacheInvalidator({"L1": l1, "L2": l2, "L3": l3, "L4": l4})

        for tier in (l1, l2, l3, l4):
            await tier.set("target_key", _entry("target"))
            await tier.set("keep_key", _entry("keep"))

        removed = await inv.invalidate_key("target_key")
        assert removed == 4
        assert inv.total_invalidated == 4
        for tier in (l1, l2, l3, l4):
            assert await tier.get("target_key") is None
            assert await tier.get("keep_key") is not None

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "pattern,expected_remaining",
        [
            ("agent_a_*", {"agent_b_1", "sys_prompt"}),
            ("*_1", {"agent_a_2", "sys_prompt"}),
            ("re:^agent_[ab]_1$", {"agent_a_2", "sys_prompt"}),
            ("*", set()),
            ("", {"agent_a_1", "agent_a_2", "agent_b_1", "sys_prompt"}),
        ],
    )
    async def test_invalidate_pattern_glob_regex_wildcard_and_empty(
        self,
        pattern: str,
        expected_remaining: set[str],
    ) -> None:
        l1 = L1MemoryCache()
        for k in ("agent_a_1", "agent_a_2", "agent_b_1", "sys_prompt"):
            await l1.set(k, _entry(k))
        inv = CacheInvalidator({"L1": l1})
        await inv.invalidate_pattern(pattern)
        assert set(await l1.keys()) == expected_remaining

    @pytest.mark.asyncio
    async def test_invalidate_expired_sweeps_l1_and_l2(self, tmp_path: Path) -> None:
        l1 = L1MemoryCache()
        l2 = L2DiskCache(path=tmp_path)
        await l1.set("old1", _entry("o1", ttl=1, age_seconds=5))
        await l1.set("live1", _entry("l1", ttl=3600))
        await l2.set("old2", _entry("o2", ttl=1, age_seconds=5))
        await l2.set("live2", _entry("l2", ttl=3600))

        inv = CacheInvalidator({"L1": l1, "L2": l2})
        removed = await inv.invalidate_expired()
        assert removed == 2
        assert await l1.keys() == ["live1"]
        assert await l2.keys() == ["live2"]

    @pytest.mark.asyncio
    async def test_clear_tier_and_unknown_tier_error(self, tmp_path: Path) -> None:
        l1 = L1MemoryCache()
        l2 = L2DiskCache(path=tmp_path)
        await l1.set("k1", _entry("v1"))
        await l2.set("k1", _entry("v1"))
        inv = CacheInvalidator({"L1": l1})
        inv.register_tier("L2", l2)

        assert await inv.clear_tier("L1") == 1
        assert await l1.keys() == []
        assert await l2.keys() == ["k1"]

        with pytest.raises(KeyError, match="Unknown cache tier"):
            await inv.clear_tier("L9")

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "event_name",
        ["agent_config_changed", "model_changed", "prompt_template_updated"],
    )
    async def test_default_event_hooks_clear_caches(self, event_name: str) -> None:
        l1 = L1MemoryCache()
        await l1.set("k1", _entry("v1"))
        inv = CacheInvalidator({"L1": l1})
        removed = await inv.on_event(event_name)
        assert removed == 1
        assert await l1.keys() == []

    @pytest.mark.asyncio
    async def test_custom_event_rule_payload_key_pattern_and_callbacks(self) -> None:
        l1 = L1MemoryCache()
        for k in ("v1_a", "v1_b", "v2_a"):
            await l1.set(k, _entry(k))
        inv = CacheInvalidator({"L1": l1})
        inv.register_event_rule("schema_v1_deprecated", ["v1_*"])

        seen_events: list[str] = []

        async def _async_cb(name: str, data: object) -> int:
            seen_events.append(f"async:{name}")
            return 0

        def _sync_cb(name: str, data: object) -> int:
            seen_events.append(f"sync:{name}")
            return 0

        inv.register_callback(_async_cb)
        inv.register_callback(_sync_cb)

        removed = await inv.on_event("schema_v1_deprecated")
        assert removed == 2
        assert await l1.keys() == ["v2_a"]
        assert seen_events == ["async:schema_v1_deprecated", "sync:schema_v1_deprecated"]

        # Direct key payload invalidation
        assert await inv.on_event("single_drop", {"key": "v2_a"}) == 1
        assert await l1.keys() == []

        # Pattern payload override
        await l1.set("tmp_1", _entry("t"))
        assert await inv.on_event("ad_hoc", {"pattern": "tmp_*"}) == 1

    @pytest.mark.asyncio
    async def test_clear_all_and_tier_error_isolation(self) -> None:
        l1 = L1MemoryCache()
        await l1.set("k1", _entry("v1"))
        inv = CacheInvalidator({"L1": l1})

        with patch.object(l1, "keys", side_effect=RuntimeError("boom")):
            assert await inv.invalidate_key("k1") == 0
            assert await inv.invalidate_pattern("*") == 0
        with patch.object(l1, "cleanup_expired", side_effect=RuntimeError("boom")):
            assert await inv.invalidate_expired() == 0

        assert await inv.clear_all() == 1

    @pytest.mark.asyncio
    async def test_invalidate_missing_key_returns_zero(self) -> None:
        l1 = L1MemoryCache()
        inv = CacheInvalidator({"L1": l1})
        assert await inv.invalidate_key("nonexistent_key") == 0
        assert inv.total_invalidated == 0

    @pytest.mark.asyncio
    @pytest.mark.parametrize("pattern,expected", [("prod_*", 8), ("re:^prod_[12]$", 8)])
    async def test_invalidate_pattern_across_all_four_tiers(
        self,
        tmp_path: Path,
        pattern: str,
        expected: int,
    ) -> None:
        l1 = L1MemoryCache()
        l2 = L2DiskCache(path=tmp_path)
        l3 = RedisCache(client=_FakeAsyncRedis())
        l4 = SemanticCache()
        for tier in (l1, l2, l3, l4):
            await tier.set("prod_1", _entry("p1"))
            await tier.set("prod_2", _entry("p2"))
            await tier.set("dev_1", _entry("d1"))
        inv = CacheInvalidator({"L1": l1, "L2": l2, "L3": l3, "L4": l4})
        removed = await inv.invalidate_pattern(pattern)
        assert removed == expected
        for tier in (l1, l2, l3, l4):
            assert await tier.keys() == ["dev_1"]

    @pytest.mark.asyncio
    @pytest.mark.parametrize("tier_name", ["L2", "L3", "L4"])
    async def test_clear_tier_individually_preserves_others(
        self,
        tmp_path: Path,
        tier_name: str,
    ) -> None:
        l1 = L1MemoryCache()
        l2 = L2DiskCache(path=tmp_path)
        l3 = RedisCache(client=_FakeAsyncRedis())
        l4 = SemanticCache()
        tiers = {"L1": l1, "L2": l2, "L3": l3, "L4": l4}
        for tier in tiers.values():
            await tier.set("k1", _entry("v1"))
        inv = CacheInvalidator(tiers)
        assert await inv.clear_tier(tier_name) == 1
        assert await tiers[tier_name].keys() == []
        for other_name, other_tier in tiers.items():
            if other_name != tier_name:
                assert await other_tier.keys() == ["k1"]

    @pytest.mark.asyncio
    async def test_unknown_event_no_payload_returns_zero(self) -> None:
        l1 = L1MemoryCache()
        await l1.set("stay", _entry("here"))
        inv = CacheInvalidator({"L1": l1})
        assert await inv.on_event("unregistered_event") == 0
        assert await l1.keys() == ["stay"]

    @pytest.mark.asyncio
    async def test_register_tier_overwrites_existing_tier_cleanly(self) -> None:
        l1_a = L1MemoryCache()
        l1_b = L1MemoryCache()
        await l1_a.set("k", _entry("a"))
        await l1_b.set("k", _entry("b"))
        inv = CacheInvalidator({"L1": l1_a})
        inv.register_tier("L1", l1_b)
        assert await inv.clear_tier("L1") == 1
        assert await l1_b.keys() == []
        assert await l1_a.keys() == ["k"]
