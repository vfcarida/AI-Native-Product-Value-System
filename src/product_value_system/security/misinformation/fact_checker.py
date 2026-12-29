"""Fact-checking, live source grounding, anti-overclaim detection, and OWASP LLM09 guard.

Extends baseline token-overlap fact verification with EverydayBench's
(``arXiv:2611.25146v2``) four-class source-support taxonomy:
- ``matched``: cited source substantiates the atomic claim and its numeric/qualifier specifics
- ``partial_match`` (``overclaim``): source supports the core claim, but the output adds
  unsupported details, scope, precision, or certainty beyond what the page states
- ``not_matched`` with ``contradicts``: cited source states a different value/date/entity
- ``not_matched`` with ``not_on_page``: cited page lacks the claimed value (e.g. generic page)
- ``not_matched`` with ``no_source``: material claim omits any source citation
- ``source_access_blocked``: cited source is unreachable/paywalled (explicitly non-veto)
"""

from __future__ import annotations

import hashlib
import inspect
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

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
_NUMERIC_RE = re.compile(r"(?:[$€£R]\s*)?\b\d+(?:[.,]\d+)?%?\b")
_NEGATION_RE = re.compile(
    r"\b(no|not|never|none|without|prohibited|forbidden|disallowed|exempt|zero)\b",
    re.IGNORECASE,
)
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
        "also",
        "only",
        "more",
        "than",
        "over",
        "under",
        "each",
        "such",
        "using",
        "used",
    }
)

ExternalVerifier = Callable[[str, Sequence[str]], Awaitable[Mapping[str, Any]] | Mapping[str, Any]]
GroundingVerdict = Literal[
    "matched",
    "partial_match",
    "not_matched",
    "source_access_blocked",
    "unverified",
]
SourceDefectKind = Literal[
    "none",
    "overclaim",
    "not_on_page",
    "contradicts",
    "no_source",
    "blocked",
]

ORDINAL_GROUNDING_SCORE: dict[str, int] = {
    "not_matched": 0,
    "partial_match": 1,
    "matched": 2,
}


def _now_utc_iso() -> str:
    return datetime.now(UTC).isoformat()


def _normalize_number_token(raw: str) -> str:
    cleaned = re.sub(r"[^0-9.,%]", "", raw).replace(",", "")
    return cleaned.strip(".")


def _extract_numeric_tokens(text: str) -> list[str]:
    out: list[str] = []
    for match in _NUMERIC_RE.findall(text):
        norm = _normalize_number_token(match)
        if norm:
            out.append(norm)
    return out


def _extract_content_tokens(text: str) -> set[str]:
    return {tok for tok in _TOKEN_RE.findall(text.lower()) if tok not in _STOPWORDS}


