"""Abstract storage backend interface and transient retry helper (W4-03)."""

from __future__ import annotations

import asyncio
import logging
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

logger = logging.getLogger(__name__)

_T = TypeVar("_T")


class StorageError(Exception):
    """Base error raised by checkpoint storage backends."""


class StorageKeyNotFoundError(StorageError):
    """Raised when a requested checkpoint key does not exist in storage."""


class StorageUnavailableError(StorageError):
    """Raised when a storage backend is unreachable or exhausts transient retries."""


class StoragePermissionError(StorageError):
    """Raised on non-retryable authentication or filesystem permission errors."""


def is_permanent_storage_error(exc: BaseException) -> bool:
    """Return ``True`` for errors that should fail fast instead of retrying."""
    if isinstance(
        exc, (StoragePermissionError, StorageKeyNotFoundError, PermissionError, ValueError)
    ):
        return True
    name = type(exc).__name__.lower()
    if any(tok in name for tok in ("authentication", "permission", "authorization", "readonly")):
        return True
    msg = str(exc).lower()
    return any(
        tok in msg
        for tok in (
            "authentication failed",
            "invalid password",
            "wrongpass",
            "noauth",
            "noperm",
            "permission denied",
        )
    )


async def retry_storage_op(
    fn: Callable[[], Awaitable[_T]],
    *,
    storage_type: str,
    operation: str,
    max_retries: int = 3,
    base_delay_seconds: float = 0.05,
) -> _T:
    """Execute ``fn`` retrying transient storage errors with exponential backoff."""
    attempts = max(1, int(max_retries))
    last_exc: Exception | None = None
    for attempt in range(attempts):
        try:
            return await fn()
        except Exception as exc:
            if isinstance(exc, StorageKeyNotFoundError):
                raise
            if is_permanent_storage_error(exc):
                if isinstance(exc, StoragePermissionError):
                    raise
                raise StoragePermissionError(
                    f"[{storage_type}] Permanent failure during '{operation}': {exc}"
                ) from exc
            last_exc = exc
            if attempt + 1 < attempts:
                delay = base_delay_seconds * (2**attempt)
                logger.warning(
                    "storage.retry backend=%s op=%s attempt=%d/%d delay=%.3fs error=%s",
                    storage_type,
                    operation,
                    attempt + 1,
                    attempts,
                    delay,
                    exc,
                )
                await asyncio.sleep(delay)
    raise StorageUnavailableError(
        f"[{storage_type}] Operation '{operation}' failed after {attempts} attempt(s): {last_exc}"
    ) from last_exc


class BaseStorage(ABC):
    """Pluggable async key-value blob interface for checkpoint persistence."""

    storage_type: str = "base"

    @abstractmethod
    async def save(self, key: str, data: bytes, metadata: dict[str, Any]) -> None:
        """Persist serialized checkpoint bytes and JSON-serializable metadata atomically."""

    @abstractmethod
    async def load(self, key: str) -> tuple[bytes, dict[str, Any]]:
        """Retrieve ``(data, metadata)`` for ``key`` or raise :class:`StorageKeyNotFoundError`."""

    @abstractmethod
    async def list(self, prefix: str | None = None) -> list[str]:
        """List stored checkpoint keys, optionally filtered by string prefix."""

    @abstractmethod
    async def delete(self, key: str) -> bool:
        """Delete ``key`` if present, returning ``True`` when an entry was removed."""

    @abstractmethod
    async def health_check(self) -> bool:
        """Return ``True`` when the underlying storage backend responds healthy."""

    async def close(self) -> None:
        """Release any open handles held by the backend (no-op by default)."""


__all__ = [
    "BaseStorage",
    "StorageError",
    "StorageKeyNotFoundError",
    "StoragePermissionError",
    "StorageUnavailableError",
    "is_permanent_storage_error",
    "retry_storage_op",
]
