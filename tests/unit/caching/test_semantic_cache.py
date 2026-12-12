"""Unit tests for L4 SemanticCache: similarity, pgvector pool, accuracy & cache (30+ tests)."""

from __future__ import annotations

import json
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from product_value_system.caching.models import CacheEntry
from product_value_system.caching.semantic_cache import (
    EMBEDDING_DIM,
    SemanticCache,
    local_semantic_embedding,
)


def _entry(
    response: str = "Paris",
    *,
    prompt: str = "What is the capital of France?",
    prompt_hash: str = "sem_1",
    ttl: int = 3600,
    age_seconds: float = 0.0,
    embedding: list[float] | None = None,
) -> CacheEntry:
    ts = datetime.now(UTC) - timedelta(seconds=age_seconds)
    return CacheEntry(
        prompt_hash=prompt_hash,
        response=response,
        tokens_input=10,
        tokens_output=15,
        ttl=ttl,
        created_at=ts,
        last_accessed=ts,
        access_count=0,
        cache_tier="L4",
        prompt=prompt,
        embedding=embedding,
    )


class _FakePGConn:
    def __init__(self, *, fail_search: bool = False, fail_write: bool = False) -> None:
        self.fail_search = fail_search
        self.fail_write = fail_write
        self.rows: dict[str, dict[str, Any]] = {}

    async def execute(self, sql: str, *args: Any) -> None:
        if self.fail_write:
            raise ConnectionError("pg connection lost")
        if "INSERT INTO" in sql:
            self.rows[str(args[0])] = {"payload": str(args[2]), "similarity": 0.99}
        elif "WHERE prompt_hash" in sql:
            self.rows.pop(str(args[0]), None)
        elif "DELETE FROM llm_semantic_cache" in sql:
            self.rows.clear()

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        if self.fail_search:
            raise ConnectionError("pg search timeout")
        return list(self.rows.values())[: int(args[2])]


class _FakePGPool:
    def __init__(self, conn: _FakePGConn) -> None:
        self._conn = conn

    @asynccontextmanager
    async def acquire(self) -> Any:
        yield self._conn


class TestSemanticCacheCore:
    @pytest.mark.parametrize(
        "kwargs",
        [
            {"similarity_threshold": 0.4},
            {"similarity_threshold": 1.1},
            {"max_results": 0},
            {"embedding_cache_size": 0},
        ],
    )
    def test_invalid_init_rejected(self, kwargs: dict[str, object]) -> None:
        with pytest.raises(ValueError):
            SemanticCache(**kwargs)  # type: ignore[arg-type]

    def test_invalid_db_url_and_strict_missing_model_disable_l4(self) -> None:
        bad_url = SemanticCache(db_url="mysql://bad-host/db")
        assert bad_url.enabled is False

        strict = SemanticCache(fallback_in_memory=False)
        assert strict.enabled is False

    def test_pgvector_ddl_contains_hnsw_index_params(self) -> None:
        ddl = SemanticCache.get_pgvector_ddl()
        assert "CREATE EXTENSION IF NOT EXISTS vector" in ddl
        assert "USING hnsw" in ddl
        assert "m = 16, ef_construction = 64" in ddl
        assert f"vector({EMBEDDING_DIM})" in ddl

    @pytest.mark.asyncio
    async def test_finds_paraphrase_and_rejects_dissimilar_and_entity_swap(self) -> None:
        cache = SemanticCache(similarity_threshold=0.95)
        await cache.set(
            "france_cap",
            _entry("Paris", prompt="What is the capital of France?"),
            prompt="What is the capital of France?",
        )

        hit = await cache.find_similar("What's the capital city of France?")
        assert hit is not None
        entry, sim = hit
        assert entry.response == "Paris"
        assert sim >= 0.95

        assert await cache.find_similar("What is the weather in Tokyo?") is None
        assert await cache.find_similar("What is the capital of Germany?") is None

    @pytest.mark.asyncio
    async def test_embedding_cache_avoids_recomputing_embeddings(self) -> None:
        calls = 0

        def _counting_embedder(text: str) -> list[float]:
            nonlocal calls
            calls += 1
            return local_semantic_embedding(text)

        cache = SemanticCache(embedder=_counting_embedder, embedding_cache_size=2)
        v1 = await cache.embed("Hello World")
        v2 = await cache.embed("  hello   world ")
        assert v1 == v2
        assert calls == 1

        # Trigger LRU eviction of embedding cache
        await cache.embed("Prompt two")
        await cache.embed("Prompt three")
        assert len(cache._embedding_cache) == 2

    @pytest.mark.asyncio
    async def test_dimension_mismatch_regenerates_embedding_eh32(self) -> None:
        cache = SemanticCache()
        bad_emb_entry = _entry("Paris", embedding=[1.0, 2.0, 3.0])
        await cache.set("k_mismatch", bad_emb_entry, prompt="What is the capital of France?")
        stored = await cache.get("k_mismatch")
        assert stored is not None
        assert stored.embedding is not None
        assert len(stored.embedding) == EMBEDDING_DIM

    @pytest.mark.asyncio
    async def test_expired_entries_evicted_on_get_and_find_similar(self) -> None:
        cache = SemanticCache()
        await cache.set("stale", _entry("old", ttl=1, age_seconds=10), prompt="Stale query text")
        assert await cache.get("stale") is None

        await cache.set(
            "stale2", _entry("old2", ttl=1, age_seconds=10), prompt="Another stale query"
        )
        assert await cache.find_similar("Another stale query") is None

    @pytest.mark.asyncio
    async def test_exact_get_delete_clear_keys_and_metrics(self) -> None:
        cache = SemanticCache()
        assert await cache.find_similar("empty store") is None
        await cache.set("k1", _entry("r1", prompt="Analyze checkout metrics"))
        assert await cache.keys() == ["k1"]
        assert await cache.get("k1") is not None
        assert await cache.get("missing") is None
        m = await cache.metrics()
        assert m.hit_count == 1
        assert m.miss_count == 2
        await cache.delete("k1")
        assert await cache.keys() == []
        await cache.set("k2", _entry("r2", prompt="Test clear"))
        await cache.clear()
        assert await cache.keys() == []

    @pytest.mark.asyncio
    async def test_pgvector_pool_upsert_search_delete_and_failure_degradation(self) -> None:
        conn = _FakePGConn()
        cache = SemanticCache(
            db_url="postgresql://user:pass@localhost/cache_db",
            pg_pool=_FakePGPool(conn),
        )
        await cache.set("pg1", _entry("PG Paris", prompt="What is the capital of France?"))
        assert "pg1" in conn.rows
        hit = await cache.find_similar("What's the capital city of France?")
        assert hit is not None and hit[0].response == "PG Paris"
        await cache.delete("pg1")
        assert "pg1" not in conn.rows
        await cache.clear()

        # Simulate pg outage with fallback_in_memory=True vs False
        conn.fail_write = True
        conn.fail_search = True
        await cache.set("pg2", _entry("InMem Fallback", prompt="Fallback prompt"))
        fb_hit = await cache.find_similar("Fallback prompt")
        assert fb_hit is not None and fb_hit[0].response == "InMem Fallback"

        strict_cache = SemanticCache(
            db_url="postgresql://user:pass@localhost/cache_db",
            pg_pool=_FakePGPool(conn),
            embedder=local_semantic_embedding,
            fallback_in_memory=False,
        )
        await strict_cache.set("pg3", _entry("Fail", prompt="Strict prompt"))
        assert strict_cache.enabled is False
        assert await strict_cache.get("pg3") is None
        assert await strict_cache.find_similar("Strict prompt") is None

    @pytest.mark.asyncio
    async def test_semantic_search_latency_under_100ms_on_500_entries(self) -> None:
        cache = SemanticCache()
        for i in range(500):
            await cache.set(f"p_{i}", _entry(f"resp_{i}", prompt=f"Analyze product metric {i}"))
        start = time.perf_counter()
        hit = await cache.find_similar("Analyze product metric 250")
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        assert hit is not None and hit[0].response == "resp_250"
        assert elapsed_ms < 100.0


