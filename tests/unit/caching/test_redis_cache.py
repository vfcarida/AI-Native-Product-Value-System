"""Unit tests for L3 RedisCache: TTL, compression, pipelining, retries & fallback (25+ tests)."""

from __future__ import annotations

import fnmatch
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from product_value_system.caching.models import CacheEntry
from product_value_system.caching.redis_cache import RedisCache


class _FakePipeline:
    def __init__(self, store: _FakeAsyncRedis) -> None:
        self._store = store
        self._ops: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    def get(self, key: str) -> _FakePipeline:
        self._ops.append(("get", (key,), {}))
        return self

    def set(self, key: str, value: bytes, ex: int | None = None) -> _FakePipeline:
        self._ops.append(("set", (key, value), {"ex": ex}))
        return self

    async def execute(self) -> list[Any]:
        results: list[Any] = []
        for op, args, kwargs in self._ops:
            if op == "get":
                results.append(await self._store.get(*args))
            elif op == "set":
                results.append(await self._store.set(*args, **kwargs))
        return results


class _FakeAsyncRedis:
    def __init__(self, *, fail_times: int = 0) -> None:
        self._data: dict[str, tuple[bytes, float | None]] = {}
        self.fail_times = fail_times
        self.attempts = 0
        self.closed = False

    def _maybe_fail(self) -> None:
        self.attempts += 1
        if self.attempts <= self.fail_times:
            raise ConnectionError(f"Transient Redis failure #{self.attempts}")

    async def get(self, key: str) -> bytes | None:
        self._maybe_fail()
        item = self._data.get(key)
        if item is None:
            return None
        val, exp = item
        if exp is not None and time.monotonic() >= exp:
            del self._data[key]
            return None
        return val

    async def set(self, key: str, value: bytes, ex: int | None = None) -> bool:
        self._maybe_fail()
        exp = (time.monotonic() + ex) if ex is not None else None
        self._data[key] = (value, exp)
        return True

    async def delete(self, *keys: str) -> int:
        removed = 0
        for k in keys:
            if k in self._data:
                del self._data[k]
                removed += 1
        return removed

    async def keys(self, pattern: str = "*") -> list[bytes]:
        return [k.encode("utf-8") for k in list(self._data) if fnmatch.fnmatch(k, pattern)]

    def pipeline(self) -> _FakePipeline:
        return _FakePipeline(self)

    async def aclose(self) -> None:
        self.closed = True


def _entry(
    response: str = "redis reply", *, ttl: int = 3600, age_seconds: float = 0.0
) -> CacheEntry:
    ts = datetime.now(UTC) - timedelta(seconds=age_seconds)
    return CacheEntry(
        prompt_hash="h123",
        response=response,
        tokens_input=10,
        tokens_output=20,
        ttl=ttl,
        created_at=ts,
        last_accessed=ts,
        access_count=0,
        cache_tier="L3",
    )


