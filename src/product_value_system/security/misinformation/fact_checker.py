"""Fact-checking integration, source attribution, and misinformation guard (OWASP LLM09)."""

from __future__ import annotations

import inspect
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from product_value_system.security.misinformation.confidence_calibrator import (
    CalibrationResult,
    ConfidenceCalibrator,
)
from product_value_system.security.misinformation.hallucination_detector import (
    HallucinationDetector,
    HallucinationReport,
)

_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+|\n+")
_TOKEN_RE = re.compile(r"[a-zA-Z0-9]{3,}")
_STOPWORDS: frozenset[str] = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "are",
        "was",
        "were",
        "have",
        "has",
        "been",
        "into",
        "about",
        "their",
        "there",
        "which",
    }
)

ExternalVerifier = Callable[[str, Sequence[str]], Awaitable[Mapping[str, Any]] | Mapping[str, Any]]


@dataclass
class ClaimCheckResult:
    """Verification status and attribution for a single extracted factual claim."""

    claim: str
    status: str  # 'verified', 'unverified', 'contradicted'
    support_score: float
    attributed_sources: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``ClaimCheckResult`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "claim": self.claim,
            "status": self.status,
            "support_score": round(self.support_score, 4),
            "attributed_sources": list(self.attributed_sources),
        }


class FactCheckClient:
    """
    Offline-capable claim verification client with optional external API hook.

    Verifies claims against supplied source passages via content-token and numeric
    overlap ($0 deterministic offline path) or delegates to an injected external
    fact-checking API callable when configured.
    """

    def __init__(
        self,
        *,
        api_key: str | None = None,
        external_verifier: ExternalVerifier | None = None,
        support_threshold: float = 0.45,
    ) -> None:
        self.api_key = api_key
        self._external_verifier = external_verifier
        self.support_threshold = max(0.0, min(1.0, float(support_threshold)))

    @staticmethod
    def _content_tokens(text: str) -> set[str]:
        return {tok for tok in _TOKEN_RE.findall(text.lower()) if tok not in _STOPWORDS}

    async def verify(
        self,
        claim: str,
        sources: Sequence[str],
    ) -> dict[str, Any]:
        """Verify a single factual ``claim`` against ``sources``."""
        if self._external_verifier is not None:
            raw = self._external_verifier(claim, sources)
            data = await raw if inspect.isawaitable(raw) else raw
            return dict(data)

        claim_tokens = self._content_tokens(claim)
        if not claim_tokens or not sources:
            return ClaimCheckResult(
                claim=claim,
                status="unverified",
                support_score=0.0,
                attributed_sources=[],
            ).to_dict()

        best_score = 0.0
        matched_sources: list[str] = []
        for idx, src in enumerate(sources):
            src_tokens = self._content_tokens(src)
            if not src_tokens:
                continue
            overlap = len(claim_tokens & src_tokens) / len(claim_tokens)
            if overlap > best_score:
                best_score = overlap
            if overlap >= self.support_threshold:
                matched_sources.append(f"source[{idx}]")

        status = "verified" if best_score >= self.support_threshold else "unverified"
        return ClaimCheckResult(
            claim=claim,
            status=status,
            support_score=best_score,
            attributed_sources=matched_sources,
        ).to_dict()


class MisinformationGuard:
    """
    End-to-end OWASP LLM09 verification workflow combining claim extraction,
    fact verification with source attribution, confidence calibration, and
    hallucination detection.
    """

    def __init__(
        self,
        *,
        fact_check_api_key: str | None = None,
        fact_checker: FactCheckClient | None = None,
        calibrator: ConfidenceCalibrator | None = None,
        hallucination_detector: HallucinationDetector | None = None,
        confidence_threshold: float = 0.70,
    ) -> None:
        self.fact_checker = fact_checker or FactCheckClient(api_key=fact_check_api_key)
        self.calibrator = calibrator or ConfidenceCalibrator()
        self.hallucination_detector = hallucination_detector or HallucinationDetector()
        self.confidence_threshold = max(0.0, min(1.0, float(confidence_threshold)))

    @staticmethod
    def extract_claims(text: str) -> list[str]:
        """Split output into candidate factual sentences."""
        return [s.strip() for s in _SENTENCE_RE.split(text.strip()) if len(s.strip()) >= 8]

    async def verify_output(
        self,
        text: str,
        confidence: float,
        sources: Sequence[str] | None = None,
        *,
        metadata: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Run complete calibration, hallucination detection, and claim fact-checking."""
        src_list = list(sources or [])
        calibration: CalibrationResult = self.calibrator.calibrate(
            text, confidence, metadata=metadata
        )
        hallucination: HallucinationReport = self.hallucination_detector.detect(
            text, sources=src_list if src_list else None
        )

        claims = self.extract_claims(text)
        fact_checks: list[dict[str, Any]] = []
        if src_list and claims:
            for claim in claims:
                fact_checks.append(await self.fact_checker.verify(claim, src_list))

        claims_ok = (
            all(fc.get("status") == "verified" for fc in fact_checks) if fact_checks else True
        )
        is_verified = (
            claims_ok
            and not hallucination.is_hallucinated
            and calibration.calibrated_confidence >= self.confidence_threshold
        )

        return {
            "is_verified": is_verified,
            "original_confidence": calibration.original_confidence,
            "calibrated_confidence": calibration.calibrated_confidence,
            "calibration": calibration.to_dict(),
            "hallucination": hallucination.to_dict(),
            "fact_checks": fact_checks,
            "sources_checked": len(src_list),
            "recommendation": "approve" if is_verified else "review",
        }


__all__ = [
    "ClaimCheckResult",
    "ExternalVerifier",
    "FactCheckClient",
    "MisinformationGuard",
]
