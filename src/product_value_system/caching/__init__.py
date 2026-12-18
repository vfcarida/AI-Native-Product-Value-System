"""
LLM Token, Semantic & Multi-Tier Prompt Caching module (EVO-025 & W6-03).

Preserves all EVO-025 backends and adds the W6-03 4-tier prompt caching system:
L1 Memory (LRU), L2 Disk (gzip), L3 Redis (distributed/pipelined), L4 Semantic
(pgvector HNSW + local fallback), ``OptimizedCache`` facade, and ``CacheInvalidator``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from product_value_system._lazy import resolve_lazy_export

if TYPE_CHECKING:
    from product_value_system.caching.cache_backends import (
        CacheBackend,
        CachedResponse,
        MemoryCacheBackend,
        RedisCacheBackend,
        SQLiteCacheBackend,
        TieredCacheBackend,
    )
    from product_value_system.caching.invalidation import CacheInvalidator, EventCallback
    from product_value_system.caching.l1_memory_cache import L1MemoryCache
    from product_value_system.caching.l2_disk_cache import AIOFILES_AVAILABLE, L2DiskCache
    from product_value_system.caching.models import BaseCache, CacheEntry, CacheKey, CacheMetrics
    from product_value_system.caching.optimized_cache import OptimizedCache
    from product_value_system.caching.prompt_cache import (
        PromptCache,
        cached_llm_call,
        deserialize_model_response,
        serialize_model_response,
    )
    from product_value_system.caching.redis_cache import REDIS_ASYNC_AVAILABLE, RedisCache
    from product_value_system.caching.semantic_cache import (
        EMBEDDING_DIM,
        SemanticCache,
        local_semantic_embedding,
    )
    from product_value_system.caching.similarity_matcher import (
        SimilarityMatcher,
        cosine_similarity,
        local_prompt_embedding,
    )

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "AIOFILES_AVAILABLE": ("product_value_system.caching.l2_disk_cache", "AIOFILES_AVAILABLE"),
    "BaseCache": ("product_value_system.caching.models", "BaseCache"),
    "CacheBackend": ("product_value_system.caching.cache_backends", "CacheBackend"),
    "CacheEntry": ("product_value_system.caching.models", "CacheEntry"),
    "CacheInvalidator": ("product_value_system.caching.invalidation", "CacheInvalidator"),
    "CacheKey": ("product_value_system.caching.models", "CacheKey"),
    "CacheMetrics": ("product_value_system.caching.models", "CacheMetrics"),
    "CachedResponse": ("product_value_system.caching.cache_backends", "CachedResponse"),
    "EMBEDDING_DIM": ("product_value_system.caching.semantic_cache", "EMBEDDING_DIM"),
    "EventCallback": ("product_value_system.caching.invalidation", "EventCallback"),
    "L1MemoryCache": ("product_value_system.caching.l1_memory_cache", "L1MemoryCache"),
    "L2DiskCache": ("product_value_system.caching.l2_disk_cache", "L2DiskCache"),
    "MemoryCacheBackend": ("product_value_system.caching.cache_backends", "MemoryCacheBackend"),
    "OptimizedCache": ("product_value_system.caching.optimized_cache", "OptimizedCache"),
    "PromptCache": ("product_value_system.caching.prompt_cache", "PromptCache"),
    "REDIS_ASYNC_AVAILABLE": (
        "product_value_system.caching.redis_cache",
        "REDIS_ASYNC_AVAILABLE",
    ),
    "RedisCache": ("product_value_system.caching.redis_cache", "RedisCache"),
    "RedisCacheBackend": ("product_value_system.caching.cache_backends", "RedisCacheBackend"),
    "SQLiteCacheBackend": ("product_value_system.caching.cache_backends", "SQLiteCacheBackend"),
    "SemanticCache": ("product_value_system.caching.semantic_cache", "SemanticCache"),
    "SimilarityMatcher": ("product_value_system.caching.similarity_matcher", "SimilarityMatcher"),
    "TieredCacheBackend": ("product_value_system.caching.cache_backends", "TieredCacheBackend"),
    "cached_llm_call": ("product_value_system.caching.prompt_cache", "cached_llm_call"),
    "cosine_similarity": ("product_value_system.caching.similarity_matcher", "cosine_similarity"),
    "deserialize_model_response": (
        "product_value_system.caching.prompt_cache",
        "deserialize_model_response",
    ),
    "local_prompt_embedding": (
        "product_value_system.caching.similarity_matcher",
        "local_prompt_embedding",
    ),
    "local_semantic_embedding": (
        "product_value_system.caching.semantic_cache",
        "local_semantic_embedding",
    ),
    "serialize_model_response": (
        "product_value_system.caching.prompt_cache",
        "serialize_model_response",
    ),
}

__all__ = [
    "AIOFILES_AVAILABLE",
    "BaseCache",
    "CacheBackend",
    "CacheEntry",
    "CacheInvalidator",
    "CacheKey",
    "CacheMetrics",
    "CachedResponse",
    "EMBEDDING_DIM",
    "EventCallback",
    "L1MemoryCache",
    "L2DiskCache",
    "MemoryCacheBackend",
    "OptimizedCache",
    "PromptCache",
    "REDIS_ASYNC_AVAILABLE",
    "RedisCache",
    "RedisCacheBackend",
    "SQLiteCacheBackend",
    "SemanticCache",
    "SimilarityMatcher",
    "TieredCacheBackend",
    "cached_llm_call",
    "cosine_similarity",
    "deserialize_model_response",
    "local_prompt_embedding",
    "local_semantic_embedding",
    "serialize_model_response",
]


def __getattr__(name: str) -> Any:
    """Lazily resolve caching exports without importing optional ``numpy``/``redis``."""
    return resolve_lazy_export(__name__, name, _LAZY_EXPORTS, globals())


def __dir__() -> list[str]:
    """Return sorted public attribute names for introspection and tab completion."""
    return sorted(set(globals()) | set(__all__))