class TestSemanticCacheAccuracyBenchmark:
    @pytest.mark.asyncio
    async def test_ar4_100_labeled_pairs_precision_above_98_and_recall_above_85(self) -> None:
        """AR-4 / AC-12 / AC-13 / AC-15: >=98% precision, >=85% recall, <2% FPR at 0.95."""
        pairs = json.loads(
            Path("tests/fixtures/semantic_prompt_pairs.json").read_text(encoding="utf-8")
        )
        assert len(pairs) == 100

        tp = fp = tn = fn = 0
        for pair in pairs:
            cache = SemanticCache(similarity_threshold=0.95)
            await cache.set(
                "orig", _entry("cached_answer", prompt=pair["prompt_a"]), prompt=pair["prompt_a"]
            )
            matched = (await cache.find_similar(pair["prompt_b"])) is not None
            if pair["is_similar"] and matched:
                tp += 1
            elif not pair["is_similar"] and matched:
                fp += 1
            elif not pair["is_similar"] and not matched:
                tn += 1
            else:
                fn += 1

        precision = tp / max(1, tp + fp)
        recall = tp / max(1, tp + fn)
        fpr = fp / max(1, fp + tn)
        assert precision >= 0.98
        assert recall >= 0.85
        assert fpr < 0.02

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "p1,p2,should_match",
        [
            ("Explain OWASP prompt injection", "Describe OWASP prompt injection", True),
            ("Optimize PostgreSQL query cost", "Improve PostgreSQL query pricing", True),
            ("List canary rollback steps", "Give me a canary rollback guide", True),
            ("Summarize weekly DORA metrics", "Give me an overview of weekly DORA metrics", True),
            ("Reset my password", "Reset my account password", True),
            ("Diagnose Redis timeout error", "Troubleshoot Redis timeout failure", True),
            ("What is the capital of France?", "What is the capital of Spain?", False),
            ("Explain Cedar authorization rules", "Explain GraphQL schema federation", False),
            ("Calculate A/B test sample size", "Calculate cloud depreciation schedule", False),
            ("Audit GDPR retention compliance", "Audit office badge entry compliance", False),
            ("Compare Thompson sampling and UCB1", "Compare Kafka and RabbitMQ throughput", False),
            ("Optimize LLM prompt caching cost", "Optimize frontend image compression", False),
            ("Reduce API response time", "Increase database storage quota", False),
            ("Evaluate agent trajectory coherence", "Evaluate mobile battery consumption", False),
            ("Summarize SLO error budget policy", "Summarize HR vacation accrual policy", False),
            ("Detect secret leak in pull request", "Detect broken CSS grid alignment", False),
            ("Validate feature flag targeting", "Validate SSL certificate expiry", False),
            ("Outline disaster recovery steps", "Outline laptop provisioning steps", False),
        ],
    )
    async def test_parametrized_semantic_pairs(
        self,
        p1: str,
        p2: str,
        should_match: bool,
    ) -> None:
        cache = SemanticCache(similarity_threshold=0.95)
        await cache.set("k", _entry("ans", prompt=p1), prompt=p1)
        matched = (await cache.find_similar(p2)) is not None
        assert matched is should_match
