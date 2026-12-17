"""WAL-mode SQLite checkpoint storage backend for single-instance persistence (W4-03)."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from product_value_system.harness.storage.base import (
    BaseStorage,
    StorageKeyNotFoundError,
    retry_storage_op,
)

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS checkpoints (
    key TEXT PRIMARY KEY,
    data BLOB NOT NULL,
    metadata TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_checkpoints_updated_at ON checkpoints (updated_at);
"""


class SQLiteStorage(BaseStorage):
    """Atomic, thread-safe local filesystem persistence backed by stdlib ``sqlite3``."""

    storage_type = "sqlite"

    def __init__(
        self,
        db_path: str | Path = "data/checkpoints/agent_checkpoints.db",
        *,
        busy_timeout_ms: int = 5000,
        max_retries: int = 3,
        retry_base_delay_seconds: float = 0.02,
    ) -> None:
        self._is_memory = str(db_path) == ":memory:"
        self.db_path = Path(db_path) if not self._is_memory else Path(":memory:")
        self.busy_timeout_ms = busy_timeout_ms
        self.max_retries = max_retries
        self.retry_base_delay_seconds = retry_base_delay_seconds
        self._lock = threading.RLock()
        self._closed = False

        if not self._is_memory:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)

        self._conn = sqlite3.connect(
            ":memory:" if self._is_memory else str(self.db_path),
            timeout=busy_timeout_ms / 1000.0,
            check_same_thread=False,
        )
        with self._lock:
            if not self._is_memory:
                self._conn.execute("PRAGMA journal_mode=WAL;")
                self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._conn.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)};")
            self._conn.executescript(_CREATE_TABLE_SQL)
            self._conn.commit()

    def _ensure_open(self) -> None:
        if self._closed:
            raise sqlite3.ProgrammingError("SQLiteStorage connection is closed")

    def _save_sync(self, key: str, data: bytes, metadata: dict[str, Any]) -> None:
        meta_json = json.dumps(metadata, default=str, separators=(",", ":"))
        now = time.time()
        with self._lock:
            self._ensure_open()
            with self._conn:
                self._conn.execute(
                    """
                    INSERT OR REPLACE INTO checkpoints (key, data, metadata, size_bytes, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (key, sqlite3.Binary(data), meta_json, len(data), now),
                )

    def _load_sync(self, key: str) -> tuple[bytes, dict[str, Any]]:
        with self._lock:
            self._ensure_open()
            row = self._conn.execute(
                "SELECT data, metadata FROM checkpoints WHERE key = ?",
                (key,),
            ).fetchone()
        if row is None:
            raise StorageKeyNotFoundError(f"[sqlite] Checkpoint key not found: {key!r}")
        raw_blob, meta_json = row
        metadata = json.loads(meta_json) if meta_json else {}
        return bytes(raw_blob), metadata

    def _list_sync(self, prefix: str | None) -> list[str]:
        with self._lock:
            self._ensure_open()
            if prefix is None:
                rows = self._conn.execute("SELECT key FROM checkpoints ORDER BY key ASC").fetchall()
            else:
                escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                rows = self._conn.execute(
                    "SELECT key FROM checkpoints WHERE key LIKE ? ESCAPE '\\' ORDER BY key ASC",
                    (f"{escaped}%",),
                ).fetchall()
        return [str(r[0]) for r in rows]

    def _delete_sync(self, key: str) -> bool:
        with self._lock:
            self._ensure_open()
            with self._conn:
                cur = self._conn.execute("DELETE FROM checkpoints WHERE key = ?", (key,))
                return cur.rowcount > 0

    def _health_sync(self) -> bool:
        with self._lock:
            if self._closed:
                return False
            row = self._conn.execute("SELECT 1").fetchone()
            return bool(row and row[0] == 1)

    async def save(self, key: str, data: bytes, metadata: dict[str, Any]) -> None:
        """Execute save for ``SQLiteStorage``.

        Args:
            key: Input value for key.
            data: Input value for data.
            metadata: Input value for metadata.
        """
        if not key:
            raise ValueError("Storage key must be non-empty")
        await retry_storage_op(
            lambda: asyncio.to_thread(self._save_sync, key, data, metadata),
            storage_type=self.storage_type,
            operation="save",
            max_retries=self.max_retries,
            base_delay_seconds=self.retry_base_delay_seconds,
        )

    async def load(self, key: str) -> tuple[bytes, dict[str, Any]]:
        """Execute load for ``SQLiteStorage``.

        Args:
            key: Input value for key.

        Returns:
            tuple[bytes, dict[str, Any]]: Computed result of ``load``.
        """
        return await retry_storage_op(
            lambda: asyncio.to_thread(self._load_sync, key),
            storage_type=self.storage_type,
            operation="load",
            max_retries=self.max_retries,
            base_delay_seconds=self.retry_base_delay_seconds,
        )

    async def list(self, prefix: str | None = None) -> list[str]:
        """Execute list for ``SQLiteStorage``.

        Args:
            prefix: Input value for prefix.

        Returns:
            list[str]: Computed result of ``list``.
        """
        return await retry_storage_op(
            lambda: asyncio.to_thread(self._list_sync, prefix),
            storage_type=self.storage_type,
            operation="list",
            max_retries=self.max_retries,
            base_delay_seconds=self.retry_base_delay_seconds,
        )

    async def delete(self, key: str) -> bool:
        """Remove an entry for ``SQLiteStorage``.

        Args:
            key: Input value for key.

        Returns:
            bool: Computed result of ``delete``.
        """
        return await retry_storage_op(
            lambda: asyncio.to_thread(self._delete_sync, key),
            storage_type=self.storage_type,
            operation="delete",
            max_retries=self.max_retries,
            base_delay_seconds=self.retry_base_delay_seconds,
        )

    async def health_check(self) -> bool:
        """Verify operational readiness of the backing store or service for ``SQLiteStorage``.

        Returns:
            bool: Computed result of ``health_check``.
        """
        try:
            return await asyncio.to_thread(self._health_sync)
        except Exception:
            return False

    async def close(self) -> None:
        """Release underlying network or storage resources held by ``SQLiteStorage``."""
        def _close_sync() -> None:
            with self._lock:
                if not self._closed:
                    self._conn.close()
                    self._closed = True

        await asyncio.to_thread(_close_sync)


__all__ = ["SQLiteStorage"]
