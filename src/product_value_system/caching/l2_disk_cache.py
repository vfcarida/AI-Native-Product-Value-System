"""L2 disk-based prompt cache with gzip compression, prefix sharding, and async I/O (W6-03)."""

from __future__ import annotations

import asyncio
import errno
import hashlib
import logging
import os
import re
import time
from datetime import UTC, datetime
from pathlib import Path

from product_value_system.caching.models import BaseCache, CacheEntry, CacheMetrics

logger = logging.getLogger(__name__)

try:
    import aiofiles

    AIOFILES_AVAILABLE = True
except ImportError:  # pragma: no cover - optional dependency
    aiofiles = None
    AIOFILES_AVAILABLE = False

_SAFE_KEY_RE = re.compile(r"^[a-zA-Z0-9_-]{1,128}$")


def _safe_filename(key: str) -> str:
    if _SAFE_KEY_RE.match(key):
        return key
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


class L2DiskCache(BaseCache):
    """
    Persistent L2 disk cache with 2-level hash-prefix sharding, gzip compression,
    checksum validation, emergency disk-quota eviction, and optional ``aiofiles`` I/O.
    """

    tier_name: str = "L2"

    def __init__(
        self,
        path: str | Path = "data/cache",
        *,
        max_size_mb: float = 10_240.0,
        compression: bool = True,
        compression_level: int = 6,
        default_ttl: int = 86_400,
        cleanup_interval: int = 3600,
    ) -> None:
        if max_size_mb <= 0.0:
            raise ValueError(f"max_size_mb must be > 0, got {max_size_mb}")
        if not (1 <= compression_level <= 9):
            raise ValueError(f"compression_level must be in [1, 9], got {compression_level}")
        if default_ttl < 0:
            raise ValueError(f"default_ttl must be >= 0, got {default_ttl}")

        self.root_dir = Path(path)
        self.root_dir.mkdir(parents=True, exist_ok=True)
        self.max_size_bytes = int(max_size_mb * 1024 * 1024)
        self.compression = bool(compression)
        self.compression_level = int(compression_level)
        self.default_ttl = int(default_ttl)
        self.cleanup_interval = max(1, int(cleanup_interval))

        self._lock = asyncio.Lock()
        self._hits = 0
        self._misses = 0
        self._evictions = 0
        self._total_latency_ms = 0.0
        self._lookup_count = 0
        self._key_index: dict[str, Path] = {}
        self._key_sizes: dict[str, int] = {}
        self._tracked_bytes: int | None = None
        self._cleanup_task: asyncio.Task[None] | None = None

    def _get_file_path(self, key: str) -> Path:
        safe = _safe_filename(key)
        prefix = safe[:2] if len(safe) >= 2 else "00"
        ext = ".cache.gz" if self.compression else ".cache.json"
        return self.root_dir / prefix / f"{safe}{ext}"

    async def _read_bytes(self, file_path: Path) -> bytes:
        if AIOFILES_AVAILABLE and aiofiles is not None:
            async with aiofiles.open(file_path, "rb") as fh:
                return bytes(await fh.read())
        return await asyncio.to_thread(file_path.read_bytes)

    async def _write_bytes(self, file_path: Path, payload: bytes) -> None:
        file_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = file_path.with_suffix(file_path.suffix + f".tmp.{os.getpid()}")
        if AIOFILES_AVAILABLE and aiofiles is not None:
            async with aiofiles.open(tmp_path, "wb") as fh:
                await fh.write(payload)
        else:
            await asyncio.to_thread(tmp_path.write_bytes, payload)
        await asyncio.to_thread(os.replace, tmp_path, file_path)

    async def get(self, key: str) -> CacheEntry | None:
        """Read, decompress, integrity-check, and return cached entry (or ``None`` on miss)."""
        started = time.perf_counter()
        file_path = self._get_file_path(key)
        if not file_path.is_file():
            self._misses += 1
            self._record_latency(started)
            return None

        try:
            payload = await self._read_bytes(file_path)
            entry = CacheEntry.from_bytes(payload)
        except Exception as exc:  # EH-3.1: corrupted cache file -> delete and return miss
            logger.error("caching.l2.corrupt_entry key=%s error=%s", key, exc)
            await self.delete(key)
            self._misses += 1
            self._record_latency(started)
            return None

        if entry.is_expired():
            await self.delete(key)
            self._misses += 1
            self._record_latency(started)
            return None

        entry.touch(tier=self.tier_name)
        self._hits += 1
        self._record_latency(started)
        return entry

    async def set(self, key: str, entry: CacheEntry) -> None:
        """Serialize, optionally gzip-compress, and persist entry atomically to disk."""
        if entry.ttl == 0 and self.default_ttl > 0:
            entry.ttl = self.default_ttl
        entry.cache_tier = self.tier_name
        payload = entry.to_bytes(
            compress=self.compression,
            compression_level=self.compression_level,
        )
        file_path = self._get_file_path(key)
        async with self._lock:
            if self._tracked_bytes is None:
                self._tracked_bytes = sum(p.stat().st_size for p in self._iter_cache_files())
            prev_size = self._key_sizes.get(key, 0)
            if self._tracked_bytes - prev_size + len(payload) > self.max_size_bytes:
                await self._enforce_quota(incoming_bytes=len(payload))
                prev_size = self._key_sizes.get(key, 0)
            try:
                await self._write_bytes(file_path, payload)
            except OSError as exc:
                if exc.errno == errno.ENOSPC:  # EH-2.1: emergency 10% eviction on ENOSPC
                    logger.warning("caching.l2.disk_full triggering emergency 10%% eviction")
                    await self._evict_oldest_fraction(0.10)
                    await self._write_bytes(file_path, payload)
                else:
                    raise
            self._key_index[key] = file_path
            self._key_sizes[key] = len(payload)
            if self._tracked_bytes is not None:
                self._tracked_bytes = max(0, self._tracked_bytes - prev_size + len(payload))

    def _drop_path_from_index(self, path: Path) -> None:
        stale = [k for k, p in self._key_index.items() if p == path]
        for k in stale:
            self._key_index.pop(k, None)
            self._key_sizes.pop(k, None)

    async def delete(self, key: str) -> None:
        """Delete a cached file from disk if it exists."""
        file_path = self._get_file_path(key)
        self._key_index.pop(key, None)
        removed_sz = self._key_sizes.pop(key, 0)
        if file_path.is_file():
            if removed_sz == 0:
                removed_sz = file_path.stat().st_size
            await asyncio.to_thread(file_path.unlink, True)
            if self._tracked_bytes is not None:
                self._tracked_bytes = max(0, self._tracked_bytes - removed_sz)

    async def clear(self) -> None:
        """Remove all cached files stored under ``root_dir``."""
        async with self._lock:
            self._key_index.clear()
            self._key_sizes.clear()
            self._tracked_bytes = 0
            for p in self._iter_cache_files():
                await asyncio.to_thread(p.unlink, True)

    async def keys(self) -> list[str]:
        """Return known cache keys (both indexed and discovered on disk)."""
        stale = [k for k, p in self._key_index.items() if not p.is_file()]
        for k in stale:
            self._key_index.pop(k, None)
            self._key_sizes.pop(k, None)
        found = set(self._key_index.keys())
        for p in self._iter_cache_files():
            name = p.name
            if name.endswith(".cache.gz"):
                found.add(name[: -len(".cache.gz")])
            elif name.endswith(".cache.json"):
                found.add(name[: -len(".cache.json")])
        return sorted(found)

    def _iter_cache_files(self) -> list[Path]:
        if not self.root_dir.is_dir():
            return []
        files = list(self.root_dir.rglob("*.cache.gz")) + list(self.root_dir.rglob("*.cache.json"))
        return [p for p in files if p.is_file()]

    async def _cleanup_expired(self) -> int:
        """Scan disk files and delete expired or corrupted entries."""
        removed = 0
        now = datetime.now(UTC)
        for path in self._iter_cache_files():
            try:
                payload = await self._read_bytes(path)
                entry = CacheEntry.from_bytes(payload)
                if entry.is_expired(now):
                    sz = path.stat().st_size if path.is_file() else 0
                    await asyncio.to_thread(path.unlink, True)
                    self._drop_path_from_index(path)
                    if self._tracked_bytes is not None:
                        self._tracked_bytes = max(0, self._tracked_bytes - sz)
                    removed += 1
            except Exception:
                sz = path.stat().st_size if path.is_file() else 0
                await asyncio.to_thread(path.unlink, True)
                self._drop_path_from_index(path)
                if self._tracked_bytes is not None:
                    self._tracked_bytes = max(0, self._tracked_bytes - sz)
                removed += 1
        return removed

    async def _evict_oldest_fraction(self, fraction: float = 0.10) -> int:
        """Delete the oldest ``fraction`` (at least 1) of files by mtime (LRU on disk)."""
        files = self._iter_cache_files()
        if not files:
            return 0
        files.sort(key=lambda p: p.stat().st_mtime)
        n_remove = max(1, int(len(files) * fraction))
        for p in files[:n_remove]:
            sz = p.stat().st_size if p.is_file() else 0
            await asyncio.to_thread(p.unlink, True)
            self._drop_path_from_index(p)
            if self._tracked_bytes is not None:
                self._tracked_bytes = max(0, self._tracked_bytes - sz)
            self._evictions += 1
        return n_remove

    async def _enforce_quota(self, incoming_bytes: int = 0) -> int:
        """Evict oldest files whenever total disk usage would exceed ``max_size_bytes``."""
        files = self._iter_cache_files()
        disk_total = sum(p.stat().st_size for p in files)
        self._tracked_bytes = disk_total
        total = disk_total + incoming_bytes
        if total <= self.max_size_bytes:
            return 0
        files.sort(key=lambda p: p.stat().st_mtime)
        evicted = 0
        for p in files:
            if total <= self.max_size_bytes:
                break
            sz = p.stat().st_size
            await asyncio.to_thread(p.unlink, True)
            self._drop_path_from_index(p)
            disk_total = max(0, disk_total - sz)
            total -= sz
            self._evictions += 1
            evicted += 1
        self._tracked_bytes = disk_total
        return evicted

    def start_background_cleanup(self) -> None:
        """Start periodic expired-entry cleanup task on the active event loop."""
        if self._cleanup_task is not None and not self._cleanup_task.done():
            return

        async def _loop() -> None:
            while True:
                await asyncio.sleep(self.cleanup_interval)
                try:
                    await self._cleanup_expired()
                except Exception as exc:  # pragma: no cover
                    logger.warning("caching.l2.cleanup_error error=%s", exc)

        self._cleanup_task = asyncio.create_task(_loop())

    async def stop_background_cleanup(self) -> None:
        """Cancel and await background cleanup task if running."""
        if self._cleanup_task is not None and not self._cleanup_task.done():
            self._cleanup_task.cancel()
            try:
                await self._cleanup_task
            except asyncio.CancelledError:
                pass
        self._cleanup_task = None

    async def metrics(self) -> CacheMetrics:
        """Return disk usage, hit rate, average latency, and eviction statistics."""
        files = self._iter_cache_files()
        total_bytes = sum(p.stat().st_size for p in files)
        total = self._hits + self._misses
        hit_rate = (self._hits / total) if total > 0 else 0.0
        avg_lat = (self._total_latency_ms / self._lookup_count) if self._lookup_count > 0 else 0.0
        return CacheMetrics(
            hit_count=self._hits,
            miss_count=self._misses,
            hit_rate=hit_rate,
            avg_latency_ms=avg_lat,
            cache_size_mb=total_bytes / (1024.0 * 1024.0),
            eviction_count=self._evictions,
            tier_distribution={"L2": self._hits},
            cache_tier="L2",
        )

    def _record_latency(self, started: float) -> None:
        self._total_latency_ms += (time.perf_counter() - started) * 1000.0
        self._lookup_count += 1


__all__ = [
    "AIOFILES_AVAILABLE",
    "L2DiskCache",
]
