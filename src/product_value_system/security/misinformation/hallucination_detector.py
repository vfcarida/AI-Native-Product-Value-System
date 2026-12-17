"""Hallucination detection and source-groundedness scoring (OWASP LLM09)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

_WORD_RE = re.compile(r"[a-zA-Z0-9]{3,}")
_NUMBER_RE = re.compile(r"\b\d+(?:\.\d+)?%?\b")
_FAKE_URL_RE = re.compile(
    r"https?://(?:example\.com|placeholder\.|fake\.|localhost|127\.0\.0\.1)",
    re.IGNORECASE,
)
_CONTRADICTION_PAIRS: tuple[tuple[str, str], ...] = (
    ("always", "never"),
    ("confirmed", "unconfirmed"),
    ("true", "maybe not"),
    ("impossible", "guaranteed"),
)
_VAGUE_ATTRIBUTION_RE = re.compile(
    r"\b(?:it is said|some say|this person|that thing|rumor has it|anonymous experts)\b",
    re.IGNORECASE,
)


@dataclass
class HallucinationReport:
    """Detailed hallucination risk analysis for generated LLM text."""

    is_hallucinated: bool
    hallucination_score: float  # 0-1 (higher = higher risk)
    groundedness_score: float  # 0-1 (higher = better grounded in sources)
    indicators: list[str] = field(default_factory=list)
    ungrounded_numbers: list[str] = field(default_factory=list)
    recommendation: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``HallucinationReport`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "is_hallucinated": self.is_hallucinated,
            "hallucination_score": round(self.hallucination_score, 4),
            "groundedness_score": round(self.groundedness_score, 4),
            "indicators": list(self.indicators),
            "ungrounded_numbers": list(self.ungrounded_numbers),
            "recommendation": self.recommendation,
        }


class HallucinationDetector:
    """
    Detect potential hallucinations in LLM responses using deterministic heuristics
    and optional source-chunk groundedness verification (OWASP LLM09).
    """

    def __init__(
        self,
        *,
        risk_threshold: float = 0.45,
        min_groundedness: float = 0.35,
    ) -> None:
        self.risk_threshold = max(0.0, min(1.0, float(risk_threshold)))
        self.min_groundedness = max(0.0, min(1.0, float(min_groundedness)))

    def detect(
        self,
        text: str,
        *,
        sources: Sequence[str] | None = None,
    ) -> HallucinationReport:
        """Analyze ``text`` for contradictions, fabricated references, and ungrounded claims."""
        cleaned = (text or "").strip()
        if not cleaned:
            return HallucinationReport(
                is_hallucinated=False,
                hallucination_score=0.0,
                groundedness_score=1.0,
                recommendation="APPROVE: Empty output",
            )

        lower = cleaned.lower()
        indicators: list[str] = []
        risk = 0.0

        # 1. Self-contradiction detection
        for a, b in _CONTRADICTION_PAIRS:
            if a in lower and b in lower:
                indicators.append(f"self_contradiction:{a}/{b}")
                risk += 0.30
                break

        # 2. Vague/unattributed claims
        vague_matches = _VAGUE_ATTRIBUTION_RE.findall(cleaned)
        if vague_matches:
            indicators.append("vague_attribution")
            risk += min(0.40, 0.20 * len(vague_matches))

        # 3. Placeholder / fabricated citation URLs
        if _FAKE_URL_RE.search(cleaned):
            indicators.append("fabricated_citation_url")
            risk += 0.35

        # 4. Source groundedness & numeric grounding when sources are supplied
        ungrounded_numbers: list[str] = []
        groundedness = 1.0
        if sources:
            corpus = " ".join(sources).lower()
            corpus_tokens = set(_WORD_RE.findall(corpus))
            text_tokens = set(_WORD_RE.findall(lower))
            if text_tokens:
                overlap = len(text_tokens & corpus_tokens) / len(text_tokens)
                groundedness = max(0.0, min(1.0, overlap))
                if groundedness < self.min_groundedness:
                    indicators.append("low_source_groundedness")
                    risk += 0.35

            corpus_nums = set(_NUMBER_RE.findall(corpus))
            text_nums = _NUMBER_RE.findall(cleaned)
            ungrounded_numbers = [n for n in text_nums if n not in corpus_nums]
            if ungrounded_numbers:
                indicators.append("ungrounded_numerical_claims")
                risk += min(0.35, 0.15 * len(ungrounded_numbers))

        score = min(1.0, risk)
        is_hallucinated = score >= self.risk_threshold
        recommendation = (
            f"REVIEW: Potential hallucination detected ({', '.join(indicators)})"
            if is_hallucinated
            else "APPROVE: No significant hallucination indicators detected"
        )
        return HallucinationReport(
            is_hallucinated=is_hallucinated,
            hallucination_score=round(score, 4),
            groundedness_score=round(groundedness, 4),
            indicators=indicators,
            ungrounded_numbers=ungrounded_numbers,
            recommendation=recommendation,
        )


__all__ = [
    "HallucinationDetector",
    "HallucinationReport",
]
