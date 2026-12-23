"""Budget-enforced agent memory manager with LRU cache and pruning strategies (W4-03 / ADR-008)."""

from __future__ import annotations

import inspect
import logging
import math
import re
import time
from abc import ABC, abstractmethod
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

_WORD_RE = re.compile(r"[a-zA-Z0-9_]{2,}")
_STOPWORDS: frozenset[str] = frozenset(
    {
        "the",
        "and",
        "for",
        "that",
        "with",
        "this",
        "from",
        "are",
        "was",
        "were",
        "have",
        "has",
        "had",
        "not",
        "but",
        "you",
        "your",
        "about",
        "into",
        "over",
        "after",
        "what",
        "when",
        "where",
        "how",
    }
)
_ROLE_IMPORTANCE: dict[str, float] = {
    "system": 1.0,
    "user": 0.85,
    "assistant": 0.60,
    "tool": 0.40,
}
_IMPORTANCE_LABELS: dict[str, float] = {
    "critical": 1.0,
    "high": 0.95,
    "medium": 0.60,
    "normal": 0.55,
    "low": 0.15,
}

TokenizerFn = Callable[[str], int]
SummarizerFn = Callable[[str], Any]


class MemoryBudgetExceededError(Exception):
    """Raised when memory cannot be reduced within the configured token budget."""


def simple_tokenizer(text: str) -> int:
    """Fast offline token estimator (~4 characters per token, zero external I/O)."""
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 4))


_tiktoken_encoder: Any = None
_tiktoken_checked = False


def tiktoken_tokenizer(text: str) -> int:
    """Count tokens using ``tiktoken`` ``cl100k_base`` when cached locally, else estimate."""
    global _tiktoken_encoder, _tiktoken_checked
    if not text:
        return 0
    if not _tiktoken_checked:
        _tiktoken_checked = True
        try:
            import os

            # Only invoke tiktoken when a local cache exists or caller explicitly opted in,
            # preventing slow blocking network downloads inside offline/air-gapped environments.
            if os.getenv("TIKTOKEN_CACHE_DIR") or os.getenv("PVS_ALLOW_TIKTOKEN_DOWNLOAD") == "1":
                import tiktoken

                _tiktoken_encoder = tiktoken.get_encoding("cl100k_base")
        except Exception as exc:
            logger.debug("memory.tiktoken_fallback error=%s", exc)
            _tiktoken_encoder = None
    if _tiktoken_encoder is not None:
        return len(_tiktoken_encoder.encode(text))
    return simple_tokenizer(text)


def get_tokenizer(name: str = "simple_char_estimate") -> TokenizerFn:
    """Resolve a configured tokenizer identifier to a callable."""
    cleaned = name.strip().lower()
    if cleaned == "tiktoken":
        return tiktoken_tokenizer
    if cleaned in {"simple", "simple_char_estimate"}:
        return simple_tokenizer
    raise ValueError(f"Unsupported tokenizer: {name!r}")


def _keywords(text: str) -> set[str]:
    return {tok for tok in _WORD_RE.findall(text.lower()) if tok not in _STOPWORDS}


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b, strict=True))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _resolve_importance(role: str, metadata: Mapping[str, Any]) -> float:
    base = _ROLE_IMPORTANCE.get(role.lower(), 0.5)
    raw = metadata.get("importance")
    if isinstance(raw, (int, float)):
        return max(0.0, min(1.0, float(raw)))
    if isinstance(raw, str):
        mapped = _IMPORTANCE_LABELS.get(raw.strip().lower())
        if mapped is not None:
            return mapped
    return base


@dataclass(slots=True)
class MemoryBudget:
    """Maximum token allowances across system, working, and semantic memory tiers."""

    max_working_tokens: int = 4000
    max_semantic_tokens: int = 2000
    max_system_tokens: int = 2000
    total_max_tokens: int = 8000
    max_working_messages: int = 20

    def __post_init__(self) -> None:
        if self.max_working_tokens <= 0:
            raise ValueError("max_working_tokens must be > 0")
        if self.max_semantic_tokens < 0:
            raise ValueError("max_semantic_tokens must be >= 0")
        if self.max_system_tokens < 0:
            raise ValueError("max_system_tokens must be >= 0")
        if self.total_max_tokens <= 0:
            raise ValueError("total_max_tokens must be > 0")
        if self.max_working_messages < 1:
            raise ValueError("max_working_messages must be >= 1")


