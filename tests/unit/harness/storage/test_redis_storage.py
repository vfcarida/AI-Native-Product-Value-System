"""Unit tests for RedisStorage using an injected async Redis client double (W4-03)."""

from __future__ import annotations

import fnmatch
import time
from collections.abc import AsyncIterator
from typing import Any

import pytest

from product_value_system.harness.storage.base import (
    StorageKeyNotFoundError,
    StoragePermissionError,
    StorageUnavailableError,
)
from product_value_system.harness.storage.redis_storage import RedisStorage

pytestmark = pytest.mark.unit


class AuthenticationError(RuntimeError):
    """Simulated permanent authentication rejection from Redis."""


class _FakePipeline:
    def __init__(self, client: FakeAsyncRedis) -> None:
        self._client = client
        self._ops: list[tuple[str, bytes, int | None]] = []

    def set(self, key: str, value: bytes, ex: int | None = None) -> _FakePipeline:
        self._ops.append((key, bytes(value), ex))
        return self

    async def execute(self) -> list[bool]:
        self._client.pipeline_executions += 1
        for key, value, ex in self._ops:
            await self._client.set(key, value, ex=ex)
        return [True] * len(self._ops)


class FakeAsyncRedis:
    """In-memory async subset matching ``redis.asyncio.Redis`` used by ``RedisStorage``."""

    def __init__(self, *, use_pipeline: bool = True) -> None:
        self.store: dict[str, tuple[bytes, float | None]] = {}
        self.ttls: dict[str, int | None] = {}
        self.use_pipeline = use_pipeline
        self.pipeline_executions = 0
        self.fail_next_get = 0
        self.auth_fail = False
        self.ping_ok = True
        self.closed = False
        if not use_pipeline:
            self.pipeline = None  # type: ignore[assignment]

    def pipeline(self, transaction: bool = True) -> _FakePipeline:
        _ = transaction
        return _FakePipeline(self)

    def _evict_if_expired(self, key: str) -> None:
        item = self.store.get(key)
        if item is not None and item[1] is not None and time.monotonic() >= item[1]:
            self.store.pop(key, None)

    async def set(self, key: str, value: bytes, ex: int | None = None) -> bool:
        if self.auth_fail:
            raise AuthenticationError("auth rejected")
        expires = time.monotonic() + ex if ex is not None else None
        self.store[key] = (bytes(value), expires)
        self.ttls[key] = ex
        return True

    async def get(self, key: str) -> bytes | None:
        if self.auth_fail:
            raise AuthenticationError("auth rejected")
        if self.fail_next_get > 0:
            self.fail_next_get -= 1
            raise TimeoutError("transient read timeout")
        self._evict_if_expired(key)
        item = self.store.get(key)
        return item[0] if item is not None else None

    async def delete(self, *keys: str) -> int:
        removed = 0
        for key in keys:
            if self.store.pop(key, None) is not None:
                removed += 1
        return removed

    async def scan_iter(self, match: str = "*") -> AsyncIterator[bytes]:
        for key in list(self.store.keys()):
            self._evict_if_expired(key)
            if key in self.store and fnmatch.fnmatch(key, match):
                yield key.encode("utf-8")

    async def ping(self) -> bool:
        if not self.ping_ok:
            raise ConnectionError("redis unreachable")
        return True

    async def aclose(self) -> None:
        self.closed = True


def test_redis_validates_init_arguments() -> None:
    with pytest.raises(ValueError, match="redis_url"):
        RedisStorage(redis_url=None, client=None)
    with pytest.raises(ValueError, match="default_ttl_seconds"):
        RedisStorage(client=FakeAsyncRedis(), default_ttl_seconds=0)


async def test_redis_save_and_load_via_pipeline() -> None:
    fake = FakeAsyncRedis()
    store = RedisStorage(client=fake, key_prefix="test:")
    await store.save("cp_1", b"blob", {"step": 3})
    assert fake.pipeline_executions == 1
    assert await store.load("cp_1") == (b"blob", {"step": 3})


async def test_redis_save_without_pipeline_support() -> None:
    fake = FakeAsyncRedis(use_pipeline=False)
    store = RedisStorage(client=fake)
    await store.save("cp_2", b"blob2", {"step": 4})
    assert await store.load("cp_2") == (b"blob2", {"step": 4})