@dataclass(frozen=True)
class SourceDocument:
    """Versioned evidence source retrieved at evaluation time (URL, repo doc, or policy)."""

    url: str
    content: str
    title: str = ""
    accessible: bool = True
    retrieved_at: str = field(default_factory=_now_utc_iso)
    status_code: int = 200

    @property
    def content_sha256(self) -> str:
        """Compute deterministic SHA-256 digest of the retrieved source body."""
        return hashlib.sha256(self.content.encode("utf-8", errors="ignore")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        """Serialize source metadata for auditability."""
        return {
            "url": self.url,
            "title": self.title,
            "accessible": self.accessible,
            "status_code": self.status_code,
            "retrieved_at": self.retrieved_at,
            "content_sha256": self.content_sha256,
        }


@dataclass(frozen=True)
class ClaimWithCitation:
    """Single atomic factual claim paired with the agent-cited source URL."""

    claim_id: str
    claim: str
    cited_url: str = ""
    component_id: str = ""


@dataclass(frozen=True)
class GroundedClaimRecord:
    """Evidence-backed verification record for one atomic claim (EverydayBench Route 2)."""

    claim_id: str
    claim: str
    cited_url: str
    verdict: GroundingVerdict
    defect_kind: SourceDefectKind
    support_score: float
    checked_at: str
    source_sha256: str = ""
    excerpt: str = ""
    numeric_conflicts: tuple[str, ...] = ()
    extra_ungrounded_tokens: tuple[str, ...] = ()
    component_id: str = ""

    @property
    def is_blocking_failure(self) -> bool:
        """Blocked/unreachable pages yield unverified findings rather than factual rejections."""
        return self.verdict == "not_matched"

    def to_dict(self) -> dict[str, Any]:
        """Serialize grounded claim record to JSON-safe dictionary."""
        return {
            "claim_id": self.claim_id,
            "claim": self.claim,
            "cited_url": self.cited_url,
            "verdict": self.verdict,
            "defect_kind": self.defect_kind,
            "support_score": round(self.support_score, 4),
            "checked_at": self.checked_at,
            "source_sha256": self.source_sha256,
            "excerpt": self.excerpt,
            "numeric_conflicts": list(self.numeric_conflicts),
            "extra_ungrounded_tokens": list(self.extra_ungrounded_tokens),
            "component_id": self.component_id,
        }


@dataclass(frozen=True)
class EvidenceDecayReport:
    """Temporal grounding drift comparing initial vs. delayed evaluation on fixed claims."""

    total_claims: int
    initial_match_rate: float
    delayed_match_rate: float
    decay_delta: float
    degraded_claim_ids: tuple[str, ...]
    changed_sources: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        """Serialize temporal decay report."""
        return {
            "total_claims": self.total_claims,
            "initial_match_rate": round(self.initial_match_rate, 4),
            "delayed_match_rate": round(self.delayed_match_rate, 4),
            "decay_delta": round(self.decay_delta, 4),
            "degraded_claim_ids": list(self.degraded_claim_ids),
            "changed_sources": list(self.changed_sources),
        }


class SourceGroundingVerifier:
    """Deterministic + pluggable claim-grounding verifier distinguishing 4 source defects.

    Implements EverydayBench's Route 2 verification contract:
    - Exact match vs. ``overclaim`` (core supported, extra ungrounded qualifiers/numbers)
    - ``contradicts`` (numeric or polarity conflict against cited page)
    - ``not_on_page`` (generic/unrelated page lacking the claimed facts)
    - ``no_source`` (missing citation)
    - ``source_access_blocked`` (non-veto unverified status when source is inaccessible)
    """

    def __init__(
        self,
        *,
        full_match_threshold: float = 0.72,
        partial_match_threshold: float = 0.35,
        max_ungrounded_ratio_for_match: float = 0.30,
    ) -> None:
        self.full_match_threshold = float(full_match_threshold)
        self.partial_match_threshold = float(partial_match_threshold)
        self.max_ungrounded_ratio_for_match = float(max_ungrounded_ratio_for_match)

    @staticmethod
    def _find_best_excerpt(claim_tokens: set[str], content: str, max_len: int = 240) -> str:
        sentences = [s.strip() for s in _SENTENCE_RE.split(content.strip()) if s.strip()]
        if not sentences:
            return content[:max_len].strip()
        best = max(
            sentences,
            key=lambda s: len(claim_tokens & _extract_content_tokens(s)),
        )
        return best[:max_len].strip()

    @staticmethod
    def _detect_numeric_conflicts(
        claim_nums: Sequence[str],
        source_nums: Sequence[str],
    ) -> list[str]:
        if not claim_nums or not source_nums:
            return []
        source_set = set(source_nums)
        return [num for num in claim_nums if num not in source_set]

    @staticmethod
    def _has_polarity_contradiction(claim: str, excerpt: str) -> bool:
        claim_neg = bool(_NEGATION_RE.search(claim))
        excerpt_neg = bool(_NEGATION_RE.search(excerpt))
        return claim_neg != excerpt_neg

    @staticmethod
    def _build_grounded_record(
        item: ClaimWithCitation,
        doc: SourceDocument,
        *,
        checked_at: str,
        verdict: GroundingVerdict,
        defect_kind: SourceDefectKind,
        support_score: float,
        excerpt: str,
        numeric_conflicts: Sequence[str] = (),
        extra_tokens: Sequence[str] = (),
    ) -> GroundedClaimRecord:
        return GroundedClaimRecord(
            claim_id=item.claim_id,
            claim=item.claim,
            cited_url=item.cited_url,
            verdict=verdict,
            defect_kind=defect_kind,
            support_score=round(support_score, 4),
            checked_at=checked_at,
            source_sha256=doc.content_sha256,
            excerpt=excerpt,
            numeric_conflicts=tuple(numeric_conflicts),
            extra_ungrounded_tokens=tuple(extra_tokens[:10]),
            component_id=item.component_id,
        )

    def _determine_verdict(
        self,
        *,
        claim: str,
        excerpt: str,
        overlap: float,
        ungrounded_ratio: float,
        numeric_conflicts: Sequence[str],
        has_source_nums: bool,
        has_missing_numbers: bool,
    ) -> tuple[GroundingVerdict, SourceDefectKind, float]:
        if numeric_conflicts and has_source_nums and overlap >= 0.30:
            return "not_matched", "contradicts", overlap * 0.5
        if overlap >= 0.45 and self._has_polarity_contradiction(claim, excerpt):
            return "not_matched", "contradicts", overlap * 0.4
        if overlap < self.partial_match_threshold:
            return "not_matched", "not_on_page", overlap
        is_overclaim = (
            overlap < self.full_match_threshold
            or ungrounded_ratio > self.max_ungrounded_ratio_for_match
            or has_missing_numbers
        )
        if is_overclaim:
            return "partial_match", "overclaim", overlap
        return "matched", "none", overlap

    def _classify_against_source(
        self,
        item: ClaimWithCitation,
        doc: SourceDocument,
        checked_at: str,
    ) -> GroundedClaimRecord:
        if not doc.accessible or not doc.content.strip():
            return self._build_grounded_record(
                item,
                doc,
                checked_at=checked_at,
                verdict="source_access_blocked",
                defect_kind="blocked",
                support_score=0.0,
                excerpt="Source page could not be retrieved or was access-blocked.",
            )

        claim_tokens = _extract_content_tokens(item.claim)
        if not claim_tokens:
            return self._build_grounded_record(
                item,
                doc,
                checked_at=checked_at,
                verdict="unverified",
                defect_kind="none",
                support_score=0.0,
                excerpt="",
            )

        src_tokens = _extract_content_tokens(doc.content)
        matched_tokens = claim_tokens & src_tokens
        extra_tokens = sorted(claim_tokens - src_tokens)
        overlap = len(matched_tokens) / len(claim_tokens)
        excerpt = self._find_best_excerpt(claim_tokens, doc.content)

        claim_nums = _extract_numeric_tokens(item.claim)
        all_src_nums = _extract_numeric_tokens(doc.content)
        numeric_conflicts = self._detect_numeric_conflicts(claim_nums, all_src_nums)
        has_source_nums = bool(_extract_numeric_tokens(excerpt) or all_src_nums)
        has_missing_numbers = bool(claim_nums and set(claim_nums) - set(all_src_nums))

        verdict, defect_kind, score = self._determine_verdict(
            claim=item.claim,
            excerpt=excerpt,
            overlap=overlap,
            ungrounded_ratio=len(extra_tokens) / len(claim_tokens),
            numeric_conflicts=numeric_conflicts,
            has_source_nums=has_source_nums,
            has_missing_numbers=has_missing_numbers,
        )
        return self._build_grounded_record(
            item,
            doc,
            checked_at=checked_at,
            verdict=verdict,
            defect_kind=defect_kind,
            support_score=score,
            excerpt=excerpt,
            numeric_conflicts=() if verdict == "matched" else numeric_conflicts,
            extra_tokens=() if verdict == "matched" else extra_tokens,
        )

    def verify_claim(
        self,
        item: ClaimWithCitation,
        sources_by_url: Mapping[str, SourceDocument],
    ) -> GroundedClaimRecord:
        """Verify one cited claim against ``sources_by_url``."""
        checked_at = _now_utc_iso()
        url = item.cited_url.strip()
        if not url:
            return GroundedClaimRecord(
                claim_id=item.claim_id,
                claim=item.claim,
                cited_url="",
                verdict="not_matched",
                defect_kind="no_source",
                support_score=0.0,
                checked_at=checked_at,
                excerpt="No source URL provided for factual claim.",
                component_id=item.component_id,
            )

        doc = sources_by_url.get(url)
        if doc is None:
            return GroundedClaimRecord(
                claim_id=item.claim_id,
                claim=item.claim,
                cited_url=url,
                verdict="source_access_blocked",
                defect_kind="blocked",
                support_score=0.0,
                checked_at=checked_at,
                excerpt="Cited source URL was unavailable at evaluation time.",
                component_id=item.component_id,
            )
        return self._classify_against_source(item, doc, checked_at)

    def verify_claims(
        self,
        claims: Sequence[ClaimWithCitation],
        sources_by_url: Mapping[str, SourceDocument],
    ) -> list[GroundedClaimRecord]:
        """Verify a batch of cited claims deterministically."""
        return [self.verify_claim(c, sources_by_url) for c in claims]

    @staticmethod
    def compare_grounding_freshness(
        initial_records: Sequence[GroundedClaimRecord],
        delayed_records: Sequence[GroundedClaimRecord],
    ) -> EvidenceDecayReport:
        """Measure temporal grounding decay across fixed claims re-evaluated later."""
        by_id = {r.claim_id: r for r in delayed_records}
        common = [r for r in initial_records if r.claim_id in by_id]
        if not common:
            return EvidenceDecayReport(
                total_claims=0,
                initial_match_rate=0.0,
                delayed_match_rate=0.0,
                decay_delta=0.0,
                degraded_claim_ids=(),
                changed_sources=(),
            )

        def _rate(records: Sequence[GroundedClaimRecord]) -> float:
            vals = [ORDINAL_GROUNDING_SCORE.get(r.verdict, 0) / 2.0 for r in records]
            return sum(vals) / len(vals)

        delayed_matched = [by_id[r.claim_id] for r in common]
        init_rate = _rate(common)
        del_rate = _rate(delayed_matched)

        degraded: list[str] = []
        changed_urls: set[str] = set()
        for init_rec, del_rec in zip(common, delayed_matched, strict=True):
            s0 = ORDINAL_GROUNDING_SCORE.get(init_rec.verdict, 0)
            s1 = ORDINAL_GROUNDING_SCORE.get(del_rec.verdict, 0)
            if s1 < s0:
                degraded.append(init_rec.claim_id)
            if (
                init_rec.source_sha256
                and del_rec.source_sha256
                and init_rec.source_sha256 != del_rec.source_sha256
            ):
                changed_urls.add(init_rec.cited_url)

        return EvidenceDecayReport(
            total_claims=len(common),
            initial_match_rate=init_rate,
            delayed_match_rate=del_rate,
            decay_delta=del_rate - init_rate,
            degraded_claim_ids=tuple(degraded),
            changed_sources=tuple(sorted(changed_urls)),
        )


@dataclass
class ClaimCheckResult:
    """Verification status and attribution for a single extracted factual claim."""

    claim: str
    status: str  # 'verified', 'unverified', 'contradicted'
    support_score: float
    attributed_sources: list[str] = field(default_factory=list)
    defect_kind: SourceDefectKind = "none"

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``ClaimCheckResult`` instance to a plain dictionary."""
        return {
            "claim": self.claim,
            "status": self.status,
            "support_score": round(self.support_score, 4),
            "attributed_sources": list(self.attributed_sources),
            "defect_kind": self.defect_kind,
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
        self._grounding = SourceGroundingVerifier(
            full_match_threshold=max(0.65, self.support_threshold),
            partial_match_threshold=max(0.30, self.support_threshold * 0.75),
        )

    @staticmethod
    def _content_tokens(text: str) -> set[str]:
        return _extract_content_tokens(text)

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
                defect_kind="no_source",
            ).to_dict()

        best_score = 0.0
        matched_sources: list[str] = []
        best_defect: SourceDefectKind = "not_on_page"
        for idx, src in enumerate(sources):
            src_tokens = self._content_tokens(src)
            if not src_tokens:
                continue
            overlap = len(claim_tokens & src_tokens) / len(claim_tokens)
            if overlap > best_score:
                best_score = overlap
                rec = self._grounding.verify_claim(
                    ClaimWithCitation(claim_id="c", claim=claim, cited_url=f"source[{idx}]"),
                    {f"source[{idx}]": SourceDocument(url=f"source[{idx}]", content=src)},
                )
                best_defect = rec.defect_kind
            if overlap >= self.support_threshold:
                matched_sources.append(f"source[{idx}]")

        if best_defect == "contradicts" and best_score < self.support_threshold:
            status = "contradicted"
        else:
            status = "verified" if best_score >= self.support_threshold else "unverified"
        return ClaimCheckResult(
            claim=claim,
            status=status,
            support_score=best_score,
            attributed_sources=matched_sources,
            defect_kind="none" if status == "verified" else best_defect,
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
    "ORDINAL_GROUNDING_SCORE",
    "ClaimCheckResult",
    "ClaimWithCitation",
    "EvidenceDecayReport",
    "ExternalVerifier",
    "FactCheckClient",
    "GroundedClaimRecord",
    "GroundingVerdict",
    "MisinformationGuard",
    "SourceDefectKind",
    "SourceDocument",
    "SourceGroundingVerifier",
]