@dataclass(slots=True)
class MemoryStats:
    """Point-in-time snapshot of token allocation and pruning telemetry."""

    working_tokens: int
    semantic_tokens: int
    system_tokens: int
    total_tokens: int
    utilization: float
    prune_count: int
    working_messages: int = 0
    semantic_entries: int = 0
    system_messages: int = 0
    total_tokens_added: int = 0
    tokens_pruned: int = 0

    @property
    def context_reduction_ratio(self) -> float:
        """Fraction of total ingested tokens trimmed by pruning/LRU eviction."""
        if self.total_tokens_added <= 0:
            return 0.0
        return max(0.0, min(1.0, 1.0 - (self.total_tokens / self.total_tokens_added)))


@dataclass(slots=True)
class MemoryEntry:
    """Single message stored inside system or working memory."""

    entry_id: str
    role: str
    content: str
    tokens: int
    timestamp: float
    sequence: int
    metadata: dict[str, Any] = field(default_factory=dict)
    importance: float = 0.5

    def to_message_dict(self) -> dict[str, Any]:
        """Execute to message dict for ``MemoryEntry``.

        Returns:
            dict[str, Any]: Computed result of ``to_message_dict``.
        """
        return {
            "role": self.role,
            "content": self.content,
            "metadata": dict(self.metadata),
            "tokens": self.tokens,
        }

    def to_state(self) -> dict[str, Any]:
        """Execute to state for ``MemoryEntry``.

        Returns:
            dict[str, Any]: Computed result of ``to_state``.
        """
        return {
            "entry_id": self.entry_id,
            "role": self.role,
            "content": self.content,
            "tokens": self.tokens,
            "timestamp": self.timestamp,
            "sequence": self.sequence,
            "metadata": dict(self.metadata),
            "importance": self.importance,
        }

    @classmethod
    def from_state(cls, raw: Mapping[str, Any]) -> MemoryEntry:
        """Execute from state for ``MemoryEntry``.

        Args:
            raw: Input value for raw.

        Returns:
            MemoryEntry: Computed result of ``from_state``.
        """
        return cls(
            entry_id=str(raw["entry_id"]),
            role=str(raw["role"]),
            content=str(raw["content"]),
            tokens=int(raw["tokens"]),
            timestamp=float(raw["timestamp"]),
            sequence=int(raw["sequence"]),
            metadata=dict(raw.get("metadata") or {}),
            importance=float(raw.get("importance", 0.5)),
        )


