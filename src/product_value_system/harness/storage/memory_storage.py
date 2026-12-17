"""Thread-safe in-memory checkpoint storage backend for tests and local dev (W4-03)."""

from __future__ import annotations

import copy
import threading
from typing import Any

from product_value_system.harness.storage.base import BaseStorage, StorageKeyNotFoundError


class InMemoryStorage(BaseStorage):
    """Ephemeral in-process implementation of :class:`BaseStorage`."""

    storage_type = "memory"

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._data: dict[str, bytes] = {}
        self._metadata: dict[str, dict[str, Any]] = {}
        self._healthy = True

    async def save(self, key: str, data: bytes, metadata: dict[str, Any]) -> None:
        """Execute save for ``InMemoryStorage``.

        Args:
            key: Input value for key.
            data: Input value for data.
            metadata: Input value for metadata.
        """
        if not key:
            raise ValueError("Storage key must be non-empty")
        with self._lock:
            self._data[key] = bytes(data)
            self._metadata[key] = copy.deepcopy(metadata)

    async def load(self, key: str) -> tuple[bytes, dict[str, Any]]:
        """Execute load for ``InMemoryStorage``.

        Args:
            key: Input value for key.

        Returns:
            tuple[bytes, dict[str, Any]]: Computed result of ``load``.
        """
        with self._lock:
            if key not in self._data:
                raise StorageKeyNotFoundError(f"[memory] Checkpoint key not found: {key!r}")
            return bytes(self._data[key]), copy.deepcopy(self._metadata.get(key, {}))

    async def list(self, prefix: str | None = None) -> list[str]:
        """Execute list for ``InMemoryStorage``.

        Args:
            prefix: Input value for prefix.

        Returns:
            list[str]: Computed result of ``list``.
        """
        with self._lock:
            keys = sorted(self._data.keys())
            if prefix is None:
                return keys
            return [k for k in keys if k.startswith(prefix)]

    async def delete(self, key: str) -> bool:
        """Remove an entry for ``InMemoryStorage``.

        Args:
            key: Input value for key.

        Returns:
            bool: Computed result of ``delete``.
        """
        with self._lock:
            existed = key in self._data
            self._data.pop(key, None)
            self._metadata.pop(key, None)
            return existed

    async def health_check(self) -> bool:
        """Verify operational readiness of the backing store or service for ``InMemoryStorage``.

        Returns:
            bool: Computed result of ``health_check``.
        """
        with self._lock:
            return self._healthy

    def clear(self) -> None:
        """Remove all stored entries."""
        with self._lock:
            self._data.clear()
            self._metadata.clear()

    def total_bytes(self) -> int:
        """Return cumulative raw payload bytes stored in memory."""
        with self._lock:
            return sum(len(blob) for blob in self._data.values())


__all__ = ["InMemoryStorage"]
