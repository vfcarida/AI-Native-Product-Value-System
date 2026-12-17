"""Idempotency key generation and LRU + optional SQLite deduplication store (W5-01)."""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import sqlite3
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

DEFAULT_MAX_CACHE_SIZE = 10_000
DEFAULT_TTL_SECONDS = 24.0 * 3600.0

_CREATE_SQL = """
CREATE TABLE IF NOT EXISTS saga_idempotency_keys (
    idempotency_key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_saga_idempotency_expires
    ON saga_idempotency_keys (expires_at);
"""


def generate_idempotency_key(
    namespace: str,
    params: Mapping[str, Any] | None = None,
    *,
    explicit_key: str | None = None,
) -> str:
    """Build a deterministic SHA-256 key for ``(namespace, params)`` or a UUID4 if omitted."""
    if explicit_key is not None:
        cleaned = explicit_key.strip()
        if not cleaned:
            raise ValueError("explicit_key must be non-empty when provided")
        return cleaned
    ns = namespace.strip()
    if not ns:
        raise ValueError("namespace must be a non-empty string")
    if params is None:
        return f"{ns}:{uuid4().hex}"
    canonical = json.dumps(dict(params), sort_keys=True, separators=(",", ":"), default=str)
    digest = hashlib.sha256(f"{ns}:{canonical}".encode("utf-8")).hexdigest()
    return f"{ns}:{digest}"


@dataclass(frozen=True, slots=True)
class IdempotencyRecord:
    """Cached execution result bound to an expiration timestamp."""

    key: str
    value: Any
    created_at: float
    expires_at: float

    def is_expired(self, now: float | None = None) -> bool:
        """Return whether this ``IdempotencyRecord`` has passed its expiration time.

        Args:
            now: Input value for now.

        Returns:
            bool: Computed result of ``is_expired``.
        """
        ref = time.time() if now is None else now
        return ref >= self.expires_at