@dataclass(slots=True)
class SemanticRecord:
    """Long-term contextual snippet paired with an optional dense embedding vector."""

    record_id: str
    content: str
    embedding: list[float]
    tokens: int
    timestamp: float
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_state(self) -> dict[str, Any]:
        """Execute to state for ``SemanticRecord``.

        Returns:
            dict[str, Any]: Computed result of ``to_state``.
        """
        return {
            "record_id": self.record_id,
            "content": self.content,
            "embedding": list(self.embedding),
            "tokens": self.tokens,
            "timestamp": self.timestamp,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_state(cls, raw: Mapping[str, Any]) -> SemanticRecord:
        """Execute from state for ``SemanticRecord``.

        Args:
            raw: Input value for raw.

        Returns:
            SemanticRecord: Computed result of ``from_state``.
        """
        return cls(
            record_id=str(raw["record_id"]),
            content=str(raw["content"]),
            embedding=[float(x) for x in (raw.get("embedding") or ())],
            tokens=int(raw["tokens"]),
            timestamp=float(raw["timestamp"]),
            metadata=dict(raw.get("metadata") or {}),
        )


class PruningStrategy(ABC):
    """Scores working-memory entries for retention (higher score = keep longer)."""

    @abstractmethod
    def score_entry(
        self,
        entry: MemoryEntry,
        *,
        index: int,
        total: int,
        current_task: str,
    ) -> float:
        """Compute retention desirability score in ``[0.0, 1.0]``."""


class RecencyStrategy(PruningStrategy):
    """Prefers keeping the most recent messages in insertion/LRU order."""

    def score_entry(
        self,
        entry: MemoryEntry,
        *,
        index: int,
        total: int,
        current_task: str,
    ) -> float:
        """Execute score entry for ``RecencyStrategy``.

        Args:
            entry: Input value for entry.
            index: Input value for index.
            total: Input value for total.
            current_task: Input value for current task.

        Returns:
            float: Computed result of ``score_entry``.
        """
        if total <= 1:
            return 1.0
        return index / (total - 1)


class RelevanceStrategy(PruningStrategy):
    """Prefers entries sharing domain keywords with ``current_task``."""

    def score_entry(
        self,
        entry: MemoryEntry,
        *,
        index: int,
        total: int,
        current_task: str,
    ) -> float:
        """Execute score entry for ``RelevanceStrategy``.

        Args:
            entry: Input value for entry.
            index: Input value for index.
            total: Input value for total.
            current_task: Input value for current task.

        Returns:
            float: Computed result of ``score_entry``.
        """
        task_kw = _keywords(current_task)
        if not task_kw:
            # Blend slight importance bias with recency when no task query is set yet.
            recency = index / (total - 1) if total > 1 else 1.0
            return 0.7 * entry.importance + 0.3 * recency
        entry_kw = _keywords(entry.content)
        if not entry_kw:
            return 0.1 * entry.importance
        overlap = len(task_kw & entry_kw) / len(task_kw)
        return min(1.0, 0.75 * overlap + 0.25 * entry.importance)


class ImportanceStrategy(PruningStrategy):
    """Prefers higher-priority roles (system > user > assistant > tool) and metadata tags."""

    def score_entry(
        self,
        entry: MemoryEntry,
        *,
        index: int,
        total: int,
        current_task: str,
    ) -> float:
        """Execute score entry for ``ImportanceStrategy``.

        Args:
            entry: Input value for entry.
            index: Input value for index.
            total: Input value for total.
            current_task: Input value for current task.

        Returns:
            float: Computed result of ``score_entry``.
        """
        recency_tiebreak = (index / (total - 1)) * 0.05 if total > 1 else 0.0
        return min(1.0, entry.importance + recency_tiebreak)


class RelevanceAndRecencyStrategy(PruningStrategy):
    """Weighted combination of task relevance, recency, and explicit importance."""

    def __init__(
        self,
        *,
        relevance_weight: float = 0.50,
        recency_weight: float = 0.35,
        importance_weight: float = 0.15,
    ) -> None:
        total_w = relevance_weight + recency_weight + importance_weight
        if total_w <= 0:
            raise ValueError("Strategy weights must sum to > 0")
        self.relevance_weight = relevance_weight / total_w
        self.recency_weight = recency_weight / total_w
        self.importance_weight = importance_weight / total_w
        self._rel = RelevanceStrategy()
        self._rec = RecencyStrategy()

    def score_entry(
        self,
        entry: MemoryEntry,
        *,
        index: int,
        total: int,
        current_task: str,
    ) -> float:
        """Execute score entry for ``RelevanceAndRecencyStrategy``.

        Args:
            entry: Input value for entry.
            index: Input value for index.
            total: Input value for total.
            current_task: Input value for current task.

        Returns:
            float: Computed result of ``score_entry``.
        """
        rel = self._rel.score_entry(entry, index=index, total=total, current_task=current_task)
        rec = self._rec.score_entry(entry, index=index, total=total, current_task=current_task)
        return (
            self.relevance_weight * rel
            + self.recency_weight * rec
            + self.importance_weight * entry.importance
        )


def build_pruning_strategy(name: str) -> PruningStrategy:
    """Instantiate a built-in pruning strategy from its YAML configuration name."""
    cleaned = name.strip().lower()
    mapping: dict[str, Callable[[], PruningStrategy]] = {
        "recency": RecencyStrategy,
        "relevance": RelevanceStrategy,
        "importance": ImportanceStrategy,
        "relevance_and_recency": RelevanceAndRecencyStrategy,
    }
    factory = mapping.get(cleaned)
    if factory is None:
        raise ValueError(f"Unsupported pruning strategy: {name!r}")
    return factory()


class MemoryManager:
    """Manages system, LRU working, and semantic memory under strict token budgets."""

    def __init__(
        self,
        budget: MemoryBudget | None = None,
        pruning_strategy: PruningStrategy | None = None,
        tokenizer: TokenizerFn | None = None,
        *,
        prune_threshold: float = 0.9,
        summarization_enabled: bool = False,
        summarizer: SummarizerFn | None = None,
        current_task: str = "",
    ) -> None:
        if not 0.1 <= prune_threshold <= 1.0:
            raise ValueError("prune_threshold must be between 0.1 and 1.0")
        self.budget = budget or MemoryBudget()
        self.pruning_strategy = pruning_strategy or RelevanceAndRecencyStrategy()
        self.tokenizer = tokenizer or simple_tokenizer
        self.prune_threshold = float(prune_threshold)
        self.summarization_enabled = summarization_enabled
        self.summarizer = summarizer
        self.current_task = current_task

        self._system: list[MemoryEntry] = []
        self._working: OrderedDict[str, MemoryEntry] = OrderedDict()
        self._semantic: list[SemanticRecord] = []
        self._sequence = 0
        self._prune_count = 0
        self._total_tokens_added = 0
        self._tokens_pruned = 0

    def _effective_working_cap(self) -> int:
        used_other = self._system_tokens() + self._semantic_tokens()
        remaining_total = max(0, self.budget.total_max_tokens - used_other)
        return min(self.budget.max_working_tokens, remaining_total)

    def _system_tokens(self) -> int:
        return sum(e.tokens for e in self._system)

    def _working_tokens(self) -> int:
        return sum(e.tokens for e in self._working.values())

    def _semantic_tokens(self) -> int:
        return sum(r.tokens for r in self._semantic)

    def _truncate_to_tokens(self, text: str, max_tokens: int) -> tuple[str, int]:
        if max_tokens <= 0 or not text:
            return "", 0
        tok = self.tokenizer(text)
        if tok <= max_tokens:
            return text, tok
        approx_chars = max(1, max_tokens * 4)
        clipped = text[:approx_chars]
        while clipped and self.tokenizer(clipped) > max_tokens:
            clipped = clipped[: max(0, int(len(clipped) * 0.85) - 1)]
        return clipped, self.tokenizer(clipped)

    async def add_message(
        self,
        role: str,
        content: str,
        metadata: Mapping[str, Any] | None = None,
        *,
        current_task: str | None = None,
    ) -> None:
        """Append a message to system or LRU working memory and prune above threshold."""
        if current_task is not None:
            self.current_task = current_task
        meta = dict(metadata or {})
        raw_tokens = self.tokenizer(content)
        self._total_tokens_added += raw_tokens
        self._sequence += 1
        seq = self._sequence
        entry_id = f"m_{seq}"
        importance = _resolve_importance(role, meta)

        if role.strip().lower() == "system":
            cap = min(self.budget.max_system_tokens, self.budget.total_max_tokens)
            stored_text, stored_tokens = self._truncate_to_tokens(content, cap)
            self._tokens_pruned += max(0, raw_tokens - stored_tokens)
            self._system.append(
                MemoryEntry(
                    entry_id=entry_id,
                    role="system",
                    content=stored_text,
                    tokens=stored_tokens,
                    timestamp=time.time(),
                    sequence=seq,
                    metadata=meta,
                    importance=importance,
                )
            )
            while self._system_tokens() > cap and len(self._system) > 1:
                evicted = self._system.pop(0)
                self._tokens_pruned += evicted.tokens
                self._prune_count += 1
        else:
            working_cap = self._effective_working_cap()
            if working_cap <= 0:
                raise MemoryBudgetExceededError(
                    "No remaining working-memory token budget available after system/semantic use."
                )
            stored_text, stored_tokens = self._truncate_to_tokens(content, working_cap)
            if stored_tokens < raw_tokens:
                self._tokens_pruned += raw_tokens - stored_tokens
                self._prune_count += 1
                meta.setdefault("truncated", True)
            self._working[entry_id] = MemoryEntry(
                entry_id=entry_id,
                role=role,
                content=stored_text,
                tokens=stored_tokens,
                timestamp=time.time(),
                sequence=seq,
                metadata=meta,
                importance=importance,
            )
            self._working.move_to_end(entry_id)

        working_cap_now = max(1, self._effective_working_cap())
        needs_prune = (
            len(self._working) > self.budget.max_working_messages
            or (self._working_tokens() / working_cap_now) >= self.prune_threshold
            or self.compute_budget_utilization() >= self.prune_threshold
        )
        if needs_prune:
            await self.prune()

    async def add_to_semantic(
        self,
        content: str,
        embedding: list[float],
        metadata: Mapping[str, Any] | None = None,
    ) -> None:
        """Store a contextual item in semantic memory while enforcing its token cap."""
        cap = min(self.budget.max_semantic_tokens, self.budget.total_max_tokens)
        if cap <= 0:
            return
        raw_tokens = self.tokenizer(content)
        self._total_tokens_added += raw_tokens
        stored_text, stored_tokens = self._truncate_to_tokens(content, cap)
        self._tokens_pruned += max(0, raw_tokens - stored_tokens)
        self._sequence += 1
        self._semantic.append(
            SemanticRecord(
                record_id=f"s_{self._sequence}",
                content=stored_text,
                embedding=[float(x) for x in embedding],
                tokens=stored_tokens,
                timestamp=time.time(),
                metadata=dict(metadata or {}),
            )
        )
        while self._semantic_tokens() > cap and self._semantic:
            evicted = self._semantic.pop(0)
            self._tokens_pruned += evicted.tokens
            self._prune_count += 1
        if self.compute_budget_utilization() > 1.0:
            await self.prune()

    async def get_context(
        self,
        task: str,
        *,
        query_embedding: list[float] | None = None,
        top_k_semantic: int = 5,
    ) -> dict[str, Any]:
        """Return bounded working, system, and top-ranked semantic context for ``task``."""
        self.current_task = task
        working_msgs = [entry.to_message_dict() for entry in self._working.values()]
        system_msgs = [entry.to_message_dict() for entry in self._system]

        task_kw = _keywords(task)
        scored_semantic: list[tuple[float, SemanticRecord]] = []
        for rec in self._semantic:
            if query_embedding is not None and rec.embedding:
                sim = _cosine_similarity(query_embedding, rec.embedding)
            elif task_kw:
                rec_kw = _keywords(rec.content)
                sim = len(task_kw & rec_kw) / len(task_kw) if rec_kw else 0.0
            else:
                sim = rec.timestamp / 1e12
            scored_semantic.append((sim, rec))
        scored_semantic.sort(key=lambda pair: pair[0], reverse=True)
        semantic_msgs = [
            {
                "content": rec.content,
                "score": round(score, 4),
                "metadata": dict(rec.metadata),
                "tokens": rec.tokens,
            }
            for score, rec in scored_semantic[: max(0, top_k_semantic)]
        ]
        return {
            "system_memory": system_msgs,
            "working_memory": working_msgs,
            "semantic_memory": semantic_msgs,
            "stats": self.get_stats(),
        }

    def _evict_working_for_token_budget(
        self, working_cap: int, task_ref: str
    ) -> list[MemoryEntry]:
        removed: list[MemoryEntry] = []
        target_tokens = working_cap
        if working_cap > 0 and self._working_tokens() >= math.ceil(
            working_cap * self.prune_threshold
        ):
            target_tokens = max(1, int(working_cap * min(self.prune_threshold, 0.85)))

        while len(self._working) > 1 and (
            self._working_tokens() > target_tokens or self.compute_budget_utilization() > 1.0
        ):
            entries = list(self._working.values())
            total = len(entries)
            # Protect the newest item only while older candidates exist.
            victim = min(
                enumerate(entries[:-1]),
                key=lambda pair: (
                    self.pruning_strategy.score_entry(
                        pair[1], index=pair[0], total=total, current_task=task_ref
                    ),
                    pair[1].sequence,
                ),
            )[1]
            self._working.pop(victim.entry_id, None)
            removed.append(victim)
            self._tokens_pruned += victim.tokens
        return removed

    def _truncate_residual_working_entry(self, working_cap: int) -> None:
        if len(self._working) != 1:
            return
        if not (self._working_tokens() > working_cap or self.compute_budget_utilization() > 1.0):
            return
        only_key = next(iter(self._working))
        only = self._working[only_key]
        clipped, new_tok = self._truncate_to_tokens(only.content, max(0, working_cap))
        self._tokens_pruned += max(0, only.tokens - new_tok)
        only.content = clipped
        only.tokens = new_tok
        only.metadata["truncated"] = True
        self._prune_count += 1

    async def _maybe_append_pruned_summary(
        self, removed_entries: list[MemoryEntry], working_cap: int
    ) -> None:
        if not (self.summarization_enabled and working_cap > 20):
            return
        if (
            len(self._working) >= self.budget.max_working_messages
            and self.budget.max_working_messages >= 2
        ):
            _extra_k, extra_old = self._working.popitem(last=False)
            removed_entries.append(extra_old)
            self._tokens_pruned += extra_old.tokens
            self._prune_count += 1
        spare = working_cap - self._working_tokens()
        if not (spare >= 12 and len(self._working) < self.budget.max_working_messages):
            return
        msg_dicts = [e.to_message_dict() for e in removed_entries]
        try:
            summary = await self.summarize_old_context(msg_dicts)
        except Exception as exc:
            logger.warning("memory.summarization_fallback error=%s", exc)
            summary = self._extractive_summary(msg_dicts)
        clipped_sum, sum_tokens = self._truncate_to_tokens(summary, spare)
        if clipped_sum and sum_tokens <= spare:
            self._sequence += 1
            sum_id = f"sum_{self._sequence}"
            self._working[sum_id] = MemoryEntry(
                entry_id=sum_id,
                role="assistant",
                content=clipped_sum,
                tokens=sum_tokens,
                timestamp=time.time(),
                sequence=self._sequence,
                metadata={"summary": True, "summarized_count": len(removed_entries)},
                importance=0.75,
            )
            self._working.move_to_end(sum_id, last=False)

    def _evict_semantic_overflow(self, removed_entries: list[MemoryEntry]) -> None:
        while self._semantic and self.compute_budget_utilization() > 1.0:
            evicted_sem = self._semantic.pop(0)
            self._tokens_pruned += evicted_sem.tokens
            self._prune_count += 1
            removed_entries.append(
                MemoryEntry(
                    entry_id=evicted_sem.record_id,
                    role="semantic",
                    content=evicted_sem.content,
                    tokens=evicted_sem.tokens,
                    timestamp=evicted_sem.timestamp,
                    sequence=0,
                )
            )

    async def prune(self, current_task: str | None = None) -> int:
        """Evict lowest-scoring working entries (with optional summary) to fit budgets."""
        task_ref = self.current_task if current_task is None else current_task
        removed_entries: list[MemoryEntry] = []

        # 1. Enforce LRU message-count bound first.
        while len(self._working) > self.budget.max_working_messages:
            _key, oldest = self._working.popitem(last=False)
            removed_entries.append(oldest)
            self._tokens_pruned += oldest.tokens

        # 2. Enforce working and total token ceilings using configured pruning strategy.
        working_cap = self._effective_working_cap()
        removed_entries.extend(self._evict_working_for_token_budget(working_cap, task_ref))

        # If a single residual working message still overflows, truncate in place.
        self._truncate_residual_working_entry(working_cap)

        if removed_entries:
            self._prune_count += len(removed_entries)
            await self._maybe_append_pruned_summary(removed_entries, working_cap)

        self._evict_semantic_overflow(removed_entries)
        return len(removed_entries)

    def truncate_fallback(self) -> int:
        """Deterministic FIFO truncation used for graceful degradation on strategy failure."""
        removed = 0
        cap = self._effective_working_cap()
        while len(self._working) > 1 and (
            len(self._working) > self.budget.max_working_messages or self._working_tokens() > cap
        ):
            _k, evicted = self._working.popitem(last=False)
            self._tokens_pruned += evicted.tokens
            removed += 1
        self._prune_count += removed
        return removed

    def compute_budget_utilization(self) -> float:
        """Return total token utilization normalized to ``total_max_tokens``."""
        total = self._system_tokens() + self._working_tokens() + self._semantic_tokens()
        return total / self.budget.total_max_tokens

    def get_stats(self) -> MemoryStats:
        """Return a snapshot of current memory consumption and cumulative pruning counts."""
        sys_t = self._system_tokens()
        wrk_t = self._working_tokens()
        sem_t = self._semantic_tokens()
        tot_t = sys_t + wrk_t + sem_t
        return MemoryStats(
            working_tokens=wrk_t,
            semantic_tokens=sem_t,
            system_tokens=sys_t,
            total_tokens=tot_t,
            utilization=round(tot_t / self.budget.total_max_tokens, 4),
            prune_count=self._prune_count,
            working_messages=len(self._working),
            semantic_entries=len(self._semantic),
            system_messages=len(self._system),
            total_tokens_added=self._total_tokens_added,
            tokens_pruned=self._tokens_pruned,
        )

    @staticmethod
    def _extractive_summary(messages: list[dict[str, Any]]) -> str:
        if not messages:
            return ""
        snippets = []
        for msg in messages[:6]:
            role = str(msg.get("role", "msg"))
            content = " ".join(str(msg.get("content", "")).split())
            if content:
                snippets.append(f"{role}: {content[:60]}")
        extra = f" (+{len(messages) - 6} more)" if len(messages) > 6 else ""
        return "Earlier context summary — " + "; ".join(snippets) + extra

    async def summarize_old_context(self, messages: list[dict[str, Any]]) -> str:
        """Summarize pruned messages via injected ``summarizer`` or deterministic extraction."""
        if not messages:
            return ""
        if self.summarizer is not None:
            rendered = "\n".join(
                f"{m.get('role', 'user')}: {m.get('content', '')}" for m in messages
            )
            prompt = f"Summarize these earlier conversation turns concisely:\n{rendered}"
            try:
                out = self.summarizer(prompt)
                if inspect.isawaitable(out):
                    out = await out
                cleaned = str(out).strip()
                if cleaned:
                    return cleaned
            except Exception as exc:
                logger.warning("memory.summarizer_failed error=%s", exc)
        return self._extractive_summary(messages)

    def to_state(self) -> dict[str, Any]:
        """Export memory contents into a checkpoint-serializable dictionary."""
        return {
            "current_task": self.current_task,
            "sequence": self._sequence,
            "prune_count": self._prune_count,
            "total_tokens_added": self._total_tokens_added,
            "tokens_pruned": self._tokens_pruned,
            "system": [e.to_state() for e in self._system],
            "working": [e.to_state() for e in self._working.values()],
            "semantic": [r.to_state() for r in self._semantic],
        }

    def load_state(self, state: Mapping[str, Any]) -> None:
        """Restore memory contents previously produced by :meth:`to_state`."""
        self.current_task = str(state.get("current_task", ""))
        self._sequence = int(state.get("sequence", 0))
        self._prune_count = int(state.get("prune_count", 0))
        self._total_tokens_added = int(state.get("total_tokens_added", 0))
        self._tokens_pruned = int(state.get("tokens_pruned", 0))
        self._system = [MemoryEntry.from_state(item) for item in (state.get("system") or ())]
        self._working = OrderedDict()
        for item in state.get("working") or ():
            entry = MemoryEntry.from_state(item)
            self._working[entry.entry_id] = entry
        self._semantic = [SemanticRecord.from_state(item) for item in (state.get("semantic") or ())]


__all__ = [
    "ImportanceStrategy",
    "MemoryBudget",
    "MemoryBudgetExceededError",
    "MemoryEntry",
    "MemoryManager",
    "MemoryStats",
    "PruningStrategy",
    "RecencyStrategy",
    "RelevanceAndRecencyStrategy",
    "RelevanceStrategy",
    "SemanticRecord",
    "SummarizerFn",
    "TokenizerFn",
    "build_pruning_strategy",
    "get_tokenizer",
    "simple_tokenizer",
    "tiktoken_tokenizer",
]
