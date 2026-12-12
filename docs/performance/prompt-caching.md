# Multi-Tier Prompt Caching Architecture Guide (W6-03 / PERF-001)

The **W6-03 Multi-Tier Prompt Caching System** (`src/product_value_system/caching/`) extends the existing EVO-025 `PromptCache` foundation with a 4-tier caching hierarchy (`L1 Memory -> L2 Disk -> L3 Redis -> L4 Semantic -> LLM`), transparent adapter middleware, pattern/event invalidation, startup cache warming, and monitoring telemetry.

---

## 1. Architecture Overview

```mermaid
flowchart LR
    REQ["Prompt + kwargs"] --> KEY["CacheKey\n(Normalized SHA-256)"]
    KEY --> L1["L1 Memory Cache\n(OrderedDict LRU, <5ms)"]
    L1 -->|miss| L2["L2 Disk Cache\n(2-level shard + gzip, <20ms)"]
    L2 -->|miss| L3["L3 Redis Cache\n(Distributed + Pipeline, <50ms)"]
    L3 -->|miss| L4["L4 Semantic Cache\n(384-dim Cosine >=0.95 / pgvector HNSW, <100ms)"]
    L4 -->|miss| LLM["Underlying LLM Adapter"]
    LLM -->|write-through| L1
    LLM -->|write-through| L2
    LLM -->|write-through| L3
    LLM -->|write-through| L4
```

### Backward Compatibility with EVO-025

All pre-existing EVO-025 components (`PromptCache`, `MemoryCacheBackend`, `SQLiteCacheBackend`, `RedisCacheBackend`, `TieredCacheBackend`, `SimilarityMatcher`) remain 100% preserved. W6-03 adds:

| File | Primary APIs | Purpose |
| --- | --- | --- |
| `models.py` | `CacheEntry`, `CacheKey`, `CacheMetrics`, `BaseCache` | Deterministic SHA-256 key normalization, `PVZC` gzip framing, integrity checksums |
| `l1_memory_cache.py` | `L1MemoryCache` | Sub-millisecond `asyncio.Lock`-guarded `OrderedDict` LRU cache (10K entries default) |
| `l2_disk_cache.py` | `L2DiskCache` | 2-level hash-prefix sharded disk cache, gzip level 6 compression, quota/ENOSPC eviction, background expiry cleanup |
| `redis_cache.py` | `RedisCache` | Async Redis client with connection pooling, `get_many`/`set_many` pipelining, `>10KB` gzip compression, exponential retries |
| `semantic_cache.py` | `SemanticCache`, `local_semantic_embedding` | 384-dim embeddings with L1 LRU embedding cache, pgvector HNSW DDL (`M=16, efConstruction=64`) + fast vectorized local fallback |
| `optimized_cache.py` | `OptimizedCache` | Sequential `L1 -> L2 -> L3 -> L4 -> LLM` lookup, read-repair promotion, write-through, warming, metrics & cost savings |
| `invalidation.py` | `CacheInvalidator` | Exact key, glob wildcard (`*`), regex (`re:...`), TTL sweep, tier clear, and event hooks (`model_changed`, `agent_config_changed`) |
| `adapters/llm_adapter.py` | `CachedLLMAdapter` (`LLMAdapter`) | Transparent middleware wrapping any `ModelAdapter`, `ILLMAdapter`, or async callable with `bypass=True` support |

---

## 2. Configuration Guide (`config/caching.yaml`)

Safe production rollout defaults: **L1 and L2 are enabled out of the box** (zero external infrastructure required), while **L3 (Redis) and L4 (pgvector)** are opt-in (`enabled: false`):

```yaml
caching:
  enabled: true
  l1_memory:
    enabled: true
    max_size: 10000
    ttl: 3600
  l2_disk:
    enabled: true
    max_size_mb: 10240
    path: data/cache/
    compression: gzip
    compression_level: 6
    ttl: 86400
    cleanup_interval: 3600
  l3_redis:
    enabled: false
    url: redis://localhost:6379/0
    max_connections: 10
    ttl: 3600
    key_prefix: "llm_cache:"
    compression_threshold: 10240
  l4_semantic:
    enabled: false
    db_url: null
    embedding_model: all-MiniLM-L6-v2
    similarity_threshold: 0.95
    max_search_results: 1
    embedding_cache_size: 5000
  warm_cache:
    enabled: true
    prompts_file: config/warm_cache_prompts.txt
```

