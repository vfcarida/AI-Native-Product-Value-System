"""Example 07: Configure AnthropicAdapter caching metadata and inspect cache stats."""

from __future__ import annotations

from product_value_system.adapters.anthropic_adapter import AnthropicCacheStats


def main() -> None:
    """Compute cache hit ratio and token counters from AnthropicCacheStats."""
    stats = AnthropicCacheStats(
        requests=10,
        cache_hits=8,
        cache_misses=2,
        cache_creation_tokens=4000,
        cache_read_tokens=16000,
    )
    assert stats.cache_read_tokens == 16000
    assert stats.hit_rate == 0.8
    print(f"Anthropic cache read tokens={stats.cache_read_tokens} hit_rate={stats.hit_rate:.0%}")


if __name__ == "__main__":
    main()
