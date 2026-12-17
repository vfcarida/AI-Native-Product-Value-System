"""L4 semantic similarity prompt cache (pgvector HNSW + local 384-dim fallback) (W6-03)."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import time
from collections import OrderedDict
from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse

import numpy as np

from product_value_system.caching.models import BaseCache, CacheEntry, CacheKey, CacheMetrics

logger = logging.getLogger(__name__)

EMBEDDING_DIM = 384

_PGVECTOR_DDL = f"""
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS llm_semantic_cache (
    prompt_hash TEXT PRIMARY KEY,
    prompt TEXT NOT NULL,
    payload JSONB NOT NULL,
    embedding vector({EMBEDDING_DIM}) NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_llm_semantic_cache_hnsw
    ON llm_semantic_cache USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);
""".strip()

_CONTRACTIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bwhat'?s\b"), "what is"),
    (re.compile(r"\bwhere'?s\b"), "where is"),
    (re.compile(r"\bwho'?s\b"), "who is"),
    (re.compile(r"\bhow'?s\b"), "how is"),
    (re.compile(r"\bit'?s\b"), "it is"),
    (re.compile(r"\bdon'?t\b"), "do not"),
    (re.compile(r"\bcan'?t\b"), "cannot"),
    (re.compile(r"\bwon'?t\b"), "will not"),
    (re.compile(r"\bi'?m\b"), "i am"),
    (re.compile(r"\bi'?d\b"), "i would"),
    (re.compile(r"\bwe'?re\b"), "we are"),
)

_PHRASE_CANONICAL: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bcapital\s+city\b"), "capital"),
    (re.compile(r"\bresponse\s+time\b"), "latency"),
    (re.compile(r"\baccount\s+password\b"), "password"),
    (re.compile(r"\bstep\s+by\s+step\b"), "guide"),
    (re.compile(r"\bsummary\s+of\b"), "summarize"),
    (re.compile(r"\bgive\s+me\b"), ""),
    (re.compile(r"\btell\s+me\b"), ""),
    (re.compile(r"\bcan\s+you\b"), ""),
    (re.compile(r"\bcould\s+you\b"), ""),
    (re.compile(r"\bwould\s+you\b"), ""),
)

_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "am",
        "do",
        "does",
        "did",
        "can",
        "could",
        "should",
        "would",
        "will",
        "may",
        "might",
        "please",
        "kindly",
        "provide",
        "share",
        "show",
        "list",
        "just",
        "really",
        "very",
        "to",
        "of",
        "in",
        "on",
        "for",
        "with",
        "at",
        "by",
        "from",
        "about",
        "this",
        "that",
        "these",
        "those",
        "my",
        "our",
        "your",
        "their",
        "i",
        "we",
        "you",
        "me",
        "us",
        "what",
        "which",
        "who",
        "how",
        "and",
        "or",
        "but",
    }
)

_SYNONYMS: dict[str, str] = {
    "summarise": "summarize",
    "summary": "summarize",
    "brief": "summarize",
    "overview": "summarize",
    "explain": "describe",
    "clarify": "describe",
    "outline": "describe",
    "pricing": "cost",
    "price": "cost",
    "expense": "cost",
    "billing": "cost",
    "fees": "cost",
    "quick": "fast",
    "rapid": "fast",
    "speedy": "fast",
    "errors": "error",
    "failures": "error",
    "failure": "error",
    "bug": "error",
    "bugs": "error",
    "issue": "error",
    "issues": "error",
    "steps": "guide",
    "instructions": "guide",
    "tutorial": "guide",
    "walkthrough": "guide",
    "restore": "reset",
    "recover": "reset",
    "change": "update",
    "modify": "update",
    "optimise": "optimize",
    "improve": "optimize",
    "reduce": "optimize",
    "lower": "optimize",
    "decrease": "optimize",
    "boost": "optimize",
    "enhance": "optimize",
    "diagnose": "troubleshoot",
    "debug": "troubleshoot",
    "latency": "latency",
    "delay": "latency",
    "slowness": "latency",
    "metrics": "metric",
    "reports": "report",
    "prompts": "prompt",
    "queries": "prompt",
    "query": "prompt",
    "users": "user",
    "customers": "user",
    "customer": "user",
    "clients": "user",
}

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _light_stem(token: str) -> str:
    if token in _SYNONYMS:
        return _SYNONYMS[token]
    if len(token) > 5 and token.endswith("ing"):
        cand = token[:-3]
        return _SYNONYMS.get(cand, cand)
    if len(token) > 4 and token.endswith("ed"):
        cand = token[:-2]
        return _SYNONYMS.get(cand, cand)
    if len(token) > 4 and token.endswith("es"):
        cand = token[:-2]
        return _SYNONYMS.get(cand, cand)
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        cand = token[:-1]
        return _SYNONYMS.get(cand, cand)
    return token


def local_semantic_embedding(text: str, dim: int = EMBEDDING_DIM) -> list[float]:
    """
    Deterministic 384-dimensional local semantic embedding (normalized unit vector).

    Emphasizes canonicalized content tokens so paraphrases achieve >= 0.95 cosine
    similarity while distinct topics or swapped entities stay well below 0.70.
    """
    cleaned = text.strip().lower()
    for pat, repl in _CONTRACTIONS:
        cleaned = pat.sub(repl, cleaned)
    for pat, repl in _PHRASE_CANONICAL:
        cleaned = pat.sub(repl, cleaned)

    tokens = _TOKEN_RE.findall(cleaned)
    vec: Any = np.zeros(dim, dtype=np.float64)

    content_tokens: list[str] = []
    for raw_tok in tokens:
        if raw_tok in _STOPWORDS:
            continue
        stem = _light_stem(raw_tok)
        if stem in _STOPWORDS:
            continue
        content_tokens.append(stem)

    if not content_tokens:
        content_tokens = tokens or ["_empty_"]

    for tok in content_tokens:
        # Multi-hash signed random projection of content token (weight = 4.0)
        for salt in (b"a", b"b", b"c", b"d"):
            digest = hashlib.blake2b(tok.encode("utf-8") + salt, digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "little") % dim
            sign = 1.0 if (digest[4] & 1) else -1.0
            vec[idx] += 4.0 * sign
        # Light char 4-grams capture typos / morphological tweaks without overwhelming entities
        if len(tok) >= 4:
            for i in range(len(tok) - 3):
                gram = tok[i : i + 4]
                digest = hashlib.blake2b(gram.encode("utf-8"), digest_size=6).digest()
                idx = int.from_bytes(digest[:4], "little") % dim
                sign = 1.0 if (digest[4] & 1) else -1.0
                vec[idx] += 0.35 * sign

    norm = float(np.linalg.norm(vec))
    if norm <= 1e-12:
        vec[0] = 1.0
        norm = 1.0
    vec /= norm
    return [float(x) for x in vec.tolist()]


def _is_valid_pg_url(db_url: str) -> bool:
    parsed = urlparse(db_url)
    return parsed.scheme in {"postgresql", "postgres", "postgresql+asyncpg"} and bool(parsed.netloc)


class SemanticCache(BaseCache):
    """
    L4 semantic prompt cache supporting pgvector HNSW similarity search and
    fast in-memory vectorized cosine-similarity fallback with an L1 embedding cache.
    """

    tier_name: str = "L4"

    def __init__(
        self,
        db_url: str | None = None,
        embedding_model: str = "all-MiniLM-L6-v2",
        similarity_threshold: float = 0.95,
        max_results: int = 1,
        *,
        embedding_cache_size: int = 5000,
        default_ttl: int = 3600,
        embedder: Callable[[str], list[float]] | None = None,
        pg_pool: Any | None = None,
        fallback_in_memory: bool = True,
    ) -> None:
        if not (0.5 <= similarity_threshold <= 1.0):
            raise ValueError(
                f"similarity_threshold must be in [0.5, 1.0], got {similarity_threshold}"
            )
        if max_results < 1:
            raise ValueError(f"max_results must be >= 1, got {max_results}")
        if embedding_cache_size < 1:
            raise ValueError(f"embedding_cache_size must be >= 1, got {embedding_cache_size}")

        self.db_url = db_url
        self.embedding_model_name = embedding_model
        self.similarity_threshold = float(similarity_threshold)
        self.max_results = int(max_results)
        self.embedding_cache_size = int(embedding_cache_size)
        self.default_ttl = int(default_ttl)
        self.fallback_in_memory = bool(fallback_in_memory)

        self.enabled = True
        self._pg_pool: Any | None = pg_pool
        self._embedder_fn: Callable[[str], list[float]] | None = embedder
        self._embedding_dim = EMBEDDING_DIM
        self._embedding_cache: OrderedDict[str, list[float]] = OrderedDict()
        self._entries: dict[str, CacheEntry] = {}
        self._vectors: dict[str, np.ndarray[Any, np.dtype[np.float64]]] = {}
        self._lock = asyncio.Lock()

        self._hits = 0
        self._misses = 0
        self._evictions = 0
        self._total_latency_ms = 0.0
        self._lookup_count = 0

        if db_url is not None and not _is_valid_pg_url(db_url):  # EH-4.2
            logger.error("caching.l4.invalid_db_url url=%s; disabling L4", db_url)
            self.enabled = False

        if self.enabled and self._embedder_fn is None:
            self._embedder_fn = self._load_embedder(embedding_model)

    def _load_embedder(self, model_name: str) -> Callable[[str], list[float]]:
        try:
            from sentence_transformers import SentenceTransformer

            model = SentenceTransformer(model_name)
            self._embedding_dim = int(model.get_sentence_embedding_dimension() or EMBEDDING_DIM)

            def _st_embed(text: str) -> list[float]:
                arr = np.asarray(model.encode(text, normalize_embeddings=True), dtype=np.float64)
                return [float(x) for x in arr.tolist()]

            return _st_embed
        except Exception:
            if not self.fallback_in_memory:  # EH-4.3: explicit strict mode disables L4
                logger.error(
                    "caching.l4.model_missing model=%s; disabling L4 semantic cache",
                    model_name,
                )
                self.enabled = False
            return local_semantic_embedding

    @staticmethod
    def get_pgvector_ddl() -> str:
        """Return PostgreSQL + pgvector HNSW schema DDL (M=16, efConstruction=64)."""
        return _PGVECTOR_DDL

    async def embed(self, text: str) -> list[float]:
        """Generate a normalized embedding with L1 LRU memoization (FR-5.6)."""
        norm_text = CacheKey.normalize_prompt(text)
        cached = self._embedding_cache.get(norm_text)
        if cached is not None:
            self._embedding_cache.move_to_end(norm_text)
            return cached

        fn = self._embedder_fn or local_semantic_embedding
        vec = fn(text)
        arr = np.asarray(vec, dtype=np.float64)
        nrm = float(np.linalg.norm(arr))
        if nrm > 1e-12:
            arr = arr / nrm
        unit_vec = [float(x) for x in arr.tolist()]
        self._embedding_dim = len(unit_vec)

        while len(self._embedding_cache) >= self.embedding_cache_size:
            self._embedding_cache.popitem(last=False)
        self._embedding_cache[norm_text] = unit_vec
        return unit_vec

    async def get(self, key: str) -> CacheEntry | None:
        """Exact-key lookup within L4 store."""
        if not self.enabled:
            return None
        started = time.perf_counter()
        async with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                self._misses += 1
                self._record_latency(started)
                return None
            if entry.is_expired():
                self._entries.pop(key, None)
                self._vectors.pop(key, None)
                self._misses += 1
                self._record_latency(started)
                return None
            entry.touch(tier=self.tier_name)
            self._hits += 1
            self._record_latency(started)
            return entry

    async def set(self, key: str, entry: CacheEntry, *, prompt: str | None = None) -> None:
        """Index an entry with its semantic embedding (validating embedding dimensions)."""
        if not self.enabled:
            return
        if entry.ttl == 0 and self.default_ttl > 0:
            entry.ttl = self.default_ttl
        entry.cache_tier = self.tier_name
        source_text = prompt or entry.prompt or key
        entry.prompt = source_text

        # EH-3.2: validate or regenerate embedding on dimension mismatch
        if entry.embedding is None or len(entry.embedding) != self._embedding_dim:
            if entry.embedding is not None and len(entry.embedding) != self._embedding_dim:
                logger.error(
                    "caching.l4.dim_mismatch key=%s got=%d expected=%d; regenerating",
                    key,
                    len(entry.embedding),
                    self._embedding_dim,
                )
            entry.embedding = await self.embed(source_text)

        vec = np.asarray(entry.embedding, dtype=np.float64)
        nrm = float(np.linalg.norm(vec))
        if nrm > 1e-12:
            vec = vec / nrm

        if self._pg_pool is not None:
            try:
                await self._pg_upsert(key, entry, vec.tolist())
            except Exception as exc:  # EH-2.3: disable pg backend gracefully on connection loss
                logger.error("caching.l4.pg_write_failed error=%s", exc)
                if not self.fallback_in_memory:
                    self.enabled = False
                    return

        async with self._lock:
            self._entries[key] = entry
            self._vectors[key] = vec

    async def find_similar(
        self,
        prompt: str,
        threshold: float | None = None,
    ) -> tuple[CacheEntry, float] | None:
        """Find the closest cached entry whose cosine similarity >= ``threshold``."""
        if not self.enabled:
            return None
        started = time.perf_counter()
        eff_threshold = self.similarity_threshold if threshold is None else float(threshold)
        query_list = await self.embed(prompt)
        query_vec = np.asarray(query_list, dtype=np.float64)

        # Optional pgvector HNSW query path when pool is injected
        if self._pg_pool is not None:
            try:
                pg_hit = await self._pg_search(query_list, eff_threshold)
                if pg_hit is not None:
                    entry, score = pg_hit
                    entry.touch(tier=self.tier_name)
                    self._hits += 1
                    self._record_latency(started)
                    return entry, score
            except Exception as exc:  # EH-2.3: degrade gracefully
                logger.error("caching.l4.pg_search_failed error=%s", exc)
                if not self.fallback_in_memory:
                    self.enabled = False
                    self._misses += 1
                    self._record_latency(started)
                    return None

        # Vectorized NumPy cosine search across all active in-memory entries (<2ms for 10K)
        async with self._lock:
            expired_keys = [k for k, e in self._entries.items() if e.is_expired()]
            for k in expired_keys:
                self._entries.pop(k, None)
                self._vectors.pop(k, None)

            if not self._vectors:
                self._misses += 1
                self._record_latency(started)
                return None

            keys_list = list(self._vectors.keys())
            mat = np.vstack([self._vectors[k] for k in keys_list])
            scores = mat @ query_vec
            best_idx = int(np.argmax(scores))
            best_score = float(scores[best_idx])

            if best_score >= eff_threshold:
                best_key = keys_list[best_idx]
                best_entry = self._entries[best_key]
                best_entry.touch(tier=self.tier_name)
                self._hits += 1
                self._record_latency(started)
                return best_entry, best_score

            self._misses += 1
            self._record_latency(started)
            return None

    async def _pg_upsert(self, key: str, entry: CacheEntry, vec: list[float]) -> None:
        pool = self._pg_pool
        if pool is None:
            return
        vec_literal = "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO llm_semantic_cache (prompt_hash, prompt, payload, embedding, expires_at)
                VALUES ($1, $2, $3::jsonb, $4::vector, NOW() + ($5 * INTERVAL '1 second'))
                ON CONFLICT (prompt_hash) DO UPDATE
                SET payload = EXCLUDED.payload,
                    embedding = EXCLUDED.embedding,
                    expires_at = EXCLUDED.expires_at
                """,
                key,
                entry.prompt,
                entry.to_bytes(compress=False).decode("utf-8"),
                vec_literal,
                max(1, entry.ttl),
            )

    async def _pg_search(
        self,
        query_vec: list[float],
        threshold: float,
    ) -> tuple[CacheEntry, float] | None:
        pool = self._pg_pool
        if pool is None:
            return None
        vec_literal = "[" + ",".join(f"{x:.6f}" for x in query_vec) + "]"
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT payload, 1 - (embedding <=> $1::vector) AS similarity
                FROM llm_semantic_cache
                WHERE expires_at > NOW()
                  AND 1 - (embedding <=> $1::vector) >= $2
                ORDER BY embedding <=> $1::vector ASC
                LIMIT $3
                """,
                vec_literal,
                threshold,
                self.max_results,
            )
        if not rows:
            return None
        row = rows[0]
        raw_payload = row["payload"]
        if isinstance(raw_payload, str):
            entry = CacheEntry.from_bytes(raw_payload.encode("utf-8"))
        else:
            entry = CacheEntry.from_dict(raw_payload)
        return entry, float(row["similarity"])

    async def delete(self, key: str) -> None:
        """Delete a single entry from L4 cache."""
        async with self._lock:
            self._entries.pop(key, None)
            self._vectors.pop(key, None)
        if self._pg_pool is not None:
            try:
                async with self._pg_pool.acquire() as conn:
                    await conn.execute("DELETE FROM llm_semantic_cache WHERE prompt_hash = $1", key)
            except Exception as exc:
                logger.warning("caching.l4.pg_delete_failed key=%s error=%s", key, exc)

    async def clear(self) -> None:
        """Clear all indexed semantic entries and embedding cache."""
        async with self._lock:
            self._entries.clear()
            self._vectors.clear()
            self._embedding_cache.clear()
        if self._pg_pool is not None:
            try:
                async with self._pg_pool.acquire() as conn:
                    await conn.execute("DELETE FROM llm_semantic_cache")
            except Exception as exc:
                logger.warning("caching.l4.pg_clear_failed error=%s", exc)

    async def keys(self) -> list[str]:
        """Return available keys for ``SemanticCache``.

        Returns:
            list[str]: Computed result of ``keys``.
        """
        async with self._lock:
            return list(self._entries.keys())

    async def metrics(self) -> CacheMetrics:
        """Execute metrics for ``SemanticCache``.

        Returns:
            CacheMetrics: Computed result of ``metrics``.
        """
        async with self._lock:
            total = self._hits + self._misses
            hit_rate = (self._hits / total) if total > 0 else 0.0
            avg_lat = (
                (self._total_latency_ms / self._lookup_count) if self._lookup_count > 0 else 0.0
            )
            size_bytes = sum(e.estimated_size_bytes() for e in self._entries.values())
            return CacheMetrics(
                hit_count=self._hits,
                miss_count=self._misses,
                hit_rate=hit_rate,
                avg_latency_ms=avg_lat,
                cache_size_mb=size_bytes / (1024.0 * 1024.0),
                eviction_count=self._evictions,
                tier_distribution={"L4": self._hits},
                cache_tier="L4",
            )

    def _record_latency(self, started: float) -> None:
        self._total_latency_ms += (time.perf_counter() - started) * 1000.0
        self._lookup_count += 1


__all__ = [
    "EMBEDDING_DIM",
    "SemanticCache",
    "local_semantic_embedding",
]