class TestRedisCache:
    @pytest.mark.parametrize(
        "kwargs",
        [
            {"max_connections": 0},
            {"ttl": -1},
            {"max_retries": 0},
        ],
    )
    def test_invalid_init_rejected(self, kwargs: dict[str, object]) -> None:
        with pytest.raises(ValueError):
            RedisCache(**kwargs)  # type: ignore[arg-type]

    def test_invalid_url_and_missing_package_disable_gracefully(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        bad = RedisCache(url="http://not-redis")
        assert bad.enabled is False
        monkeypatch.setattr("product_value_system.caching.redis_cache.REDIS_ASYNC_AVAILABLE", False)
        no_pkg = RedisCache(url="redis://localhost:6379/0")
        assert no_pkg.enabled is False

    @pytest.mark.asyncio
    async def test_store_retrieve_and_key_prefix_isolation(self) -> None:
        fake = _FakeAsyncRedis()
        cache = RedisCache(client=fake, key_prefix="ns1:")
        await cache.set("k1", _entry("hello redis"))
        assert "ns1:k1" in fake._data
        got = await cache.get("k1")
        assert got is not None and got.response == "hello redis"
        assert got.cache_tier == "L3"

    @pytest.mark.asyncio
    async def test_auto_compression_above_threshold_only(self) -> None:
        fake = _FakeAsyncRedis()
        cache = RedisCache(client=fake, compression_threshold=500)
        await cache.set("small", _entry("tiny"))
        await cache.set("large", _entry("compressed payload " * 100))
        small_raw = fake._data["llm_cache:small"][0]
        large_raw = fake._data["llm_cache:large"][0]
        assert not small_raw.startswith(b"PVZC")
        assert large_raw.startswith(b"PVZC")
        got = await cache.get("large")
        assert got is not None and "compressed payload" in got.response

    @pytest.mark.asyncio
    async def test_ttl_expiration_and_zero_ttl(self) -> None:
        fake = _FakeAsyncRedis()
        cache = RedisCache(client=fake, ttl=0)
        await cache.set("no_ttl", _entry("forever", ttl=0))
        assert fake._data["llm_cache:no_ttl"][1] is None
        await cache.set("expired", _entry("old", ttl=5, age_seconds=10))
        assert await cache.get("expired") is None

    @pytest.mark.asyncio
    async def test_corrupt_redis_value_deleted_and_returns_miss(self) -> None:
        fake = _FakeAsyncRedis()
        cache = RedisCache(client=fake)
        fake._data["llm_cache:bad"] = (b"PVZCbroken", None)
        assert await cache.get("bad") is None
        assert "llm_cache:bad" not in fake._data

    @pytest.mark.asyncio
    async def test_transient_error_recovers_with_exponential_retry(self) -> None:
        fake = _FakeAsyncRedis(fail_times=2)
        cache = RedisCache(client=fake, max_retries=3, retry_base_delay=0.001)
        await cache.set("k1", _entry("saved"))
        assert fake.attempts == 3
        fake.fail_times = 0
        got = await cache.get("k1")
        assert got is not None and got.response == "saved"

    @pytest.mark.asyncio
    async def test_persistent_outage_degrades_gracefully_without_crashing(self) -> None:
        fake = _FakeAsyncRedis(fail_times=100)
        cache = RedisCache(client=fake, max_retries=2, retry_base_delay=0.001)
        await cache.set("k1", _entry("x"))
        assert await cache.get("k1") is None
        assert (await cache.metrics()).miss_count == 1

    @pytest.mark.asyncio
    async def test_pipelined_set_many_and_get_many(self) -> None:
        fake = _FakeAsyncRedis()
        cache = RedisCache(client=fake)
        entries = {f"key_{i}": _entry(f"resp_{i}") for i in range(50)}
        await cache.set_many(entries)
        found = await cache.get_many(list(entries.keys()) + ["missing_key"])
        assert len(found) == 50
        assert found["key_25"].response == "resp_25"
        assert (await cache.metrics()).hit_count == 50
        assert (await cache.metrics()).miss_count == 1

    @pytest.mark.asyncio
    async def test_delete_pattern_keys_clear_and_close(self) -> None:
        fake = _FakeAsyncRedis()
        cache = RedisCache(client=fake)
        await cache.set("user_1", _entry("r1"))
        await cache.set("user_2", _entry("r2"))
        await cache.set("sys_1", _entry("r3"))
        assert sorted(await cache.keys()) == ["sys_1", "user_1", "user_2"]
        removed = await cache.delete_pattern("user_*")
        assert removed == 2
        assert await cache.keys() == ["sys_1"]
        await cache.clear()
        assert await cache.keys() == []
        await cache.close()
        assert fake.closed is True

    @pytest.mark.asyncio
    async def test_disabled_cache_noops_cleanly(self) -> None:
        cache = RedisCache(url="http://invalid")
        assert await cache.get("k") is None
        await cache.set("k", _entry("r"))
        await cache.delete("k")
        assert await cache.get_many(["k"]) == {}
        await cache.set_many({"k": _entry("r")})
        assert await cache.keys() == []
        assert await cache.delete_pattern("*") == 0
        m = await cache.metrics()
        assert m.hit_count == 0

    @pytest.mark.asyncio
    @pytest.mark.parametrize("batch_size", [1, 10, 25, 60])
    async def test_bulk_pipeline_roundtrip_various_sizes(self, batch_size: int) -> None:
        fake = _FakeAsyncRedis()
        cache = RedisCache(client=fake)
        batch = {f"b_{i}": _entry(f"val_{i}") for i in range(batch_size)}
        await cache.set_many(batch)
        res = await cache.get_many(list(batch.keys()))
        assert len(res) == batch_size

    @pytest.mark.asyncio
    async def test_get_many_handles_corrupt_and_expired_items(self) -> None:
        fake = _FakeAsyncRedis()
        cache = RedisCache(client=fake)
        await cache.set("good", _entry("ok"))
        await cache.set("expired", _entry("old", ttl=1, age_seconds=5))
        fake._data["llm_cache:corrupt"] = (b"PVZCbad", None)
        res = await cache.get_many(["good", "expired", "corrupt"])
        assert list(res.keys()) == ["good"]

    @pytest.mark.asyncio
    async def test_get_many_and_set_many_fallback_without_pipeline(self) -> None:
        class _NoPipeRedis:
            def __init__(self) -> None:
                self.store: dict[str, bytes] = {}

            async def set(self, key: str, value: bytes, ex: int | None = None) -> bool:
                self.store[key] = value
                return True

            async def mget(self, keys: list[str]) -> list[bytes | None]:
                return [self.store.get(k) for k in keys]

        client = _NoPipeRedis()
        cache = RedisCache(client=client, ttl=0)
        await cache.set_many({"a": _entry("va", ttl=0), "b": _entry("vb", ttl=60)})
        found = await cache.get_many(["a", "b", "missing"])
        assert set(found.keys()) == {"a", "b"}
        assert found["a"].response == "va"

    @pytest.mark.asyncio
    async def test_set_many_pipeline_handles_zero_ttl_and_empty(self) -> None:
        fake = _FakeAsyncRedis()
        cache = RedisCache(client=fake, ttl=0)
        await cache.set_many({})
        await cache.set_many({"k0": _entry("v0", ttl=0)})
        got = await cache.get("k0")
        assert got is not None and got.response == "v0"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("method_name", ["delete", "keys", "delete_pattern", "clear"])
    async def test_operation_errors_degrade_gracefully(self, method_name: str) -> None:
        class _BrokenRedis:
            async def delete(self, *keys: str) -> int:
                raise ConnectionError("down")

            async def keys(self, pattern: str = "*") -> list[bytes]:
                raise ConnectionError("down")

        cache = RedisCache(client=_BrokenRedis(), max_retries=1, retry_base_delay=0.001)
        if method_name == "delete":
            await cache.delete("k")
        elif method_name == "keys":
            assert await cache.keys() == []
        elif method_name == "delete_pattern":
            assert await cache.delete_pattern("u_*") == 0
        else:
            await cache.clear()

    @pytest.mark.asyncio
    async def test_delete_pattern_no_matches_returns_zero(self) -> None:
        fake = _FakeAsyncRedis()
        cache = RedisCache(client=fake)
        assert await cache.delete_pattern("does_not_exist_*") == 0

    @pytest.mark.asyncio
    async def test_close_supports_sync_close_fallback_and_ignores_errors(self) -> None:
        closed_flag = {"called": False}

        class _SyncCloseClient:
            async def close(self) -> None:
                closed_flag["called"] = True

        cache = RedisCache(client=_SyncCloseClient())
        await cache.close()
        assert closed_flag["called"] is True

        class _BadCloseClient:
            async def aclose(self) -> None:
                raise RuntimeError("close err")

        cache2 = RedisCache(client=_BadCloseClient())
        await cache2.close()  # should not raise
