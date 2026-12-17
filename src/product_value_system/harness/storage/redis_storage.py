"""Distributed Redis checkpoint storage backend with lazy driver import (W4-03)."""

from __future__ import annotations

import inspect
import json
from typing import Any

from product_value_system.harness.storage.base import (
    BaseStorage,
    StorageKeyNotFoundError,
    StorageUnavailableError,
    retry_storage_op,
)


async def _maybe_await(value: Any) -> Any:
    return await value if inspect.isawaitable(value) else value


class RedisStorage(BaseStorage):
    """Atomic checkpoint backend targeting async ``redis-py`` (or compatible injected client)."""

    storage_type = "redis"

    def __init__(
        self,
        redis_url: str | None = "redis://localhost:6379/0",
        *,
        client: Any | None = None,
        key_prefix: str = "pvs:checkpoint:",
        default_ttl_seconds: int | None = None,
        max_retries: int = 3,
        retry_base_delay_seconds: float = 0.05,
    ) -> None:
        if client is None and not redis_url:
            raise ValueError("Provide either 'redis_url' or an async 'client' instance")
        if default_ttl_seconds is not None and default_ttl_seconds <= 0:
            raise ValueError("default_ttl_seconds must be > 0 when set")

        self.redis_url = redis_url
        self._client = client
        self._owns_client = client is None
        self.key_prefix = key_prefix
        self.default_ttl_seconds = default_ttl_seconds
        self.max_retries = max_retries
        self.retry_base_delay_seconds = retry_base_delay_seconds

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        try:
            import redis.asyncio as aioredis
        except ImportError as exc:
            raise StorageUnavailableError(
                "[redis] Optional dependency 'redis' is not installed. "
                "Install 'redis>=5.0' or configure storage.type='sqlite'."
            ) from exc
        assert self.redis_url is not None
        self._client = aioredis.from_url(self.redis_url, decode_responses=False)
        return self._client

    def _data_key(self, key: str) -> str:
        return f"{self.key_prefix}data:{key}"

    def _meta_key(self, key: str) -> str:
        return f"{self.key_prefix}meta:{key}"

    async def save(
        self,
        key: str,
        data: bytes,
        metadata: dict[str, Any],
        *,
        ttl_seconds: int | None = None,
    ) -> None:
        """Execute save for ``RedisStorage``.

        Args:
            key: Input value for key.
            data: Input value for data.
            metadata: Input value for metadata.
            ttl_seconds: Input value for ttl seconds.
        """
        if not key:
            raise ValueError("Storage key must be non-empty")
        effective_ttl = ttl_seconds if ttl_seconds is not None else self.default_ttl_seconds
        meta_bytes = json.dumps(metadata, default=str, separators=(",", ":")).encode("utf-8")
        d_key = self._data_key(key)
        m_key = self._meta_key(key)

        async def _op() -> None:
            client = self._get_client()
            pipeline_fn = getattr(client, "pipeline", None)
            if callable(pipeline_fn):
                pipe = pipeline_fn(transaction=True)
                if effective_ttl is not None:
                    pipe.set(d_key, data, ex=effective_ttl)
                    pipe.set(m_key, meta_bytes, ex=effective_ttl)
                else:
                    pipe.set(d_key, data)
                    pipe.set(m_key, meta_bytes)
                await _maybe_await(pipe.execute())
            else:
                kwargs = {"ex": effective_ttl} if effective_ttl is not None else {}
                await _maybe_await(client.set(d_key, data, **kwargs))
                await _maybe_await(client.set(m_key, meta_bytes, **kwargs))

        await retry_storage_op(
            _op,
            storage_type=self.storage_type,
            operation="save",
            max_retries=self.max_retries,
            base_delay_seconds=self.retry_base_delay_seconds,
        )

    async def load(self, key: str) -> tuple[bytes, dict[str, Any]]:
        """Execute load for ``RedisStorage``.

        Args:
            key: Input value for key.

        Returns:
            tuple[bytes, dict[str, Any]]: Computed result of ``load``.
        """
        d_key = self._data_key(key)
        m_key = self._meta_key(key)

        async def _op() -> tuple[bytes, dict[str, Any]]:
            client = self._get_client()
            raw_data = await _maybe_await(client.get(d_key))
            if raw_data is None:
                raise StorageKeyNotFoundError(f"[redis] Checkpoint key not found: {key!r}")
            raw_meta = await _maybe_await(client.get(m_key))
            data_bytes = raw_data.encode("utf-8") if isinstance(raw_data, str) else bytes(raw_data)
            if raw_meta is None:
                metadata: dict[str, Any] = {}
            else:
                meta_text = (
                    raw_meta.decode("utf-8")
                    if isinstance(raw_meta, (bytes, bytearray))
                    else str(raw_meta)
                )
                metadata = json.loads(meta_text)
            return data_bytes, metadata

        return await retry_storage_op(
            _op,
            storage_type=self.storage_type,
            operation="load",
            max_retries=self.max_retries,
            base_delay_seconds=self.retry_base_delay_seconds,
        )

    async def list(self, prefix: str | None = None) -> list[str]:
        """Execute list for ``RedisStorage``.

        Args:
            prefix: Input value for prefix.

        Returns:
            list[str]: Computed result of ``list``.
        """
        base = f"{self.key_prefix}data:"
        pattern = f"{base}{prefix or ''}*"

        async def _op() -> list[str]:
            client = self._get_client()
            found: list[str] = []
            iterator = client.scan_iter(match=pattern)
            if hasattr(iterator, "__aiter__"):
                async for raw_key in iterator:
                    decoded = (
                        raw_key.decode("utf-8")
                        if isinstance(raw_key, (bytes, bytearray))
                        else str(raw_key)
                    )
                    if decoded.startswith(base):
                        found.append(decoded[len(base) :])
            else:
                for raw_key in iterator:
                    decoded = (
                        raw_key.decode("utf-8")
                        if isinstance(raw_key, (bytes, bytearray))
                        else str(raw_key)
                    )
                    if decoded.startswith(base):
                        found.append(decoded[len(base) :])
            return sorted(found)

        return await retry_storage_op(
            _op,
            storage_type=self.storage_type,
            operation="list",
            max_retries=self.max_retries,
            base_delay_seconds=self.retry_base_delay_seconds,
        )

    async def delete(self, key: str) -> bool:
        """Remove an entry for ``RedisStorage``.

        Args:
            key: Input value for key.

        Returns:
            bool: Computed result of ``delete``.
        """
        d_key = self._data_key(key)
        m_key = self._meta_key(key)

        async def _op() -> bool:
            client = self._get_client()
            removed = await _maybe_await(client.delete(d_key, m_key))
            return int(removed) > 0

        return await retry_storage_op(
            _op,
            storage_type=self.storage_type,
            operation="delete",
            max_retries=self.max_retries,
            base_delay_seconds=self.retry_base_delay_seconds,
        )

    async def health_check(self) -> bool:
        """Verify operational readiness of the backing store or service for ``RedisStorage``.

        Returns:
            bool: Computed result of ``health_check``.
        """
        try:
            client = self._get_client()
            return bool(await _maybe_await(client.ping()))
        except Exception:
            return False

    async def close(self) -> None:
        """Release underlying network or storage resources held by ``RedisStorage``."""
        if self._client is not None and self._owns_client:
            aclose = getattr(self._client, "aclose", None) or getattr(self._client, "close", None)
            if callable(aclose):
                await _maybe_await(aclose())
            self._client = None


__all__ = ["RedisStorage"]
