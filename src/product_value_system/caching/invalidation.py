"""Multi-tier cache invalidation engine: exact key, pattern/regex, TTL, and events (W6-03)."""

from __future__ import annotations

import fnmatch
import logging
import re
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from product_value_system.caching.models import BaseCache

logger = logging.getLogger(__name__)

EventCallback = Callable[[str, Mapping[str, Any]], Awaitable[int] | int]


class CacheInvalidator:
    """
    Coordinates cache invalidation across L1/L2/L3/L4 tiers:
    - Exact key deletion across all registered tiers
    - Glob wildcard (``*``, ``prefix*``) and regex (``re:...``) pattern invalidation
    - Expired entry sweeps
    - Event-driven invalidation hooks (e.g. ``agent_config_changed``, ``model_changed``)
    - Tier-scoped and full bulk clearing
    """

    def __init__(self, tiers: Mapping[str, BaseCache]) -> None:
        self._tiers: dict[str, BaseCache] = dict(tiers)
        self._event_hooks: dict[str, list[str]] = {
            "agent_config_changed": ["*"],
            "model_changed": ["*"],
            "prompt_template_updated": ["*"],
        }
        self._custom_callbacks: list[EventCallback] = []
        self.total_invalidated: int = 0

    def register_tier(self, name: str, cache: BaseCache) -> None:
        """Attach or replace a cache tier managed by this invalidator."""
        self._tiers[name] = cache

    def register_event_rule(self, event_name: str, patterns: list[str]) -> None:
        """Associate an application event name with invalidation patterns."""
        self._event_hooks[event_name] = list(patterns)

    def register_callback(self, callback: EventCallback) -> None:
        """Register an optional listener notified whenever an invalidation event fires."""
        self._custom_callbacks.append(callback)

    async def invalidate_key(self, key: str) -> int:
        """Invalidate exact ``key`` across all managed tiers; returns tiers touched."""
        removed = 0
        for tier_name, cache in self._tiers.items():
            try:
                existing = await cache.keys()
                existed = key in existing
                await cache.delete(key)
                if existed:
                    removed += 1
            except Exception as exc:
                logger.warning("caching.invalidate.key_failed tier=%s error=%s", tier_name, exc)
        self.total_invalidated += removed
        return removed

    async def invalidate_pattern(self, pattern: str) -> int:
        """
        Invalidate entries matching ``pattern`` across all managed tiers.

        Supports:
        - ``"*"``: fast bulk clear of all entries
        - ``"re:<regex>"``: regular expression match against stored keys
        - glob wildcards (``fnmatch``) such as ``"abc*"`` or ``"*_v1"``
        """
        if not pattern:
            return 0
        removed = 0
        is_regex = pattern.startswith("re:")
        compiled = re.compile(pattern[3:]) if is_regex else None

        for tier_name, cache in self._tiers.items():
            try:
                all_keys = await cache.keys()
                if pattern == "*":
                    count = len(all_keys)
                    await cache.clear()
                    removed += count
                    continue

                matched = [
                    k
                    for k in all_keys
                    if (
                        (compiled.search(k) is not None)
                        if compiled is not None
                        else fnmatch.fnmatch(k, pattern)
                    )
                ]
                for key in matched:
                    await cache.delete(key)
                    removed += 1
            except Exception as exc:
                logger.warning(
                    "caching.invalidate.pattern_failed tier=%s pattern=%s error=%s",
                    tier_name,
                    pattern,
                    exc,
                )
        self.total_invalidated += removed
        return removed

    async def invalidate_expired(self) -> int:
        """Trigger proactive TTL expiration cleanup on all tiers supporting it."""
        removed = 0
        for tier_name, cache in self._tiers.items():
            try:
                if hasattr(cache, "cleanup_expired"):
                    removed += int(await cache.cleanup_expired())
                elif hasattr(cache, "_cleanup_expired"):
                    removed += int(await cache._cleanup_expired())
            except Exception as exc:
                logger.warning(
                    "caching.invalidate.expired_failed tier=%s error=%s",
                    tier_name,
                    exc,
                )
        self.total_invalidated += removed
        return removed

    async def clear_tier(self, tier_name: str) -> int:
        """Clear a single cache tier by name (e.g. ``'L1'``, ``'L2'``, ``'L3'``, ``'L4'``)."""
        if tier_name not in self._tiers:
            raise KeyError(
                f"Unknown cache tier {tier_name!r}; registered tiers: {sorted(self._tiers)}"
            )
        cache = self._tiers[tier_name]
        count = len(await cache.keys())
        await cache.clear()
        self.total_invalidated += count
        return count

    async def clear_all(self) -> int:
        """Bulk-clear every registered cache tier."""
        return await self.invalidate_pattern("*")

    async def on_event(
        self,
        event_name: str,
        payload: Mapping[str, Any] | None = None,
    ) -> int:
        """Handle an application lifecycle event (e.g. config or model change) (FR-7.5)."""
        data = dict(payload or {})
        patterns = list(self._event_hooks.get(event_name, ()))
        if "pattern" in data and isinstance(data["pattern"], str):
            patterns.append(data["pattern"])
        if "key" in data and isinstance(data["key"], str):
            count = await self.invalidate_key(data["key"])
        else:
            count = 0
            for pat in patterns:
                count += await self.invalidate_pattern(pat)

        for cb in self._custom_callbacks:
            res = cb(event_name, data)
            if isinstance(res, Awaitable):
                await res
        return count


__all__ = [
    "CacheInvalidator",
    "EventCallback",
]
