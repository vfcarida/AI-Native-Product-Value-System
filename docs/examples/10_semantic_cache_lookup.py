"""Example 10: Reuse responses for semantically similar prompts with SemanticCache."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from product_value_system.caching import CacheEntry
from product_value_system.caching.semantic_cache import SemanticCache


async def main() -> None:
    """Store a prompt response and match a semantically identical phrasing."""
    now = datetime.now(UTC)
    cache = SemanticCache(similarity_threshold=0.85, fallback_in_memory=True)
    prompt = "How do we reduce LLM API latency in production?"
    entry = CacheEntry(
        prompt_hash="sem:latency:1",
        response="Use L1-L4 caching and complexity-based routing.",
        tokens_input=80,
        tokens_output=40,
        ttl=3600,
        created_at=now,
        last_accessed=now,
        access_count=1,
        cache_tier="L4",
        prompt=prompt,
    )
    await cache.set("sem:latency:1", entry, prompt=prompt)
    hit = await cache.find_similar(prompt)
    assert hit is not None
    matched_entry, similarity = hit
    print(f"Semantic cache matched (sim={similarity:.2f}): {matched_entry.response}")


if __name__ == "__main__":
    asyncio.run(main())
