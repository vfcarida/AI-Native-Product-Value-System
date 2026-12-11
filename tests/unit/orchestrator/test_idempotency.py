"""Unit tests for idempotency key generation and IdempotencyStore (W5-01)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from product_value_system.orchestrator import IdempotencyStore, generate_idempotency_key
from product_value_system.orchestrator.idempotency import IdempotencyRecord

pytestmark = pytest.mark.unit


def test_generate_key_deterministic_regardless_of_dict_order() -> None:
    k1 = generate_idempotency_key("booking", {"b": 2, "a": 1})
    k2 = generate_idempotency_key("booking", {"a": 1, "b": 2})
    assert k1 == k2
    assert k1.startswith("booking:")


def test_generate_key_differs_on_different_params() -> None:
    assert generate_idempotency_key("ns", {"id": 1}) != generate_idempotency_key("ns", {"id": 2})


def test_generate_key_random_without_params() -> None:
    assert generate_idempotency_key("ns") != generate_idempotency_key("ns")


def test_generate_key_explicit_and_validation() -> None:
    assert generate_idempotency_key("ns", explicit_key="  custom-1  ") == "custom-1"
    with pytest.raises(ValueError, match="explicit_key"):
        generate_idempotency_key("ns", explicit_key="   ")
    with pytest.raises(ValueError, match="namespace"):
        generate_idempotency_key("  ", {"x": 1})


def test_store_invalid_init_raises() -> None:
    with pytest.raises(ValueError, match="max_cache_size"):
        IdempotencyStore(max_cache_size=0)
    with pytest.raises(ValueError, match="default_ttl_seconds"):
        IdempotencyStore(default_ttl_seconds=0)


def test_store_set_get_contains_delete() -> None:
    store = IdempotencyStore()
    assert store.get("missing") == (False, None)
    assert store.contains("missing") is False
    rec = store.set("k1", {"ok": True}, now=100.0, ttl_seconds=60.0)
    assert isinstance(rec, IdempotencyRecord)
    assert store.get("k1", now=120.0) == (True, {"ok": True})
    assert store.contains("k1", now=159.9) is True
    assert store.delete("k1") is True
    assert store.delete("k1") is False


def test_store_set_validation() -> None:
    store = IdempotencyStore()
    with pytest.raises(ValueError, match="non-empty"):
        store.set("", "v")
    with pytest.raises(ValueError, match="ttl_seconds"):
        store.set("k", "v", ttl_seconds=-1.0)


def test_store_lru_eviction_preserves_recently_read() -> None:
    store = IdempotencyStore(max_cache_size=2)
    store.set("k1", 1, now=1.0)
    store.set("k2", 2, now=2.0)
    assert store.get("k1", now=3.0) == (True, 1)
    store.set("k3", 3, now=4.0)
    assert store.size() == 2
    assert store.contains("k2", now=5.0) is False
    assert store.contains("k1", now=5.0) is True
    assert store.contains("k3", now=5.0) is True


def test_store_ttl_expiration_in_memory() -> None:
    store = IdempotencyStore(default_ttl_seconds=10.0)
    store.set("k1", "val", now=100.0)
    assert store.get("k1", now=109.0) == (True, "val")
    assert store.get("k1", now=110.0) == (False, None)
    assert store.size() == 0


def test_store_purge_expired() -> None:
    store = IdempotencyStore()
    store.set("old1", 1, ttl_seconds=5.0, now=10.0)
    store.set("old2", 2, ttl_seconds=10.0, now=10.0)
    store.set("fresh", 3, ttl_seconds=100.0, now=10.0)
    assert store.purge_expired(now=25.0) == 2
    assert store.size() == 1
    assert store.contains("fresh", now=25.0) is True


def test_store_sqlite_reopen_persistence(tmp_path: Path) -> None:
    db_file = tmp_path / "idem.db"
    s1 = IdempotencyStore(sqlite_path=db_file, default_ttl_seconds=300.0)
    s1.set("persisted", {"amount": 42}, now=1000.0)
    s1.close()

    s2 = IdempotencyStore(sqlite_path=db_file, default_ttl_seconds=300.0)
    assert s2.get("persisted", now=1050.0) == (True, {"amount": 42})
    assert s2.size() == 1
    s2.close()


def test_store_sqlite_expiry_on_cold_and_warm_read(tmp_path: Path) -> None:
    db_file = tmp_path / "idem_exp.db"
    s1 = IdempotencyStore(sqlite_path=db_file, default_ttl_seconds=10.0)
    s1.set("warm", "w", now=100.0)
    s1.set("cold", "c", now=100.0)
    assert s1.get("warm", now=120.0) == (False, None)
    s1.close()

    s2 = IdempotencyStore(sqlite_path=db_file, default_ttl_seconds=10.0)
    assert s2.get("cold", now=120.0) == (False, None)
    s2.close()


def test_store_sqlite_delete_and_purge() -> None:
    store = IdempotencyStore(sqlite_path=":memory:")
    store.set("a", 1, ttl_seconds=5.0, now=10.0)
    store.set("b", 2, ttl_seconds=50.0, now=10.0)
    assert store.delete("b") is True
    assert store.purge_expired(now=20.0) == 1
    store.close()
    store.close()


async def test_execute_once_sync_and_cached() -> None:
    store = IdempotencyStore()
    calls = 0

    def _compute() -> dict[str, int]:
        nonlocal calls
        calls += 1
        return {"n": calls}

    v1, c1 = await store.execute_once("sync-key", _compute)
    v2, c2 = await store.execute_once("sync-key", _compute)
    assert (v1, c1) == ({"n": 1}, False)
    assert (v2, c2) == ({"n": 1}, True)
    assert calls == 1


async def test_execute_once_deduplicates_concurrent_async_calls() -> None:
    store = IdempotencyStore()
    calls = 0

    async def _slow() -> str:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.02)
        return "single-result"

    results = await asyncio.gather(*(store.execute_once("dup", _slow) for _ in range(8)))
    assert calls == 1
    assert all(val == "single-result" for val, _ in results)
    assert sum(1 for _, cached in results if not cached) == 1
    assert sum(1 for _, cached in results if cached) == 7


async def test_execute_once_does_not_cache_exceptions() -> None:
    store = IdempotencyStore()
    attempts = 0

    async def _flaky() -> str:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("transient")
        return "ok"

    with pytest.raises(RuntimeError, match="transient"):
        await store.execute_once("flaky", _flaky)
    val, cached = await store.execute_once("flaky", _flaky)
    assert (val, cached) == ("ok", False)
    assert attempts == 2


def test_store_caches_none_value_distinctly_from_miss() -> None:
    store = IdempotencyStore()
    store.set("nullable", None)
    assert store.get("nullable") == (True, None)


def test_store_capacity_ten_thousand_bound() -> None:
    store = IdempotencyStore(max_cache_size=100)
    for i in range(150):
        store.set(f"k-{i}", i)
    assert store.size() == 100
    assert store.contains("k-0") is False
    assert store.contains("k-149") is True


def test_store_sqlite_cold_read_after_lru_eviction(tmp_path: Path) -> None:
    db_file = tmp_path / "lru_sql.db"
    store = IdempotencyStore(max_cache_size=1, sqlite_path=db_file)
    store.set("first", "one", now=100.0)
    store.set("second", "two", now=101.0)
    assert store.get("first", now=102.0) == (True, "one")
    store.close()


def test_record_is_expired_boundary() -> None:
    rec = IdempotencyRecord(key="k", value=1, created_at=10.0, expires_at=20.0)
    assert rec.is_expired(19.999) is False
    assert rec.is_expired(20.0) is True
