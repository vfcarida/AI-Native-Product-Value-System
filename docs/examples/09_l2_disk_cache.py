"""Example 09: Persist compressed prompt responses using L2DiskCache."""

from __future__ import annotations

import asyncio
import tempfile
from datetime import UTC, datetime

from product_value_system.caching import CacheEntry
from product_value_system.caching.l2_disk_cache import L2DiskCache


async def main() -> None:
    """Write and read back a compressed L2DiskCache entry."""
    now = datetime.now(UTC)
    with tempfile.TemporaryDirectory() as tmp:
        cache = L2DiskCache(path=tmp, max_size_mb=10)
        entry = CacheEntry(
            prompt_hash="prompt:arch:v1",
            response="Event-driven microservices",
            tokens_input=150,
            tokens_output=60,
            ttl=3600,
            created_at=now,
            last_accessed=now,
            access_count=1,
            cache_tier="L2",
        )
        await cache.set("prompt:arch:v1", entry)
        result = await cache.get("prompt:arch:v1")
        assert result is not None and result.response == "Event-driven microservices"
        print(f"L2 disk cache round-trip OK | tier={result.cache_tier}")


if __name__ == "__main__":
    asyncio.run(main())
