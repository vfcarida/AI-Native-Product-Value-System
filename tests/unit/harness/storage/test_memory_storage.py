"""Unit tests for InMemoryStorage backend (W4-03)."""

from __future__ import annotations

import pytest

from product_value_system.harness.storage.base import StorageKeyNotFoundError
from product_value_system.harness.storage.memory_storage import InMemoryStorage

pytestmark = pytest.mark.unit


async def test_memory_save_and_load_roundtrip() -> None:
    store = InMemoryStorage()
    await store.save("k1", b"payload", {"step": 1})
    data, meta = await store.load("k1")
    assert data == b"payload"
    assert meta == {"step": 1}


async def test_memory_save_defensive_copy() -> None:
    store = InMemoryStorage()
    meta = {"nested": [1, 2]}
    await store.save("k1", b"abc", meta)
    meta["nested"].append(3)
    _, loaded = await store.load("k1")
    assert loaded == {"nested": [1, 2]}


async def test_memory_load_defensive_copy() -> None:
    store = InMemoryStorage()
    await store.save("k1", b"abc", {"nested": [1]})
    _, loaded = await store.load("k1")
    loaded["nested"].append(99)
    _, again = await store.load("k1")
    assert again == {"nested": [1]}


async def test_memory_overwrite_existing_key() -> None:
    store = InMemoryStorage()
    await store.save("k1", b"old", {"v": 1})
    await store.save("k1", b"new", {"v": 2})
    assert await store.load("k1") == (b"new", {"v": 2})


async def test_memory_rejects_empty_key() -> None:
    store = InMemoryStorage()
    with pytest.raises(ValueError, match="non-empty"):
        await store.save("", b"x", {})


async def test_memory_load_missing_raises() -> None:
    store = InMemoryStorage()
    with pytest.raises(StorageKeyNotFoundError):
        await store.load("missing")


async def test_memory_list_all_and_prefix() -> None:
    store = InMemoryStorage()
    await store.save("cp_b", b"1", {})
    await store.save("cp_a", b"2", {})
    await store.save("other", b"3", {})
    assert await store.list() == ["cp_a", "cp_b", "other"]
    assert await store.list(prefix="cp_") == ["cp_a", "cp_b"]


async def test_memory_delete_existing_and_missing() -> None:
    store = InMemoryStorage()
    await store.save("k1", b"x", {})
    assert await store.delete("k1") is True
    assert await store.delete("k1") is False


async def test_memory_clear_and_total_bytes() -> None:
    store = InMemoryStorage()
    await store.save("a", b"1234", {})
    await store.save("b", b"56789", {})
    assert store.total_bytes() == 9
    store.clear()
    assert store.total_bytes() == 0
    assert await store.list() == []


async def test_memory_health_check_and_close() -> None:
    store = InMemoryStorage()
    assert await store.health_check() is True
    await store.close()
    assert store.storage_type == "memory"