### Enabling pgvector HNSW for L4 in PostgreSQL

Run the DDL returned by `SemanticCache.get_pgvector_ddl()` once against your PostgreSQL database:

```sql
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS llm_semantic_cache (
    prompt_hash TEXT PRIMARY KEY,
    prompt TEXT NOT NULL,
    payload JSONB NOT NULL,
    embedding vector(384) NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_llm_semantic_cache_hnsw
    ON llm_semantic_cache USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);
```

---

## 3. Usage Examples

### Transparent LLM Adapter Integration
```python
from product_value_system.adapters import CachedLLMAdapter, create_adapter
from product_value_system.caching import OptimizedCache
from product_value_system.monitoring.metrics import get_metrics

cache = OptimizedCache(
    l1_enabled=True,
    l2_enabled=True,
    l3_enabled=False,
    l4_enabled=True,
    metrics_sink=get_metrics(),
)
llm = CachedLLMAdapter(client=create_adapter("openai"), cache=cache)

# First call populates enabled tiers; subsequent identical or >=0.95-similar prompts hit cache
answer = await llm.call_llm("Summarize our SLO error budget policy.")

# Bypass cache during debugging or A/B evaluation
fresh = await llm.call_llm("Summarize our SLO error budget policy.", bypass=True)
```

### Cache Warming & Event-Driven Invalidation
```python
# Preload high-frequency prompts at service startup
await cache.warm_from_file("config/warm_cache_prompts.txt", llm_callable=llm._call_llm_direct)

# Invalidate by glob, regex, exact key, or lifecycle event
await cache.invalidate("re:^[a-f0-9]{64}$")
await cache.invalidator.on_event("model_changed")
```

### CLI Operations (`NFR-4.4`)
```bash
python -m product_value_system.caching stats
python -m product_value_system.caching clear
```

---

## 4. Cost Reduction & ROI Analysis

Using the 1,000-prompt production-like benchmark (`tests/fixtures/production_prompts.txt`: 37% unique, 42% exact duplicates, 21% semantic paraphrases):

- **Observed cache hit rate:** **63.0%** (`42.0%` L1 exact + `21.0%` L4 semantic).
- **LLM API call & token reduction:** **63.0%** (`370` LLM calls vs. `1,000` uncached).
- **Illustrative monthly ROI at 1M prompts/month** (`1,000` tokens/prompt avg, `$0.015 / 1K` output tokens):
  - Uncached LLM spend: `~$15,000 / month`
  - Cached LLM spend (`63%` hit rate): `~$5,550 / month` (**`$9,450 / month` saved**)
  - Optional L3 Redis + L4 pgvector infrastructure (`r7g.large` + Aurora storage): `~$350 / month`
  - **Net savings:** `~$9,100 / month` (~`26x` infrastructure ROI; L1/L2-only deployment has `$0` extra infra cost).

---

## 5. Monitoring, Troubleshooting & Rollback

- **Telemetry:** Pass `metrics_sink=PVSMetrics()` to `OptimizedCache` and read `get_cache_metrics_snapshot()` for `hits`, `misses`, `hit_rate`, `tier_hits`, `tokens_saved`, `cost_saved_usd`, and `avg_latency_ms`.
- **Corruption & Outage Safety:** Every `CacheEntry` carries a SHA-256 integrity checksum; corrupted files/keys are deleted automatically and treated as cache misses. Redis or pgvector outages automatically degrade to L1/L2 + LLM without raising exceptions to callers.
- **Rollback:** Set `caching.enabled: false` (or disable individual tiers `l3_redis.enabled: false` / `l4_semantic.enabled: false`) in `config/caching.yaml` — zero code changes required.
