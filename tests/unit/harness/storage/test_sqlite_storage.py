"""Unit tests for WAL-mode SQLiteStorage backend (W4-03)."""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

import pytest

from product_value_system.harness.storage.base import (
    StorageKeyNotFoundError,
    StoragePermissionError,
    StorageUnavailableError,
)
from product_value_system.harness.storage.sqlite_storage import SQLiteStorage

pytestmark = pytest.mark.unit


async def test_sqlite_save_and_load_file(tmp_path: Path) -> None:
    db = tmp_path / "nested" / "cp.db"
    store = SQLiteStorage(db)
    await store.save("cp_1", b"\x01\x02data", {"agent_type": "discovery", "step": 2})
    data, meta = await store.load("cp_1")
    assert data == b"\x01\x02data"
    assert meta == {"agent_type": "discovery", "step": 2}
    await store.close()


async def test_sqlite_persists_across_reopen(tmp_path: Path) -> None:
    db = tmp_path / "persist.db"
    s1 = SQLiteStorage(db)
    await s1.save("cp_persist", b"durable", {"v": 1})
    await s1.close()

    s2 = SQLiteStorage(db)
    assert await s2.load("cp_persist") == (b"durable", {"v": 1})
    await s2.close()


async def test_sqlite_enables_wal_mode_on_disk(tmp_path: Path) -> None:
    db = tmp_path / "wal.db"
    store = SQLiteStorage(db)
    mode = store._conn.execute("PRAGMA journal_mode;").fetchone()[0]
    assert str(mode).lower() == "wal"
    await store.close()


async def test_sqlite_in_memory_mode() -> None:
    store = SQLiteStorage(":memory:")
    await store.save("k", b"v", {"ok": True})
    assert await store.load("k") == (b"v", {"ok": True})
    await store.close()


async def test_sqlite_overwrite_replaces_blob_and_metadata(tmp_path: Path) -> None:
    store = SQLiteStorage(tmp_path / "ov.db")
    await store.save("k1", b"first", {"v": 1})
    await store.save("k1", b"second", {"v": 2})
    assert await store.load("k1") == (b"second", {"v": 2})
    await store.close()


async def test_sqlite_rejects_empty_key(tmp_path: Path) -> None:
    store = SQLiteStorage(tmp_path / "empty.db")
    with pytest.raises(ValueError, match="non-empty"):
        await store.save("", b"x", {})
    await store.close()


async def test_sqlite_load_missing_key_raises(tmp_path: Path) -> None:
    store = SQLiteStorage(tmp_path / "miss.db")
    with pytest.raises(StorageKeyNotFoundError):
        await store.load("does_not_exist")
    await store.close()


async def test_sqlite_list_all_prefix_and_wildcards(tmp_path: Path) -> None:
    store = SQLiteStorage(tmp_path / "list.db")
    await store.save("a_1", b"1", {})
    await store.save("a%2", b"2", {})
    await store.save("ab3", b"3", {})
    assert await store.list() == ["a%2", "a_1", "ab3"]
    assert await store.list(prefix="a_") == ["a_1"]
    assert await store.list(prefix="a%") == ["a%2"]
    await store.close()


async def test_sqlite_delete_existing_and_missing(tmp_path: Path) -> None:
    store = SQLiteStorage(tmp_path / "del.db")
    await store.save("k1", b"1", {})
    assert await store.delete("k1") is True
    assert await store.delete("k1") is False
    await store.close()


async def test_sqlite_health_check_true_then_false_after_close(tmp_path: Path) -> None:
    store = SQLiteStorage(tmp_path / "hc.db")
    assert await store.health_check() is True
    await store.close()
    assert await store.health_check() is False


async def test_sqlite_close_is_idempotent(tmp_path: Path) -> None:
    store = SQLiteStorage(tmp_path / "idem.db")
    await store.close()
    await store.close()
    assert await store.health_check() is False


async def test_sqlite_operations_after_close_raise_unavailable(tmp_path: Path) -> None:
    store = SQLiteStorage(tmp_path / "closed.db", max_retries=1, retry_base_delay_seconds=0.001)
    await store.close()
    with pytest.raises(StorageUnavailableError):
        await store.load("k")


async def test_sqlite_retries_transient_operational_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = SQLiteStorage(tmp_path / "retry.db", max_retries=3, retry_base_delay_seconds=0.001)
    orig = store._save_sync
    attempts = {"n": 0}

    def flaky(key: str, data: bytes, meta: dict[str, object]) -> None:
        attempts["n"] += 1
        if attempts["n"] < 2:
            raise sqlite3.OperationalError("database is locked")
        orig(key, data, dict(meta))

    monkeypatch.setattr(store, "_save_sync", flaky)
    await store.save("k1", b"ok", {})
    assert attempts["n"] == 2
    assert await store.load("k1") == (b"ok", {})
    await store.close()


async def test_sqlite_fails_fast_on_permission_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = SQLiteStorage(tmp_path / "perm.db", max_retries=3, retry_base_delay_seconds=0.001)
    attempts = {"n": 0}

    def denied(_key: str, _data: bytes, _meta: dict[str, object]) -> None:
        attempts["n"] += 1
        raise PermissionError("permission denied")

    monkeypatch.setattr(store, "_save_sync", denied)
    with pytest.raises(StoragePermissionError):
        await store.save("k1", b"x", {})
    assert attempts["n"] == 1
    await store.close()


async def test_sqlite_concurrent_writes(tmp_path: Path) -> None:
    store = SQLiteStorage(tmp_path / "conc.db")
    await asyncio.gather(*(store.save(f"k_{i:02d}", f"v{i}".encode(), {"i": i}) for i in range(25)))
    keys = await store.list(prefix="k_")
    assert len(keys) == 25
    await store.close()
