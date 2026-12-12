"""
LLM Token, Semantic & Multi-Tier Prompt Caching module (EVO-025 & W6-03).

Preserves all EVO-025 backends and adds the W6-03 4-tier prompt caching system:
L1 Memory (LRU), L2 Disk (gzip), L3 Redis (distributed/pipelined), L4 Semantic
(pgvector HNSW + local fallback), ``OptimizedCache`` facade, and ``CacheInvalidator``.
"""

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

__all__ = [
    "AIOFILES_AVAILABLE",
    "EMBEDDING_DIM",
    "REDIS_ASYNC_AVAILABLE",
    "BaseCache",
    "CacheBackend",
    "CacheEntry",
    "CacheInvalidator",
    "CacheKey",
    "CacheMetrics",
    "CachedResponse",
    "EventCallback",
    "L1MemoryCache",
    "L2DiskCache",
    "MemoryCacheBackend",
    "OptimizedCache",
    "PromptCache",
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
