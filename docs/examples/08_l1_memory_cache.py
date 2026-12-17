"""Example 08: Store and retrieve CacheEntry items with sub-millisecond L1MemoryCache."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from product_value_system.caching import CacheEntry
from product_value_system.caching.l1_memory_cache import L1MemoryCache


async def main() -> None:
    """Exercise L1MemoryCache set, get, and hit-rate metrics."""
    now = datetime.now(UTC)
    cache = L1MemoryCache(max_size=100, default_ttl=300)
    entry = CacheEntry(
        prompt_hash="prompt:pricing:v1",
        response="Tiered seat + usage pricing",
        tokens_input=120,
        tokens_output=45,
        ttl=300,
        created_at=now,
        last_accessed=now,
        access_count=1,
        cache_tier="L1",
    )
    await cache.set("prompt:pricing:v1", entry)
    hit = await cache.get("prompt:pricing:v1")
    assert hit is not None and hit.response == "Tiered seat + usage pricing"
    print(f"L1 hit retrieved | size={await cache.size()}")


if __name__ == "__main__":
    asyncio.run(main())
