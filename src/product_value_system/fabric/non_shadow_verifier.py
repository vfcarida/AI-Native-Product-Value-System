"""Gate 4 Advanced — Non-Shadow Behavioral Verification Stack & Flaky Quarantine (Wave 26C).

Provides banking-grade behavioral safety *without* production shadow traffic by
orchestrating seven complementary deterministic/offline verification layers:
1. Offline Differential Oracle (sanitized fixtures compared pre-patch vs post-patch)
2. Legacy Characterization Test Gate (pre-patch behavioral lock for low-coverage services)
3. Mutation-Guided Just-in-Time Tests (Meta JiTTest: passes on parent, fails on diff)
4. Four-Invariant Security Property-Based Testing (round-trip, never-crash, idempotency,
   output safety — closing LLM weakness on input validation)
5. Consumer-Driven Contract Testing (Pact ``can-i-deploy`` cross-repo verification)
6. Sanitized Record-and-Replay Verification (DLP/PII check rejecting unmasked CPF/secrets)
7. Flaky Test Quarantine Tracker (Google 0.15% target, <0.5% warn, >=1.0% autonomy block)
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from product_value_system.fabric.risk_tier_engine import PRRiskTier
from product_value_system.security.hybrid_detector import HybridSecretDetector

REQUIRED_SECURITY_PBT_INVARIANTS: frozenset[str] = frozenset(
    {"round_trip", "never_crash", "idempotency", "output_safety"}
)

_CPF_RE = re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b")
_CARD_RE = re.compile(r"\b(?:\d[ -]*?){16}\b")
_EMAIL_PII_RE = re.compile(
    r"\b[A-Za-z0-9._%+-]+@(?!example\.com|test\.local)[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
)


def _now_utc_iso() -> str:
    return datetime.now(UTC).isoformat()


def _canonical_hash(payload: Any) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class OfflineDiffSample:
    """One sanitized fixture executed against pre-patch and post-patch binaries."""

    fixture_id: str
    pre_patch_output: Any
    post_patch_output: Any
    expected_security_change: bool = False


@dataclass(frozen=True)
class JiTTestCandidate:
    """Mutation-guided Just-in-Time test candidate targeting the PR diff."""

    test_id: str
    passes_on_parent: bool
    fails_on_diff: bool
    assessor_precision_score: float = 0.9
    target_symbol: str = ""


@dataclass(frozen=True)
class NonShadowLayerVerdict:
    """Outcome of a single non-shadow verification layer."""

    layer: str
    required: bool
    passed: bool
    summary: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize layer verdict to a JSON-safe dictionary."""
        return {
            "layer": self.layer,
            "required": self.required,
            "passed": self.passed,
            "summary": self.summary,
            "details": dict(self.details),
        }


