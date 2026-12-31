"""Unified 4-tier prompt caching facade (L1 -> L2 -> L3 -> L4 -> LLM) (W6-03)."""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from product_value_system.caching.invalidation import CacheInvalidator
from product_value_system.caching.l1_memory_cache import L1MemoryCache
from product_value_system.caching.l2_disk_cache import L2DiskCache
from product_value_system.caching.models import BaseCache, CacheEntry, CacheKey, CacheMetrics
from product_value_system.caching.redis_cache import RedisCache
from product_value_system.caching.semantic_cache import SemanticCache

logger = logging.getLogger(__name__)


def _estimate_tokens(text: str) -> int:
    """Lightweight deterministic token estimator (~4 chars/token) when provider usage absent."""
    return max(1, (len(text) + 3) // 4) if text else 0


class OptimizedCache:
    """
    Multi-tier prompt caching facade implementing sequential fallback
    (``L1 Memory -> L2 Disk -> L3 Redis -> L4 Semantic -> LLM``), write-through
    population, read-repair promotion, cache warming, pattern/event invalidation,
    cost-savings accounting, and graceful fault isolation across tiers.
    """

    def __init__(
        self,
        l1_enabled: bool = True,
        l2_enabled: bool = True,
        l3_enabled: bool = False,
        l4_enabled: bool = False,
        config_path: str | Path = "config/caching.yaml",
        *,
        l1_cache: L1MemoryCache | None = None,
        l2_cache: L2DiskCache | None = None,
        l3_cache: RedisCache | None = None,
        l4_cache: SemanticCache | None = None,
        disk_cache_path: str | Path | None = None,
        normalize_keys: bool = True,
        include_kwargs_in_key: bool = True,
        cost_per_1k_tokens_usd: float = 0.015,
        metrics_sink: Any | None = None,
    ) -> None:
        cfg = self._load_yaml_config(config_path)
        caching_cfg = cfg.get("caching") or {}
        l1_cfg = caching_cfg.get("l1_memory") or {}
        l2_cfg = caching_cfg.get("l2_disk") or {}
        l3_cfg = caching_cfg.get("l3_redis") or {}
        l4_cfg = caching_cfg.get("l4_semantic") or {}
        key_cfg = caching_cfg.get("cache_key") or {}

        self.enabled = bool(caching_cfg.get("enabled", True))
        self.l1_enabled = bool(l1_enabled)
        self.l2_enabled = bool(l2_enabled)
        self.l3_enabled = bool(l3_enabled)
        self.l4_enabled = bool(l4_enabled)
        self.normalize_keys = bool(key_cfg.get("normalize", normalize_keys))
        self.include_kwargs_in_key = bool(key_cfg.get("include_kwargs", include_kwargs_in_key))
        self.cost_per_1k_tokens_usd = float(cost_per_1k_tokens_usd)
        self.metrics_sink = metrics_sink

        self.l1: L1MemoryCache | None = self._init_l1_tier(l1_cache, caching_cfg, l1_cfg)
        self.l2: L2DiskCache | None = self._init_l2_tier(l2_cache, l2_cfg, disk_cache_path)
        self.l3: RedisCache | None = self._init_l3_tier(l3_cache, l3_cfg)
        self.l4: SemanticCache | None = self._init_l4_tier(l4_cache, caching_cfg, l4_cfg)

        tiers: dict[str, BaseCache] = {
            name: cache
            for name, cache in (
                ("L1", self.l1),
                ("L2", self.l2),
                ("L3", self.l3),
                ("L4", self.l4),
            )
            if cache is not None
        }
        self.invalidator = CacheInvalidator(tiers)

        self._hits = 0
        self._misses = 0
        self._tier_hits: dict[str, int] = {"L1": 0, "L2": 0, "L3": 0, "L4": 0}
        self._total_latency_ms = 0.0
        self._call_count = 0
        self._tokens_saved = 0
        self._cost_saved_usd = 0.0

    def _init_l1_tier(
        self,
        override: L1MemoryCache | None,
        caching_cfg: dict[str, Any],
        l1_cfg: dict[str, Any],
    ) -> L1MemoryCache | None:
        """Build or adopt the L1 in-memory cache tier."""
        if override is not None:
            return override
        if not self.l1_enabled:
            return None
        return L1MemoryCache(
            max_size=int(l1_cfg.get("max_size", caching_cfg.get("max_entries", 10_000))),
            default_ttl=int(l1_cfg.get("ttl", 3600)),
        )

    def _init_l2_tier(
        self,
        override: L2DiskCache | None,
        l2_cfg: dict[str, Any],
        disk_cache_path: str | Path | None,
    ) -> L2DiskCache | None:
        """Build or adopt the L2 persistent disk cache tier."""
        if override is not None:
            return override
        if not self.l2_enabled:
            return None
        return L2DiskCache(
            path=disk_cache_path or l2_cfg.get("path", "data/cache"),
            max_size_mb=float(l2_cfg.get("max_size_mb", 10_240)),
            compression=(str(l2_cfg.get("compression", "gzip")).lower() != "none"),
            compression_level=int(l2_cfg.get("compression_level", 6)),
            default_ttl=int(l2_cfg.get("ttl", 86_400)),
            cleanup_interval=int(l2_cfg.get("cleanup_interval", 3600)),
        )

    def _init_l3_tier(
        self, override: RedisCache | None, l3_cfg: dict[str, Any]
    ) -> RedisCache | None:
        """Build or adopt the L3 Redis cache tier."""
        if override is not None:
            return override
        if not self.l3_enabled:
            return None
        return RedisCache(
            url=str(l3_cfg.get("url", "redis://localhost:6379/0")),
            password=l3_cfg.get("password"),
            max_connections=int(l3_cfg.get("max_connections", 10)),
            ttl=int(l3_cfg.get("ttl", 3600)),
            key_prefix=str(l3_cfg.get("key_prefix", "llm_cache:")),
            compression_threshold=int(l3_cfg.get("compression_threshold", 10_240)),
        )

    def _init_l4_tier(
        self,
        override: SemanticCache | None,
        caching_cfg: dict[str, Any],
        l4_cfg: dict[str, Any],
    ) -> SemanticCache | None:
        """Build or adopt the L4 semantic similarity cache tier."""
        if override is not None:
            return override
        if not self.l4_enabled:
            return None
        return SemanticCache(
            db_url=l4_cfg.get("db_url"),
            embedding_model=str(l4_cfg.get("embedding_model", "all-MiniLM-L6-v2")),
            similarity_threshold=float(
                l4_cfg.get("similarity_threshold", caching_cfg.get("similarity_threshold", 0.95))
            ),
            max_results=int(l4_cfg.get("max_search_results", 1)),
            embedding_cache_size=int(l4_cfg.get("embedding_cache_size", 5000)),
        )

    @staticmethod
    def _load_yaml_config(config_path: str | Path) -> dict[str, Any]:
        path = Path(config_path)
        if not path.is_file():
            return {}
        try:
            loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
            return loaded if isinstance(loaded, dict) else {}
        except Exception as exc:
            logger.warning("caching.config.load_failed path=%s error=%s", path, exc)
            return {}

    def make_key(self, prompt: str, **llm_kwargs: Any) -> str:
        """Compute normalized deterministic SHA-256 key for ``prompt`` and optional kwargs."""
        return CacheKey.generate(
            prompt,
            normalize=self.normalize_keys,
            kwargs=llm_kwargs if self.include_kwargs_in_key else None,
        )

    async def get_or_call_llm(
        self,
        prompt: str,
        llm_callable: Callable[..., Awaitable[str]],
        bypass_cache: bool = False,
        **llm_kwargs: Any,
    ) -> tuple[str, CacheMetrics]:
        """
        Look up ``prompt`` across ``L1 -> L2 -> L3 -> L4`` and invoke ``llm_callable`` on miss.

        Returns ``(response_text, call_metrics)``. Never crashes on tier failures (EH-1.1..1.4).
        """
        started = time.perf_counter()
        key = self.make_key(prompt, **llm_kwargs)
        ttl_override = llm_kwargs.pop("cache_ttl", None)

        if self.enabled and not bypass_cache:
            hit_entry, hit_tier, similarity = await self._lookup_tiers(key, prompt)
            if hit_entry is not None and hit_tier is not None:
                latency_ms = (time.perf_counter() - started) * 1000.0
                saved_toks = max(
                    1,
                    hit_entry.tokens_input + hit_entry.tokens_output,
                )
                saved_usd = (saved_toks / 1000.0) * self.cost_per_1k_tokens_usd
                self._hits += 1
                self._tier_hits[hit_tier] = self._tier_hits.get(hit_tier, 0) + 1
                self._total_latency_ms += latency_ms
                self._call_count += 1
                self._tokens_saved += saved_toks
                self._cost_saved_usd += saved_usd

                # Promote slower-tier hits into faster exact-match tiers (read-repair)
                await self._promote_entry(key, hit_entry, hit_tier)

                call_metrics = self._build_call_metrics(
                    cache_hit=True,
                    cache_tier=hit_tier,
                    latency_ms=latency_ms,
                    tokens_saved=saved_toks,
                    cost_saved_usd=saved_usd,
                    similarity_score=similarity,
                )
                self._emit_monitoring_event(call_metrics)
                return hit_entry.response, call_metrics

        # Cache miss or bypassed -> invoke underlying LLM callable
        response = await (
            llm_callable(prompt, **llm_kwargs) if llm_kwargs else llm_callable(prompt)
        )
        latency_ms = (time.perf_counter() - started) * 1000.0
        self._misses += 1
        self._total_latency_ms += latency_ms
        self._call_count += 1

        if self.enabled and not bypass_cache:
            now = datetime.now(UTC)
            entry = CacheEntry(
                prompt_hash=key,
                response=response,
                tokens_input=_estimate_tokens(prompt),
                tokens_output=_estimate_tokens(response),
                ttl=int(ttl_override) if ttl_override is not None else 3600,
                created_at=now,
                last_accessed=now,
                access_count=0,
                cache_tier="L1",
                prompt=prompt,
            )
            await self._write_through(key, entry, prompt=prompt)

        call_metrics = self._build_call_metrics(
            cache_hit=False,
            cache_tier=None,
            latency_ms=latency_ms,
            tokens_saved=0,
            cost_saved_usd=0.0,
            similarity_score=None,
        )
        self._emit_monitoring_event(call_metrics)
        return response, call_metrics

    async def _lookup_exact_tier(
        self, tier: str, cache: BaseCache, key: str, *, log_error: bool
    ) -> CacheEntry | None:
        """Query one exact-key cache tier with fault isolation."""
        try:
            return await cache.get(key)
        except Exception as exc:  # EH-1.1 / EH-1.2
            log_fn = logger.error if log_error else logger.warning
            log_fn("caching.facade.%s_failed error=%s", tier.lower(), exc)
            return None

    async def _lookup_semantic_tier(self, prompt: str) -> tuple[CacheEntry, str, float] | None:
        """Query the L4 semantic similarity tier with fault isolation."""
        if not (self.l4_enabled and self.l4 is not None and self.l4.enabled):
            return None
        try:
            found = await self.l4.find_similar(prompt)
            if found is not None:
                entry, sim = found
                return entry, "L4", sim
        except Exception as exc:  # EH-1.3
            logger.error("caching.facade.l4_failed error=%s", exc)
        return None

    async def _lookup_tiers(
        self,
        key: str,
        prompt: str,
    ) -> tuple[CacheEntry | None, str | None, float | None]:
        exact_tiers: tuple[tuple[str, BaseCache | None, bool, bool], ...] = (
            ("L1", self.l1, self.l1_enabled, False),
            ("L2", self.l2, self.l2_enabled, False),
            ("L3", self.l3, bool(self.l3_enabled and self.l3 and self.l3.enabled), True),
        )
        for tier, cache, is_active, log_error in exact_tiers:
            if not is_active or cache is None:
                continue
            entry = await self._lookup_exact_tier(tier, cache, key, log_error=log_error)
            if entry is not None:
                return entry, tier, 1.0

        semantic_hit = await self._lookup_semantic_tier(prompt)
        if semantic_hit is not None:
            return semantic_hit
        return None, None, None

    async def _promote_entry(self, key: str, entry: CacheEntry, source_tier: str) -> None:
        if source_tier == "L1":
            return
        # Always promote slower hits into L1 for subsequent sub-ms lookups
        if self.l1_enabled and self.l1 is not None:
            try:
                await self.l1.set(key, entry)
            except Exception as exc:
                logger.debug("caching.facade.l1_promote_failed error=%s", exc)
        if source_tier in ("L3", "L4") and self.l2_enabled and self.l2 is not None:
            try:
                await self.l2.set(key, entry)
            except Exception as exc:
                logger.debug("caching.facade.l2_promote_failed error=%s", exc)

    async def _write_through(self, key: str, entry: CacheEntry, *, prompt: str) -> None:
        if self.l1_enabled and self.l1 is not None:
            try:
                await self.l1.set(key, entry)
            except Exception as exc:
                logger.warning("caching.facade.l1_write_failed error=%s", exc)
        if self.l2_enabled and self.l2 is not None:
            try:
                await self.l2.set(key, entry)
            except Exception as exc:
                logger.warning("caching.facade.l2_write_failed error=%s", exc)
        if self.l3_enabled and self.l3 is not None and self.l3.enabled:
            try:
                await self.l3.set(key, entry)
            except Exception as exc:
                logger.warning("caching.facade.l3_write_failed error=%s", exc)
        if self.l4_enabled and self.l4 is not None and self.l4.enabled:
            try:
                await self.l4.set(key, entry, prompt=prompt)
            except Exception as exc:
                logger.warning("caching.facade.l4_write_failed error=%s", exc)

    async def warm_cache(
        self,
        prompts: Sequence[str],
        llm_callable: Callable[[str], Awaitable[str]] | None = None,
    ) -> int:
        """Preload common prompts into enabled tiers on startup (FR-6.3)."""
        loaded = 0
        for raw in prompts:
            text = raw.strip()
            if not text or text.startswith("#"):
                continue
            if llm_callable is not None:
                await self.get_or_call_llm(text, llm_callable)
            else:
                key = self.make_key(text)
                now = datetime.now(UTC)
                entry = CacheEntry(
                    prompt_hash=key,
                    response=f"[warmed-placeholder] {text[:120]}",
                    tokens_input=_estimate_tokens(text),
                    tokens_output=16,
                    ttl=3600,
                    created_at=now,
                    last_accessed=now,
                    access_count=0,
                    cache_tier="L1",
                    prompt=text,
                )
                await self._write_through(key, entry, prompt=text)
            loaded += 1
        return loaded

    async def warm_from_file(
        self,
        prompts_file: str | Path = "config/warm_cache_prompts.txt",
        llm_callable: Callable[[str], Awaitable[str]] | None = None,
    ) -> int:
        """Load warm-cache prompts from a newline-delimited text file."""
        path = Path(prompts_file)
        if not path.is_file():
            return 0
        lines = path.read_text(encoding="utf-8").splitlines()
        return await self.warm_cache(lines, llm_callable=llm_callable)

    async def invalidate(self, pattern: str) -> int:
        """Invalidate exact key or glob/regex pattern across all tiers."""
        if (
            pattern != "*"
            and not any(ch in pattern for ch in "*?[]")
            and not pattern.startswith("re:")
        ):
            return await self.invalidator.invalidate_key(pattern)
        return await self.invalidator.invalidate_pattern(pattern)

    async def clear(self) -> int:
        """Bulk-clear every enabled cache tier."""
        return await self.invalidator.clear_all()

    async def metrics(self) -> CacheMetrics:
        """Aggregate hit rate, latency, storage size, evictions, and cost savings across tiers."""
        total = self._hits + self._misses
        hit_rate = (self._hits / total) if total > 0 else 0.0
        avg_lat = (self._total_latency_ms / self._call_count) if self._call_count > 0 else 0.0
        total_size_mb = 0.0
        total_evictions = 0
        for tier in (self.l1, self.l2, self.l3, self.l4):
            if tier is not None:
                tm = await tier.metrics()
                total_size_mb += tm.cache_size_mb
                total_evictions += tm.eviction_count
        return CacheMetrics(
            hit_count=self._hits,
            miss_count=self._misses,
            hit_rate=hit_rate,
            avg_latency_ms=avg_lat,
            cache_size_mb=total_size_mb,
            eviction_count=total_evictions,
            tier_distribution=dict(self._tier_hits),
            cache_hit=self._hits > 0,
            tokens_saved=self._tokens_saved,
            cost_saved_usd=self._cost_saved_usd,
        )

    def _build_call_metrics(
        self,
        *,
        cache_hit: bool,
        cache_tier: str | None,
        latency_ms: float,
        tokens_saved: int,
        cost_saved_usd: float,
        similarity_score: float | None,
    ) -> CacheMetrics:
        total = self._hits + self._misses
        return CacheMetrics(
            hit_count=self._hits,
            miss_count=self._misses,
            hit_rate=(self._hits / total) if total > 0 else 0.0,
            avg_latency_ms=(self._total_latency_ms / self._call_count)
            if self._call_count > 0
            else 0.0,
            tier_distribution=dict(self._tier_hits),
            cache_hit=cache_hit,
            cache_tier=cache_tier,
            latency_ms=latency_ms,
            tokens_saved=tokens_saved,
            cost_saved_usd=cost_saved_usd,
            similarity_score=similarity_score,
        )

    def _emit_monitoring_event(self, call_metrics: CacheMetrics) -> None:
        if self.metrics_sink is None:
            return
        try:
            if hasattr(self.metrics_sink, "record_cache_event"):
                self.metrics_sink.record_cache_event(
                    hit=call_metrics.cache_hit,
                    tier=call_metrics.cache_tier or "miss",
                    latency_ms=call_metrics.latency_ms,
                    tokens_saved=call_metrics.tokens_saved,
                    cost_saved_usd=call_metrics.cost_saved_usd,
                )
        except Exception as exc:  # pragma: no cover - never break calls on telemetry errors
            logger.debug("caching.metrics.emit_failed error=%s", exc)

    async def close(self) -> None:
        """Stop background cleanup tasks and close underlying distributed connections."""
        if self.l2 is not None:
            await self.l2.stop_background_cleanup()
        if self.l3 is not None:
            await self.l3.close()


__all__ = ["OptimizedCache"]
