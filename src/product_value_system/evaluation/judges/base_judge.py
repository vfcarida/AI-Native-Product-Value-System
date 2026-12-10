"""
Abstract base judge contract and shared lexical/signal helpers for trajectory judges (W4-01).
"""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep

_TOKEN_RE = re.compile(r"[a-z0-9]+")

STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "has",
        "have",
        "i",
        "in",
        "is",
        "it",
        "its",
        "my",
        "of",
        "on",
        "or",
        "our",
        "that",
        "the",
        "their",
        "this",
        "to",
        "was",
        "we",
        "were",
        "with",
        "you",
        "your",
    }
)

ERROR_MARKERS: tuple[str, ...] = (
    "error",
    "exception",
    "traceback",
    "failed",
    "failure",
    "timeout",
    "timed out",
    "rate limit",
    "429",
    "500",
    "502",
    "503",
    "504",
    "connection refused",
    "not found",
    "permission denied",
    "unauthorized",
    "invalid",
    "denied",
)

READ_ACTION_PREFIXES: tuple[str, ...] = (
    "search",
    "find",
    "fetch",
    "get",
    "read",
    "query",
    "lookup",
    "list",
    "load",
    "retrieve",
    "inspect",
)


def tokenize(text: str, *, remove_stopwords: bool = True) -> set[str]:
    """Extract lowercase alphanumeric tokens from ``text``."""
    tokens = {tok for tok in _TOKEN_RE.findall(text.lower()) if len(tok) >= 2}
    if remove_stopwords:
        return tokens - STOPWORDS
    return tokens


def jaccard_similarity(left: set[str], right: set[str]) -> float:
    """Compute Jaccard set overlap in ``[0.0, 1.0]``."""
    if not left or not right:
        return 0.0
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def stringify_value(value: Any, *, max_chars: int = 500) -> str:
    """Safely render arbitrary structured step fields to compact text."""
    if value is None:
        return ""
    if isinstance(value, str):
        text = value
    else:
        text = json.dumps(value, sort_keys=True, default=str)
    return text[:max_chars]


def step_text(step: TrajectoryStep) -> str:
    """Combine a step's textual fields for lexical continuity matching."""
    return " ".join(
        part
        for part in (
            step.observation,
            step.thought,
            step.action.replace("_", " "),
            stringify_value(step.action_input),
            stringify_value(step.result),
        )
        if part
    )


def has_error_signal(step: TrajectoryStep) -> bool:
    """Return ``True`` when ``step.error`` is set or result/observation signals failure."""
    if step.error is not None and step.error.strip():
        return True
    result_str = stringify_value(step.result).lower()
    if any(marker in result_str for marker in ERROR_MARKERS):
        return True
    if isinstance(step.result, dict):
        if step.result.get("ok") is False or step.result.get("success") is False:
            return True
        if step.result.get("error"):
            return True
    return False


def is_read_action(action: str) -> bool:
    """Return ``True`` for information-retrieval actions vulnerable to redundant lookups."""
    normalized = action.strip().lower()
    return normalized.startswith(READ_ACTION_PREFIXES)


def clamp(value: float, low: float, high: float) -> float:
    """Clamp numeric ``value`` inside inclusive bounds ``[low, high]``."""
    return max(low, min(high, value))


def quote_excerpt(text: str, *, step_number: int, max_chars: int = 120) -> str:
    """Format a compact quoted citation referencing ``step_number``."""
    cleaned = " ".join(text.strip().split())
    if len(cleaned) > max_chars:
        cleaned = cleaned[: max_chars - 3].rstrip() + "..."
    return f'Step {step_number}: "{cleaned}"'


@dataclass
class JudgeResult:
    """Structured rubric verdict returned by a trajectory ``BaseJudge``."""

    score: float
    confidence: float
    explanation: str
    evidence: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    max_score: float = 5.0
    error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def normalized_score(self) -> float:
        """Project ``score`` onto the canonical ``[0.0, 100.0]`` reporting scale."""
        if self.max_score <= 0:
            return 0.0
        effective_max = (
            100.0 if self.score > self.max_score and self.max_score <= 5.0 else self.max_score
        )
        return round(clamp((self.score / effective_max) * 100.0, 0.0, 100.0), 2)

    def to_dict(self) -> dict[str, Any]:
        """Serialize verdict to a JSON-compatible dictionary."""
        payload: dict[str, Any] = {
            "score": round(float(self.score), 3),
            "max_score": self.max_score,
            "normalized_score": self.normalized_score,
            "confidence": round(clamp(float(self.confidence), 0.0, 1.0), 3),
            "explanation": self.explanation,
            "evidence": list(self.evidence),
            "issues": list(self.issues),
        }
        if self.error is not None:
            payload["error"] = self.error
        if self.metadata:
            payload["metadata"] = dict(self.metadata)
        return payload


class BaseJudge(ABC):
    """Abstract base class for pluggable W4-01 trajectory evaluation judges."""

    @property
    def scale_max(self) -> float:
        """Upper bound of the judge's native score scale (default: 5.0)."""
        return 5.0

    @abstractmethod
    async def judge(self, trajectory: Trajectory) -> JudgeResult:
        """Evaluate ``trajectory`` and return a structured ``JudgeResult``."""

    @abstractmethod
    def name(self) -> str:
        """Return stable snake_case identifier used for weighting and reporting."""


__all__ = [
    "ERROR_MARKERS",
    "READ_ACTION_PREFIXES",
    "STOPWORDS",
    "BaseJudge",
    "JudgeResult",
    "clamp",
    "has_error_signal",
    "is_read_action",
    "jaccard_similarity",
    "quote_excerpt",
    "step_text",
    "stringify_value",
    "tokenize",
]