class IdempotencyStore:
    """Thread-safe 10K-entry LRU cache backed optionally by WAL-mode SQLite with TTL expiry."""

    def __init__(
        self,
        *,
        max_cache_size: int = DEFAULT_MAX_CACHE_SIZE,
        default_ttl_seconds: float = DEFAULT_TTL_SECONDS,
        sqlite_path: str | Path | None = None,
    ) -> None:
        if max_cache_size < 1:
            raise ValueError("max_cache_size must be >= 1")
        if default_ttl_seconds <= 0:
            raise ValueError("default_ttl_seconds must be > 0")
        self.max_cache_size = int(max_cache_size)
        self.default_ttl_seconds = float(default_ttl_seconds)
        self._lock = threading.RLock()
        self._cache: OrderedDict[str, IdempotencyRecord] = OrderedDict()
        self._inflight: dict[str, asyncio.Lock] = {}
        self._conn: sqlite3.Connection | None = None

        if sqlite_path is not None:
            is_mem = str(sqlite_path) == ":memory:"
            if not is_mem:
                Path(sqlite_path).parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(
                ":memory:" if is_mem else str(sqlite_path),
                check_same_thread=False,
            )
            if not is_mem:
                self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.executescript(_CREATE_SQL)
            self._conn.commit()

    def _put_cache(self, record: IdempotencyRecord) -> None:
        self._cache[record.key] = record
        self._cache.move_to_end(record.key)
        while len(self._cache) > self.max_cache_size:
            self._cache.popitem(last=False)

    def get(self, key: str, *, now: float | None = None) -> tuple[bool, Any]:
        """Return ``(hit, cached_value)`` respecting TTL expiration across memory and SQLite."""
        ref = time.time() if now is None else now
        with self._lock:
            rec = self._cache.get(key)
            if rec is not None:
                if rec.is_expired(ref):
                    self._cache.pop(key, None)
                    if self._conn is not None:
                        with self._conn:
                            self._conn.execute(
                                "DELETE FROM saga_idempotency_keys WHERE idempotency_key = ?",
                                (key,),
                            )
                    return False, None
                self._cache.move_to_end(key)
                return True, rec.value

            if self._conn is not None:
                row = self._conn.execute(
                    "SELECT value_json, created_at, expires_at "
                    "FROM saga_idempotency_keys WHERE idempotency_key = ?",
                    (key,),
                ).fetchone()
                if row is not None:
                    val_json, created_at, expires_at = row
                    if ref >= float(expires_at):
                        with self._conn:
                            self._conn.execute(
                                "DELETE FROM saga_idempotency_keys WHERE idempotency_key = ?",
                                (key,),
                            )
                        return False, None
                    decoded = json.loads(val_json)
                    loaded = IdempotencyRecord(key, decoded, float(created_at), float(expires_at))
                    self._put_cache(loaded)
                    return True, decoded
        return False, None

    def contains(self, key: str, *, now: float | None = None) -> bool:
        """Return ``True`` when an unexpired entry is stored for ``key``."""
        hit, _ = self.get(key, now=now)
        return hit

    def set(
        self,
        key: str,
        value: Any,
        *,
        ttl_seconds: float | None = None,
        now: float | None = None,
    ) -> IdempotencyRecord:
        """Store ``value`` under ``key`` with TTL expiration (default 24 hours)."""
        if not key:
            raise ValueError("Idempotency key must be non-empty")
        ttl = self.default_ttl_seconds if ttl_seconds is None else float(ttl_seconds)
        if ttl <= 0:
            raise ValueError("ttl_seconds must be > 0")
        created = time.time() if now is None else now
        record = IdempotencyRecord(
            key=key, value=value, created_at=created, expires_at=created + ttl
        )
        with self._lock:
            self._put_cache(record)
            if self._conn is not None:
                encoded = json.dumps(value, default=str, separators=(",", ":"))
                with self._conn:
                    self._conn.execute(
                        "INSERT OR REPLACE INTO saga_idempotency_keys "
                        "(idempotency_key, value_json, created_at, expires_at) VALUES (?, ?, ?, ?)",
                        (key, encoded, record.created_at, record.expires_at),
                    )
        return record

    def delete(self, key: str) -> bool:
        """Remove ``key`` from memory and backing SQLite store if present."""
        with self._lock:
            existed = self._cache.pop(key, None) is not None
            if self._conn is not None:
                with self._conn:
                    cur = self._conn.execute(
                        "DELETE FROM saga_idempotency_keys WHERE idempotency_key = ?",
                        (key,),
                    )
                    existed = existed or cur.rowcount > 0
            return existed

    def purge_expired(self, *, now: float | None = None) -> int:
        """Evict expired entries and return the number of keys removed."""
        ref = time.time() if now is None else now
        removed = 0
        with self._lock:
            expired_keys = [k for k, rec in self._cache.items() if rec.is_expired(ref)]
            for key in expired_keys:
                self._cache.pop(key, None)
                removed += 1
            if self._conn is not None:
                with self._conn:
                    cur = self._conn.execute(
                        "DELETE FROM saga_idempotency_keys WHERE expires_at <= ?",
                        (ref,),
                    )
                    removed = max(removed, cur.rowcount)
        return removed

    def size(self) -> int:
        """Return the number of entries currently resident in the LRU cache."""
        with self._lock:
            return len(self._cache)

    async def execute_once(
        self,
        key: str,
        fn: Callable[[], Any],
        *,
        ttl_seconds: float | None = None,
    ) -> tuple[Any, bool]:
        """Run ``fn`` at most once per unexpired ``key``; returns ``(result, from_cache)``."""
        hit, cached = self.get(key)
        if hit:
            return cached, True

        with self._lock:
            key_lock = self._inflight.setdefault(key, asyncio.Lock())
        async with key_lock:
            hit_after, cached_after = self.get(key)
            if hit_after:
                return cached_after, True
            raw = fn()
            value = await raw if inspect.isawaitable(raw) else raw
            self.set(key, value, ttl_seconds=ttl_seconds)
            return value, False

    def close(self) -> None:
        """Close the optional SQLite connection if opened."""
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None


__all__ = [
    "DEFAULT_MAX_CACHE_SIZE",
    "DEFAULT_TTL_SECONDS",
    "IdempotencyRecord",
    "IdempotencyStore",
    "generate_idempotency_key",
]