async def test_redis_applies_default_and_override_ttl() -> None:
    fake = FakeAsyncRedis()
    store = RedisStorage(client=fake, key_prefix="p:", default_ttl_seconds=60)
    await store.save("k1", b"a", {})
    assert fake.ttls["p:data:k1"] == 60
    assert fake.ttls["p:meta:k1"] == 60
    await store.save("k2", b"b", {}, ttl_seconds=120)
    assert fake.ttls["p:data:k2"] == 120


async def test_redis_rejects_empty_key() -> None:
    store = RedisStorage(client=FakeAsyncRedis())
    with pytest.raises(ValueError, match="non-empty"):
        await store.save("", b"a", {})


async def test_redis_load_missing_raises() -> None:
    store = RedisStorage(client=FakeAsyncRedis())
    with pytest.raises(StorageKeyNotFoundError):
        await store.load("nope")


async def test_redis_load_handles_missing_metadata_key() -> None:
    fake = FakeAsyncRedis()
    store = RedisStorage(client=fake, key_prefix="p:")
    await fake.set("p:data:raw", b"only-data")
    assert await store.load("raw") == (b"only-data", {})


async def test_redis_list_with_and_without_prefix() -> None:
    fake = FakeAsyncRedis()
    store = RedisStorage(client=fake, key_prefix="p:")
    await store.save("disc_2", b"2", {})
    await store.save("disc_1", b"1", {})
    await store.save("plan_1", b"3", {})
    assert await store.list() == ["disc_1", "disc_2", "plan_1"]
    assert await store.list(prefix="disc_") == ["disc_1", "disc_2"]


async def test_redis_list_supports_sync_iterator() -> None:
    class SyncScanClient(FakeAsyncRedis):
        def scan_iter(self, match: str = "*") -> Any:  # type: ignore[override]
            return [k for k in self.store if fnmatch.fnmatch(k, match)]

    store = RedisStorage(client=SyncScanClient(), key_prefix="p:")
    await store.save("x1", b"1", {})
    assert await store.list() == ["x1"]


async def test_redis_delete_existing_and_missing() -> None:
    store = RedisStorage(client=FakeAsyncRedis())
    await store.save("k1", b"1", {})
    assert await store.delete("k1") is True
    assert await store.delete("k1") is False


async def test_redis_retries_transient_timeout() -> None:
    fake = FakeAsyncRedis()
    store = RedisStorage(client=fake, max_retries=3, retry_base_delay_seconds=0.001)
    await store.save("k1", b"ok", {"v": 1})
    fake.fail_next_get = 2
    assert await store.load("k1") == (b"ok", {"v": 1})


async def test_redis_raises_unavailable_when_retries_exhausted() -> None:
    fake = FakeAsyncRedis()
    store = RedisStorage(client=fake, max_retries=2, retry_base_delay_seconds=0.001)
    await store.save("k1", b"ok", {})
    fake.fail_next_get = 5
    with pytest.raises(StorageUnavailableError, match="load"):
        await store.load("k1")


async def test_redis_fails_fast_on_auth_error() -> None:
    fake = FakeAsyncRedis(use_pipeline=False)
    fake.auth_fail = True
    store = RedisStorage(client=fake, max_retries=3, retry_base_delay_seconds=0.001)
    with pytest.raises(StoragePermissionError):
        await store.save("k1", b"x", {})


async def test_redis_health_check_and_unowned_close() -> None:
    fake = FakeAsyncRedis()
    store = RedisStorage(client=fake)
    assert await store.health_check() is True
    fake.ping_ok = False
    assert await store.health_check() is False
    await store.close()
    assert fake.closed is False  # caller owns injected client


async def test_redis_missing_driver_reports_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    import builtins

    real_import = builtins.__import__

    def block_redis(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "redis" or name.startswith("redis."):
            raise ImportError("No module named 'redis'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", block_redis)
    store = RedisStorage(redis_url="redis://localhost:6379/0", max_retries=1)
    assert await store.health_check() is False
    with pytest.raises(StorageUnavailableError, match="Optional dependency 'redis'"):
        await store.load("any")