@dataclass(frozen=True)
class NonShadowVerificationReport:
    """Aggregated verdict across all seven non-shadow verification layers."""

    passed: bool
    risk_tier: int
    blocking_layers: tuple[str, ...]
    layers: tuple[NonShadowLayerVerdict, ...]
    evaluated_at: str = field(default_factory=_now_utc_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize aggregated non-shadow report to a JSON-safe dictionary."""
        return {
            "passed": self.passed,
            "risk_tier": self.risk_tier,
            "blocking_layers": list(self.blocking_layers),
            "layers": [layer.to_dict() for layer in self.layers],
            "evaluated_at": self.evaluated_at,
        }


class FlakyTestQuarantineTracker:
    """Tracks suite flakiness rate and quarantines intermittent tests."""

    def __init__(
        self,
        *,
        warn_threshold: float = 0.005,
        block_autonomy_threshold: float = 0.01,
    ) -> None:
        self.warn_threshold = float(warn_threshold)
        self.block_autonomy_threshold = float(block_autonomy_threshold)
        self._total_runs = 0
        self._flaky_runs = 0
        self._quarantined: set[str] = set()

    def record_execution(
        self, test_id: str, *, passed_first_try: bool, passed_on_retry: bool
    ) -> None:
        """Record one CI test execution and quarantine tests that flip on retry."""
        self._total_runs += 1
        if (not passed_first_try) and passed_on_retry:
            self._flaky_runs += 1
            self._quarantined.add(test_id)

    @property
    def flaky_rate(self) -> float:
        """Return rolling flakiness ratio in ``[0.0, 1.0]``."""
        return (self._flaky_runs / self._total_runs) if self._total_runs else 0.0

    def status(self) -> dict[str, Any]:
        """Return flakiness health status and quarantined test inventory."""
        rate = self.flaky_rate
        return {
            "total_runs": self._total_runs,
            "flaky_runs": self._flaky_runs,
            "flaky_rate": round(rate, 5),
            "quarantined_tests": sorted(self._quarantined),
            "warn": rate >= self.warn_threshold,
            "blocks_autonomy": rate >= self.block_autonomy_threshold,
        }


class NonShadowVerificationStack:
    """Evaluates all 7 non-shadow behavioral verification layers for a PR."""

    def __init__(self, *, flaky_tracker: FlakyTestQuarantineTracker | None = None) -> None:
        self.flaky_tracker = flaky_tracker or FlakyTestQuarantineTracker()
        self._secret_detector = HybridSecretDetector(use_ml=False)

    @staticmethod
    def evaluate_offline_differential(
        samples: Sequence[OfflineDiffSample],
        *,
        required: bool,
    ) -> NonShadowLayerVerdict:
        """Compare pre-patch vs post-patch outputs over sanitized offline fixtures."""
        if not samples:
            return NonShadowLayerVerdict(
                layer="offline_differential_oracle",
                required=required,
                passed=not required,
                summary="No offline differential fixtures supplied",
            )
        unexpected_mismatches = [
            s.fixture_id
            for s in samples
            if (not s.expected_security_change)
            and _canonical_hash(s.pre_patch_output) != _canonical_hash(s.post_patch_output)
        ]
        ok = len(unexpected_mismatches) == 0
        return NonShadowLayerVerdict(
            layer="offline_differential_oracle",
            required=required,
            passed=ok,
            summary=(
                f"{len(samples)} fixture(s) matched pre/post patch"
                if ok
                else "Unexpected behavioral drift in fixture(s): "
                f"{', '.join(unexpected_mismatches[:5])}"
            ),
            details={"total_fixtures": len(samples), "mismatches": unexpected_mismatches},
        )

    @staticmethod
    def evaluate_characterization_gate(
        *,
        baseline_coverage_pct: float,
        characterization_tests_added: int,
        required_below_coverage_pct: float = 40.0,
    ) -> NonShadowLayerVerdict:
        """Require pre-patch characterization tests on legacy modules with <40% coverage."""
        needs_char = baseline_coverage_pct < required_below_coverage_pct
        ok = (not needs_char) or characterization_tests_added > 0
        return NonShadowLayerVerdict(
            layer="legacy_characterization",
            required=needs_char,
            passed=ok,
            summary=(
                f"Baseline coverage {baseline_coverage_pct:.1f}% >= "
                f"{required_below_coverage_pct:.0f}%"
                if not needs_char
                else (
                    f"Legacy coverage {baseline_coverage_pct:.1f}% protected by "
                    f"{characterization_tests_added} characterization test(s)"
                    if ok
                    else f"Legacy module ({baseline_coverage_pct:.1f}% cov) needs pre-patch "
                    "characterization tests"
                )
            ),
            details={
                "baseline_coverage_pct": baseline_coverage_pct,
                "characterization_tests_added": characterization_tests_added,
            },
        )

    @staticmethod
    def evaluate_jittest(
        candidates: Sequence[JiTTestCandidate],
        *,
        required: bool,
        min_assessor_precision: float = 0.70,
    ) -> NonShadowLayerVerdict:
        """Flag verified diff-catching JiTTests that pass on parent and fail on PR diff."""
        verified_catches = [
            c.test_id
            for c in candidates
            if c.passes_on_parent
            and c.fails_on_diff
            and c.assessor_precision_score >= min_assessor_precision
        ]
        ok = len(verified_catches) == 0
        return NonShadowLayerVerdict(
            layer="mutation_jittest",
            required=required,
            passed=ok,
            summary=(
                f"Evaluated {len(candidates)} JiTTest candidate(s); 0 verified regressions caught"
                if ok
                else f"JiTTest caught {len(verified_catches)} diff regression(s): "
                f"{', '.join(verified_catches[:5])}"
            ),
            details={"candidates": len(candidates), "verified_catches": verified_catches},
        )

    @staticmethod
    def evaluate_security_pbt(
        invariants_passed: Sequence[str],
        *,
        cases_executed: int,
        required: bool,
        min_cases: int = 100,
    ) -> NonShadowLayerVerdict:
        """Verify all 4 security PBT invariants (round-trip, never-crash, idempotent, safe)."""
        present = {inv.strip().lower() for inv in invariants_passed}
        missing = sorted(REQUIRED_SECURITY_PBT_INVARIANTS - present)
        ok = (not required) or (not missing and cases_executed >= min_cases)
        return NonShadowLayerVerdict(
            layer="security_property_based_testing",
            required=required,
            passed=ok,
            summary=(
                f"All 4 security PBT invariants passed ({cases_executed} cases)"
                if ok
                else f"Security PBT incomplete: missing={missing}, "
                f"cases={cases_executed}/{min_cases}"
            ),
            details={
                "invariants_passed": sorted(present),
                "missing_invariants": missing,
                "cases_executed": cases_executed,
            },
        )

    @staticmethod
    def evaluate_pact_contracts(
        *,
        can_i_deploy: bool,
        verified_consumers: Sequence[str],
        broken_consumers: Sequence[str] = (),
        required: bool = True,
    ) -> NonShadowLayerVerdict:
        """Verify Consumer-Driven Contract Testing (Pact can-i-deploy) across consumers."""
        ok = can_i_deploy and len(broken_consumers) == 0
        return NonShadowLayerVerdict(
            layer="consumer_driven_contracts_pact",
            required=required,
            passed=ok,
            summary=(
                f"Pact can-i-deploy GREEN across {len(verified_consumers)} consumer(s)"
                if ok
                else f"Pact contract broken for: {', '.join(broken_consumers) or 'unknown'}"
            ),
            details={
                "can_i_deploy": can_i_deploy,
                "verified_consumers": list(verified_consumers),
                "broken_consumers": list(broken_consumers),
            },
        )

    def evaluate_record_replay_sanitization(
        self,
        replay_payloads: Sequence[str],
        *,
        replay_passed: bool,
        required: bool,
    ) -> NonShadowLayerVerdict:
        """Verify sanitized eBPF/API replay fixtures contain zero unmasked CPF/cards/secrets."""
        pii_hits: list[str] = []
        for idx, text in enumerate(replay_payloads):
            if _CPF_RE.search(text):
                pii_hits.append(f"fixture[{idx}]:raw_cpf")
            if _CARD_RE.search(text):
                pii_hits.append(f"fixture[{idx}]:raw_card_number")
            if _EMAIL_PII_RE.search(text):
                pii_hits.append(f"fixture[{idx}]:raw_email")
            if self._secret_detector.detect(text):
                pii_hits.append(f"fixture[{idx}]:raw_secret")

        dlp_clean = len(pii_hits) == 0
        ok = (not required and dlp_clean) or (dlp_clean and replay_passed)
        return NonShadowLayerVerdict(
            layer="sanitized_record_and_replay",
            required=required,
            passed=ok,
            summary=(
                f"Sanitized replay passed ({len(replay_payloads)} payload(s), DLP clean)"
                if ok
                else (
                    f"Unmasked PII/secrets in replay fixtures: {', '.join(pii_hits[:4])}"
                    if not dlp_clean
                    else "Record-and-replay regression detected against baseline"
                )
            ),
            details={"payloads_checked": len(replay_payloads), "pii_hits": pii_hits},
        )

    def evaluate_all(
        self,
        *,
        risk_tier: PRRiskTier,
        diff_samples: Sequence[OfflineDiffSample] = (),
        baseline_coverage_pct: float = 80.0,
        characterization_tests_added: int = 0,
        jittest_candidates: Sequence[JiTTestCandidate] = (),
        pbt_invariants_passed: Sequence[str] = (),
        pbt_cases_executed: int = 0,
        pact_can_i_deploy: bool = True,
        pact_verified_consumers: Sequence[str] = (),
        pact_broken_consumers: Sequence[str] = (),
        replay_payloads: Sequence[str] = (),
        replay_passed: bool = True,
        extra_metadata: Mapping[str, Any] | None = None,
    ) -> NonShadowVerificationReport:
        """Execute all 7 non-shadow layers calibrated to ``risk_tier``."""
        is_t2_plus = risk_tier >= PRRiskTier.TIER_2_STANDARD_PROD
        is_t3 = risk_tier >= PRRiskTier.TIER_3_CORE_REGULATED

        flaky_status = self.flaky_tracker.status()
        flaky_layer = NonShadowLayerVerdict(
            layer="flaky_test_hygiene",
            required=True,
            passed=not flaky_status["blocks_autonomy"],
            summary=(
                f"Flaky rate {flaky_status['flaky_rate']:.2%} "
                f"(quarantined={len(flaky_status['quarantined_tests'])})"
            ),
            details={**flaky_status, **dict(extra_metadata or {})},
        )

        layers = (
            self.evaluate_offline_differential(diff_samples, required=bool(diff_samples)),
            self.evaluate_characterization_gate(
                baseline_coverage_pct=baseline_coverage_pct,
                characterization_tests_added=characterization_tests_added,
            ),
            self.evaluate_jittest(jittest_candidates, required=is_t2_plus),
            self.evaluate_security_pbt(
                pbt_invariants_passed,
                cases_executed=pbt_cases_executed,
                required=is_t3,
            ),
            self.evaluate_pact_contracts(
                can_i_deploy=pact_can_i_deploy,
                verified_consumers=pact_verified_consumers,
                broken_consumers=pact_broken_consumers,
                required=True,
            ),
            self.evaluate_record_replay_sanitization(
                replay_payloads,
                replay_passed=replay_passed,
                required=bool(replay_payloads),
            ),
            flaky_layer,
        )
        blocking = tuple(lv.layer for lv in layers if lv.required and not lv.passed)
        return NonShadowVerificationReport(
            passed=len(blocking) == 0,
            risk_tier=int(risk_tier),
            blocking_layers=blocking,
            layers=layers,
        )


__all__ = [
    "FlakyTestQuarantineTracker",
    "JiTTestCandidate",
    "NonShadowLayerVerdict",
    "NonShadowVerificationReport",
    "NonShadowVerificationStack",
    "OfflineDiffSample",
    "REQUIRED_SECURITY_PBT_INVARIANTS",
]
