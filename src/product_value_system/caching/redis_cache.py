"""L3 distributed Redis prompt cache with pipelining, compression, and retries (W6-03)."""

from __future__ import annotations

import asyncio
import fnmatch
import logging
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, TypeVar
from urllib.parse import urlparse

from product_value_system.caching.models import BaseCache, CacheEntry, CacheMetrics

logger = logging.getLogger(__name__)

_T = TypeVar("_T")

try:
    import redis.asyncio as _redis_asyncio

    REDIS_ASYNC_AVAILABLE = True
except ImportError:  # pragma: no cover - optional dependency
    _redis_asyncio = None
    REDIS_ASYNC_AVAILABLE = False


def _is_valid_redis_url(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme in {"redis", "rediss", "unix"} and bool(parsed.netloc or parsed.path)


class RedisCache(BaseCache):
    """
    Async L3 distributed Redis cache with connection pooling, optional gzip compression
    for large responses (>10KB), bulk pipelining (``get_many`` / ``set_many``),
    exponential-backoff retries on transient errors, and graceful degradation.
    """

    tier_name: str = "L3"

    def __init__(
        self,
        url: str = "redis://localhost:6379/0",
        *,
        password: str | None = None,
        max_connections: int = 10,
        ttl: int = 3600,
        key_prefix: str = "llm_cache:",
        compression_threshold: int = 10_240,
        compression_level: int = 6,
        max_retries: int = 3,
        retry_base_delay: float = 0.02,
        client: Any | None = None,
    ) -> None:
        if max_connections < 1:
            raise ValueError(f"max_connections must be >= 1, got {max_connections}")
        if ttl < 0:
            raise ValueError(f"ttl must be >= 0, got {ttl}")
        if max_retries < 1:
            raise ValueError(f"max_retries must be >= 1, got {max_retries}")

        self.url = url
        self.password = password
        self.max_connections = int(max_connections)
        self.default_ttl = int(ttl)
        self.key_prefix = key_prefix
        self.compression_threshold = max(0, int(compression_threshold))
        self.compression_level = int(compression_level)
        self.max_retries = int(max_retries)
        self.retry_base_delay = float(retry_base_delay)

        self.enabled = True
        self._client: Any | None = client
        self._hits = 0
        self._misses = 0
        self._evictions = 0
        self._total_latency_ms = 0.0
        self._lookup_count = 0

        if self._client is None:
            if not _is_valid_redis_url(url):  # EH-4.1: invalid URL disables L3 cleanly
                logger.error("caching.l3.invalid_url url=%s; disabling L3 Redis cache", url)
                self.enabled = False
            elif REDIS_ASYNC_AVAILABLE and _redis_asyncio is not None:
                try:
                    self._client = _redis_asyncio.from_url(
                        url,
                        password=password,
                        max_connections=self.max_connections,
                        decode_responses=False,
                    )
                except Exception as exc:  # pragma: no cover
                    logger.error("caching.l3.init_failed error=%s; disabling L3", exc)
                    self.enabled = False
            else:
                logger.warning(
                    "caching.l3.package_missing optional 'redis' package not installed; "
                    "L3 Redis cache disabled."
                )
                self.enabled = False

    def _prefixed(self, key: str) -> str:
        return key if key.startswith(self.key_prefix) else f"{self.key_prefix}{key}"

    def _unprefixed(self, raw_key: bytes | str) -> str:
        text = raw_key.decode("utf-8", errors="replace") if isinstance(raw_key, bytes) else raw_key
        if self.key_prefix and text.startswith(self.key_prefix):
            return text[len(self.key_prefix) :]
        return text

    def _encode_entry(self, entry: CacheEntry) -> bytes:
        raw = entry.to_bytes(compress=False)
        if len(raw) > self.compression_threshold:
            return entry.to_bytes(compress=True, compression_level=self.compression_level)
        return raw

    async def _with_retry(self, op_name: str, fn: Callable[[], Awaitable[_T]]) -> _T:
        last_exc: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                return await fn()
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "caching.l3.retry op=%s attempt=%d/%d error=%s",
                    op_name,
                    attempt,
                    self.max_retries,
                    exc,
                )
                if attempt < self.max_retries and self.retry_base_delay > 0.0:
                    await asyncio.sleep(self.retry_base_delay * (2.0 ** (attempt - 1)))
        assert last_exc is not None
        raise last_exc

    async def get(self, key: str) -> CacheEntry | None:
        """Retrieve and deserialize an entry from Redis with retry & corruption handling."""
        client = self._client
        if not self.enabled or client is None:
            return None
        started = time.perf_counter()
        rkey = self._prefixed(key)
        try:
            raw: bytes | str | None = await self._with_retry("get", lambda: client.get(rkey))
        except Exception as exc:  # EH-1.2: degrade gracefully on Redis outage
            logger.error("caching.l3.get_failed key=%s error=%s", key, exc)
            self._misses += 1
            self._record_latency(started)
            return None

        if raw is None:
            self._misses += 1
            self._record_latency(started)
            return None

        payload = raw.encode("utf-8") if isinstance(raw, str) else bytes(raw)
        try:
            entry = CacheEntry.from_bytes(payload)
        except Exception as exc:  # EH-3.1: corrupted payload -> delete & miss
            logger.error("caching.l3.corrupt_entry key=%s error=%s", key, exc)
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
        """Store entry in Redis with TTL and automatic compression for large payloads."""
        client = self._client
        if not self.enabled or client is None:
            return
        ttl = entry.ttl if entry.ttl > 0 else self.default_ttl
        entry.ttl = ttl
        entry.cache_tier = self.tier_name
        payload = self._encode_entry(entry)
        rkey = self._prefixed(key)
        try:
            if ttl > 0:
                await self._with_retry("set", lambda: client.set(rkey, payload, ex=ttl))
            else:
                await self._with_retry("set", lambda: client.set(rkey, payload))
        except Exception as exc:
            logger.error("caching.l3.set_failed key=%s error=%s", key, exc)

    async def get_many(self, keys: Sequence[str]) -> dict[str, CacheEntry]:
        """Bulk pipelined lookup of multiple keys in one Redis round trip (FR-4.5)."""
        client = self._client
        if not self.enabled or client is None or not keys:
            return {}
        started = time.perf_counter()
        prefixed = [self._prefixed(k) for k in keys]
        try:
            if hasattr(client, "pipeline"):
                pipe = client.pipeline()
                for rk in prefixed:
                    pipe.get(rk)
                raw_values = await self._with_retry("get_many", pipe.execute)
            else:
                raw_values = await self._with_retry("get_many", lambda: client.mget(prefixed))
        except Exception as exc:
            logger.error("caching.l3.get_many_failed error=%s", exc)
            self._misses += len(keys)
            self._record_latency(started)
            return {}

        results: dict[str, CacheEntry] = {}
        for orig_key, raw in zip(keys, raw_values, strict=True):
            if raw is None:
                self._misses += 1
                continue
            payload = raw.encode("utf-8") if isinstance(raw, str) else bytes(raw)
            try:
                entry = CacheEntry.from_bytes(payload)
                if entry.is_expired():
                    await self.delete(orig_key)
                    self._misses += 1
                    continue
                entry.touch(tier=self.tier_name)
                results[orig_key] = entry
                self._hits += 1
            except Exception:
                await self.delete(orig_key)
                self._misses += 1
        self._record_latency(started)
        return results

    async def set_many(self, entries: Mapping[str, CacheEntry]) -> None:
        """Bulk pipelined write of multiple entries in one Redis round trip (FR-4.5)."""
        if not self.enabled or self._client is None or not entries:
            return
        try:
            if hasattr(self._client, "pipeline"):
                pipe = self._client.pipeline()
                for key, entry in entries.items():
                    ttl = entry.ttl if entry.ttl > 0 else self.default_ttl
                    entry.ttl = ttl
                    entry.cache_tier = self.tier_name
                    payload = self._encode_entry(entry)
                    if ttl > 0:
                        pipe.set(self._prefixed(key), payload, ex=ttl)
                    else:
                        pipe.set(self._prefixed(key), payload)
                await self._with_retry("set_many", pipe.execute)
            else:
                for key, entry in entries.items():
                    await self.set(key, entry)
        except Exception as exc:
            logger.error("caching.l3.set_many_failed error=%s", exc)

    async def delete(self, key: str) -> None:
        """Delete a single entry from Redis."""
        if not self.enabled or self._client is None:
            return
        try:
            await self._client.delete(self._prefixed(key))
        except Exception as exc:
            logger.warning("caching.l3.delete_failed key=%s error=%s", key, exc)

    async def keys(self) -> list[str]:
        """List all keys stored under ``key_prefix``."""
        if not self.enabled or self._client is None:
            return []
        try:
            raw_keys = await self._client.keys(f"{self.key_prefix}*")
            return [self._unprefixed(k) for k in raw_keys]
        except Exception as exc:
            logger.warning("caching.l3.keys_failed error=%s", exc)
            return []

    async def delete_pattern(self, pattern: str) -> int:
        """Delete keys matching glob ``pattern`` under ``key_prefix`` and return count."""
        matched = [k for k in await self.keys() if fnmatch.fnmatch(k, pattern)]
        if not matched or self._client is None:
            return 0
        try:
            await self._client.delete(*(self._prefixed(k) for k in matched))
            return len(matched)
        except Exception as exc:
            logger.warning("caching.l3.delete_pattern_failed pattern=%s error=%s", pattern, exc)
            return 0

    async def clear(self) -> None:
        """Remove all keys under this cache's ``key_prefix``."""
        await self.delete_pattern("*")

    async def metrics(self) -> CacheMetrics:
        """Return Redis tier hit rate, average latency, and approximate entry footprint."""
        total = self._hits + self._misses
        hit_rate = (self._hits / total) if total > 0 else 0.0
        avg_lat = (self._total_latency_ms / self._lookup_count) if self._lookup_count > 0 else 0.0
        key_count = len(await self.keys()) if self.enabled else 0
        return CacheMetrics(
            hit_count=self._hits,
            miss_count=self._misses,
            hit_rate=hit_rate,
            avg_latency_ms=avg_lat,
            cache_size_mb=(key_count * 1024.0) / (1024.0 * 1024.0),
            eviction_count=self._evictions,
            tier_distribution={"L3": self._hits},
            cache_tier="L3",
        )

    async def close(self) -> None:
        """Close the underlying Redis connection pool if supported."""
        if self._client is None:
            return
        try:
            if hasattr(self._client, "aclose"):
                await self._client.aclose()
            elif hasattr(self._client, "close"):
                res = self._client.close()
                if asyncio.iscoroutine(res):
                    await res
        except Exception as exc:
            logger.warning("caching.l3.close_failed error=%s", exc)

    def _record_latency(self, started: float) -> None:
        self._total_latency_ms += (time.perf_counter() - started) * 1000.0
        self._lookup_count += 1


__all__ = [
    "REDIS_ASYNC_AVAILABLE",
    "RedisCache",
]
