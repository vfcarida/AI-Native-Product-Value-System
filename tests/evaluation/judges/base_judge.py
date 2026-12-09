"""Base judge contract, protocol, and shared result schema (W2-01)."""

from __future__ import annotations

import json
import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from product_value_system.adapters.model_adapter import Message, Role


@dataclass(frozen=True, slots=True)
class JudgeResult:
    """Structured evaluation outcome produced by a single judge."""

    judge_name: str
    passed: bool
    score: float  # 0.0 to 1.0
    explanation: str
    latency_ms: float
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize result to a JSON-compatible dictionary."""
        return {
            "judge_name": self.judge_name,
            "passed": self.passed,
            "score": round(self.score, 6),
            "explanation": self.explanation,
            "latency_ms": round(self.latency_ms, 4),
            "details": self.details,
        }


@runtime_checkable
class IJudge(Protocol):
    """Hexagonal port abstracting deterministic and LLM-based evaluation judges."""

    name: str

    async def evaluate(
        self,
        input: dict[str, Any],
        expected_output: dict[str, Any],
        actual_output: dict[str, Any],
    ) -> JudgeResult:
        """Evaluate one golden sample's actual output against expected ground truth."""
        ...


def clamp_score(value: float) -> float:
    """Clamp a floating-point score strictly to ``[0.0, 1.0]``."""
    return max(0.0, min(1.0, float(value)))


def normalize_text(text: str) -> str:
    """Lowercase, strip punctuation noise, and collapse internal whitespace."""
    lowered = text.lower().strip()
    cleaned = re.sub(r"[^a-z0-9\s%./+-]", " ", lowered)
    return re.sub(r"\s+", " ", cleaned).strip()


_STOPWORDS: frozenset[str] = frozenset({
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
    "in",
    "is",
    "it",
    "its",
    "of",
    "on",
    "or",
    "that",
    "the",
    "this",
    "to",
    "was",
    "were",
    "will",
    "with",
    "vs",
    "versus",
    "should",
    "would",
    "what",
    "which",
    "we",
    "our",
})


def tokenize_meaningful(text: str) -> list[str]:
    """Extract normalized non-stopword tokens for deterministic similarity scoring."""
    tokens = re.findall(r"[a-z0-9]+(?:\.[0-9]+)?", text.lower())
    return [tok for tok in tokens if tok not in _STOPWORDS and len(tok) > 1]


async def call_llm_adapter_text(adapter: Any, prompt: str) -> str:
    """Invoke any repository ``ModelAdapter`` or duck-typed LLM client returning text.

    Supports ``.generate(prompt)``, ``.invoke([Message(...)])``, and
    ``.chat([{"role": "user", "content": prompt}])``.
    """
    if hasattr(adapter, "generate"):
        raw = await adapter.generate(prompt)
        return str(raw)
    if hasattr(adapter, "invoke"):
        response = await adapter.invoke(
            [Message(role=Role.USER, content=prompt)],
            temperature=0.0,
        )
        return str(getattr(response, "content", response))
    if hasattr(adapter, "chat"):
        raw = await adapter.chat(
            [{"role": "user", "content": prompt}],
            temperature=0.0,
        )
        return str(raw)
    raise TypeError(
        f"LLM adapter {type(adapter).__name__!r} must implement generate(), invoke(), or chat()"
    )


def parse_json_object(raw_text: str) -> dict[str, Any] | None:
    """Extract the first valid JSON object from raw LLM output (handles Markdown fences)."""
    candidate = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", candidate, flags=re.DOTALL)
    if fence_match:
        candidate = fence_match.group(1)
    else:
        brace_start = candidate.find("{")
        brace_end = candidate.rfind("}")
        if brace_start != -1 and brace_end > brace_start:
            candidate = candidate[brace_start : brace_end + 1]
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


class BaseJudge(ABC):
    """Abstract base class providing timing and standardized result construction."""

    name: str = "base"

    def __init__(self, pass_threshold: float = 0.70, llm_adapter: Any | None = None) -> None:
        if not 0.0 <= pass_threshold <= 1.0:
            raise ValueError("pass_threshold must be between 0.0 and 1.0")
        self.pass_threshold = pass_threshold
        self.llm_adapter = llm_adapter

    def _start_timer(self) -> float:
        return time.perf_counter()

    def _make_result(
        self,
        start_time: float,
        *,
        score: float,
        explanation: str,
        passed: bool | None = None,
        details: dict[str, Any] | None = None,
    ) -> JudgeResult:
        clamped = clamp_score(score)
        elapsed_ms = (time.perf_counter() - start_time) * 1000.0
        final_passed = clamped >= self.pass_threshold if passed is None else passed
        return JudgeResult(
            judge_name=self.name,
            passed=final_passed,
            score=clamped,
            explanation=explanation,
            latency_ms=elapsed_ms,
            details=details or {},
        )

    @abstractmethod
    async def evaluate(
        self,
        input: dict[str, Any],
        expected_output: dict[str, Any],
        actual_output: dict[str, Any],
    ) -> JudgeResult:
        """Evaluate a single sample."""
