"""Data models, deterministic key hashing, compression framing, and base tier ABC (W6-03)."""

from __future__ import annotations

import gzip
import hashlib
import json
import re
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

_COMPRESS_MAGIC = b"PVZC"
_WHITESPACE_RE = re.compile(r"\s+")


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _compute_checksum(prompt_hash: str, response: str) -> str:
    h = hashlib.sha256()
    h.update(prompt_hash.encode("utf-8"))
    h.update(b":")
    h.update(response.encode("utf-8"))
    return h.hexdigest()[:16]


class CacheKey:
    """Deterministic SHA-256 cache key generator with prompt normalization."""

    @staticmethod
    def normalize_prompt(prompt: str) -> str:
        """Lowercase, trim, and collapse repeated whitespace for deterministic exact matching."""
        return _WHITESPACE_RE.sub(" ", prompt.strip().lower())

    @classmethod
    def generate(
        cls,
        prompt: str,
        *,
        normalize: bool = True,
        kwargs: Mapping[str, Any] | None = None,
    ) -> str:
        """Compute a deterministic SHA-256 hex key from prompt text and optional LLM kwargs."""
        base = cls.normalize_prompt(prompt) if normalize else prompt
        if kwargs:
            # Exclude cache-control flags from key generation
            clean_kwargs = {
                k: v for k, v in kwargs.items() if k not in {"bypass", "bypass_cache", "cache_ttl"}
            }
            if clean_kwargs:
                kw_blob = json.dumps(
                    clean_kwargs, sort_keys=True, default=str, separators=(",", ":")
                )
                payload = f"{base}\n__kwargs__:{kw_blob}"
            else:
                payload = base
        else:
            payload = base
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass
class CacheEntry:
    """Represents a cached LLM response across L1/L2/L3/L4 tiers with integrity checksum."""

    prompt_hash: str
    response: str
    tokens_input: int
    tokens_output: int
    ttl: int
    created_at: datetime
    last_accessed: datetime
    access_count: int
    cache_tier: str
    embedding: list[float] | None = None
    prompt: str = ""
    checksum: str = ""

    def __post_init__(self) -> None:
        self.created_at = _ensure_utc(self.created_at)
        self.last_accessed = _ensure_utc(self.last_accessed)
        if not self.checksum:
            self.checksum = _compute_checksum(self.prompt_hash, self.response)

    def is_expired(self, now: datetime | None = None) -> bool:
        """Return ``True`` when the entry has exceeded its TTL (``ttl <= 0`` never expires)."""
        if self.ttl <= 0:
            return False
        ref = _ensure_utc(now) if now is not None else datetime.now(UTC)
        return (ref - self.created_at).total_seconds() >= float(self.ttl)

    def remaining_ttl(self, now: datetime | None = None) -> int:
        """Return remaining TTL seconds (minimum 0)."""
        if self.ttl <= 0:
            return 0
        ref = _ensure_utc(now) if now is not None else datetime.now(UTC)
        elapsed = (ref - self.created_at).total_seconds()
        return max(0, int(self.ttl - elapsed))

    def verify_checksum(self) -> bool:
        """Verify entry integrity against storage corruption (NFR-2.4)."""
        return self.checksum == _compute_checksum(self.prompt_hash, self.response)

    def touch(self, tier: str | None = None) -> None:
        """Record a cache read hit, updating access timestamp, counter, and optional tier."""
        self.last_accessed = datetime.now(UTC)
        self.access_count += 1
        if tier is not None:
            self.cache_tier = tier

    def to_dict(self) -> dict[str, Any]:
        """Serialize entry to a JSON-compatible dictionary."""
        return {
            "prompt_hash": self.prompt_hash,
            "response": self.response,
            "tokens_input": int(self.tokens_input),
            "tokens_output": int(self.tokens_output),
            "ttl": int(self.ttl),
            "created_at": self.created_at.isoformat(),
            "last_accessed": self.last_accessed.isoformat(),
            "access_count": int(self.access_count),
            "cache_tier": self.cache_tier,
            "embedding": list(self.embedding) if self.embedding is not None else None,
            "prompt": self.prompt,
            "checksum": self.checksum,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> CacheEntry:
        """Deserialize and integrity-check a :class:`CacheEntry`."""
        entry = cls(
            prompt_hash=str(data["prompt_hash"]),
            response=str(data["response"]),
            tokens_input=int(data.get("tokens_input", 0)),
            tokens_output=int(data.get("tokens_output", 0)),
            ttl=int(data.get("ttl", 3600)),
            created_at=_ensure_utc(datetime.fromisoformat(str(data["created_at"]))),
            last_accessed=_ensure_utc(datetime.fromisoformat(str(data["last_accessed"]))),
            access_count=int(data.get("access_count", 0)),
            cache_tier=str(data.get("cache_tier", "L1")),
            embedding=(
                [float(x) for x in data["embedding"]] if data.get("embedding") is not None else None
            ),
            prompt=str(data.get("prompt", "")),
            checksum=str(data.get("checksum", "")),
        )
        if not entry.verify_checksum():
            raise ValueError(f"CacheEntry checksum mismatch for hash={entry.prompt_hash}")
        return entry

    def to_bytes(self, *, compress: bool = False, compression_level: int = 6) -> bytes:
        """Serialize to UTF-8 JSON bytes with optional ``PVZC`` gzip framing."""
        raw = json.dumps(self.to_dict(), separators=(",", ":")).encode("utf-8")
        if compress:
            return _COMPRESS_MAGIC + gzip.compress(raw, compresslevel=compression_level)
        return raw

    @classmethod
    def from_bytes(cls, payload: bytes) -> CacheEntry:
        """Deserialize a raw or ``PVZC``-compressed :class:`CacheEntry` payload."""
        raw = (
            gzip.decompress(payload[len(_COMPRESS_MAGIC) :])
            if payload.startswith(_COMPRESS_MAGIC)
            else payload
        )
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Serialized CacheEntry payload must be a JSON object")
        return cls.from_dict(data)

    def estimated_size_bytes(self) -> int:
        """Approximate in-memory footprint in bytes."""
        emb_bytes = len(self.embedding) * 8 if self.embedding is not None else 0
        return (
            len(self.response.encode("utf-8")) + len(self.prompt.encode("utf-8")) + emb_bytes + 256
        )


@dataclass
class CacheMetrics:
    """Aggregated or per-call caching telemetry across tiers."""

    hit_count: int = 0
    miss_count: int = 0
    hit_rate: float = 0.0
    avg_latency_ms: float = 0.0
    cache_size_mb: float = 0.0
    eviction_count: int = 0
    tier_distribution: dict[str, int] = field(default_factory=dict)
    cache_hit: bool = False
    cache_tier: str | None = None
    latency_ms: float = 0.0
    tokens_saved: int = 0
    cost_saved_usd: float = 0.0
    similarity_score: float | None = None

    @property
    def miss_rate(self) -> float:
        """Return the miss rate attribute for ``CacheMetrics``.

        Returns:
            float: Computed result of ``miss_rate``.
        """
        total = self.hit_count + self.miss_count
        return (self.miss_count / total) if total > 0 else 0.0

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``CacheMetrics`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "hit_count": self.hit_count,
            "miss_count": self.miss_count,
            "hit_rate": round(self.hit_rate, 6),
            "miss_rate": round(self.miss_rate, 6),
            "avg_latency_ms": round(self.avg_latency_ms, 4),
            "cache_size_mb": round(self.cache_size_mb, 6),
            "eviction_count": self.eviction_count,
            "tier_distribution": dict(self.tier_distribution),
            "cache_hit": self.cache_hit,
            "cache_tier": self.cache_tier,
            "latency_ms": round(self.latency_ms, 4),
            "tokens_saved": self.tokens_saved,
            "cost_saved_usd": round(self.cost_saved_usd, 6),
            "similarity_score": (
                round(self.similarity_score, 6) if self.similarity_score is not None else None
            ),
        }


class BaseCache(ABC):
    """Abstract async interface implemented by every W6-03 cache tier (L1/L2/L3/L4)."""

    tier_name: str = "BASE"

    @abstractmethod
    async def get(self, key: str) -> CacheEntry | None:
        """Retrieve entry from cache, or ``None`` on miss/expiry."""

    @abstractmethod
    async def set(self, key: str, entry: CacheEntry) -> None:
        """Store entry in cache."""

    @abstractmethod
    async def delete(self, key: str) -> None:
        """Remove entry from cache if present."""

    @abstractmethod
    async def clear(self) -> None:
        """Clear all entries in this cache tier."""

    @abstractmethod
    async def metrics(self) -> CacheMetrics:
        """Return current tier metrics."""

    async def keys(self) -> list[str]:
        """Optional enumeration of stored cache keys for pattern invalidation."""
        return []


__all__ = [
    "BaseCache",
    "CacheEntry",
    "CacheKey",
    "CacheMetrics",
]
