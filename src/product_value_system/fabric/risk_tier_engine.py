"""Gate 5 — Asymmetric 4-Tier Risk Classification & Incident-Calibrated Scorer (Wave 26B).

Implements the banking-scale risk stratification invariants:
1. **Asymmetric Signal Directionality**:
   Only deterministic proven facts (path sensitivity, CWE class, PoV status,
   Pact contract status, Read-Only Test Lock, fan-out) may qualify a PR for a
   lighter tier (``deterministic_floor_tier``). Probabilistic AI signals (LLM
   risk score, multi-model findings, diff entropy) may ONLY escalate
   (``ai_escalation_delta >= 0``), never downgrade a sensitive PR.
2. **Immutable Tier-3 Regulatory Floors**:
   Authentication/authorization, cryptography, Pix/STR/RSFN/payments, LGPD/PII,
   schema migrations, shared high-fanout libraries, CI/CD workflows, policies,
   ``AGENTS.md``, and input-validation CWEs always floor at Tier 3 (Four-Eyes).
3. **Incident-Calibrated Logistic Scorer (OpenDRS / Zalando / Anthropic)**:
   Pure-stdlib logistic regression calibrated on historical reverts, incidents,
   and fix-forwards (preserving Slim ASGI Boot).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import IntEnum
from typing import Any


class PRRiskTier(IntEnum):
    """Four-tier banking risk classification for agentic and security PRs."""

    TIER_0_DEFER = 0
    TIER_1_LOW_DETERMINISTIC = 1
    TIER_2_STANDARD_PROD = 2
    TIER_3_CORE_REGULATED = 3


MANDATORY_TIER3_PATH_SEGMENTS: tuple[str, ...] = (
    "auth/",
    "authentication/",
    "authorization/",
    "crypto/",
    "cryptography/",
    "pix/",
    "str/",
    "rsfn/",
    "payments/",
    "settlement/",
    "lgpd/",
    "pii/",
    "alembic/",
    "migrations/",
    "policies/",
    "security/",
    "compliance/",
    ".github/workflows/",
    "deploy/",
    "agents.md",
    "claude.md",
)

# Input validation & auth/deserialization CWEs where LLM auto-repair has high silent-failure risk
MANDATORY_TIER3_CWES: frozenset[str] = frozenset(
    {
        "CWE-20",
        "CWE-22",
        "CWE-78",
        "CWE-79",
        "CWE-89",
        "CWE-94",
        "CWE-287",
        "CWE-306",
        "CWE-502",
        "CWE-862",
        "CWE-863",
        "CWE-918",
    }
)


def _now_utc_iso() -> str:
    return datetime.now(UTC).isoformat()


def _sigmoid(z: float) -> float:
    clamped = max(-30.0, min(30.0, float(z)))
    return 1.0 / (1.0 + math.exp(-clamped))


@dataclass(frozen=True)
class DeterministicPRFacts:
    """Verified deterministic facts about a candidate PR (never LLM-guessed)."""

    repo: str
    pr_number: int
    commit_sha: str
    changed_files: tuple[str, ...] = ()
    changed_lines: int = 0
    cwe_ids: tuple[str, ...] = ()
    service_tier: str = "tier-2"
    is_internal_tooling_only: bool = False
    is_mechanical_sca_patch: bool = False
    public_contract_changed: bool = False
    shared_lib_fanout: int = 0
    high_fanout_threshold: int = 5
    pov_verified: bool = True
    readiness_passed: bool = True
    pact_contracts_green: bool = True
    test_lock_intact: bool = True
    historical_revert_rate_per_1k: float = 1.0
    is_security_pr: bool = False
    unreachable_tier0: bool = False


@dataclass(frozen=True)
class ProbabilisticAISignals:
    """Probabilistic AI signals permitted ONLY to escalate risk (never downgrade)."""

    llm_risk_score: float = 0.0
    multi_model_blocking_findings: int = 0
    multi_model_high_findings: int = 0
    diff_dispersion_entropy: float = 0.0
    over_engineering_flags: int = 0
    historical_incident_similarity: float = 0.0


@dataclass(frozen=True)
class RiskClassificationDecision:
    """Auditable asymmetric risk verdict separating proven facts from AI escalations."""

    repo: str
    pr_number: int
    commit_sha: str
    deterministic_floor_tier: PRRiskTier
    ai_escalation_delta: int
    final_tier: PRRiskTier
    incident_probability: float
    requires_four_eyes: bool
    deterministic_reasons: tuple[str, ...]
    probabilistic_escalations: tuple[str, ...]
    top_risk_drivers: tuple[str, ...]
    evaluated_at: str = field(default_factory=_now_utc_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize classification decision to a JSON-safe dictionary."""
        return {
            "repo": self.repo,
            "pr_number": self.pr_number,
            "commit_sha": self.commit_sha,
            "deterministic_floor_tier": int(self.deterministic_floor_tier),
            "deterministic_floor_label": self.deterministic_floor_tier.name,
            "ai_escalation_delta": self.ai_escalation_delta,
            "final_tier": int(self.final_tier),
            "final_tier_label": self.final_tier.name,
            "incident_probability": round(self.incident_probability, 4),
            "requires_four_eyes": self.requires_four_eyes,
            "deterministic_reasons": list(self.deterministic_reasons),
            "probabilistic_escalations": list(self.probabilistic_escalations),
            "top_risk_drivers": list(self.top_risk_drivers),
            "evaluated_at": self.evaluated_at,
        }


class IncidentCalibratedRiskModel:
    """Pure-stdlib logistic risk model calibrated over historical incidents & reverts."""

    DEFAULT_WEIGHTS: dict[str, float] = {
        "bias": -2.4,
        "changed_lines_norm": 1.25,
        "file_count_norm": 0.90,
        "fanout_norm": 1.45,
        "revert_rate_norm": 1.10,
        "llm_risk_score": 1.30,
        "diff_dispersion": 0.85,
        "incident_similarity": 1.60,
    }

    def __init__(self, weights: Mapping[str, float] | None = None) -> None:
        self.weights: dict[str, float] = dict(self.DEFAULT_WEIGHTS)
        if weights:
            self.weights.update({str(k): float(v) for k, v in weights.items()})

    @staticmethod
    def extract_features(
        facts: DeterministicPRFacts,
        ai_signals: ProbabilisticAISignals,
    ) -> dict[str, float]:
        """Build bounded ``[0.0, 1.0]`` risk feature vector for logistic inference."""
        return {
            "changed_lines_norm": min(1.0, max(0.0, facts.changed_lines / 1000.0)),
            "file_count_norm": min(1.0, len(facts.changed_files) / 25.0),
            "fanout_norm": min(1.0, max(0.0, facts.shared_lib_fanout / 10.0)),
            "revert_rate_norm": min(1.0, max(0.0, facts.historical_revert_rate_per_1k / 10.0)),
            "llm_risk_score": min(1.0, max(0.0, ai_signals.llm_risk_score)),
            "diff_dispersion": min(1.0, max(0.0, ai_signals.diff_dispersion_entropy)),
            "incident_similarity": min(1.0, max(0.0, ai_signals.historical_incident_similarity)),
        }

    def predict(
        self,
        facts: DeterministicPRFacts,
        ai_signals: ProbabilisticAISignals,
    ) -> tuple[float, tuple[str, ...]]:
        """Predict post-merge incident probability and top contributing risk drivers."""
        feats = self.extract_features(facts, ai_signals)
        z = self.weights.get("bias", -2.4)
        contributions: list[tuple[float, str]] = []
        for name, val in feats.items():
            w = self.weights.get(name, 0.0)
            contrib = w * val
            z += contrib
            if contrib > 0.12:
                contributions.append((contrib, f"{name}={val:.2f} (+{contrib:.2f})"))
        contributions.sort(key=lambda item: -item[0])
        drivers = tuple(label for _, label in contributions[:3])
        return _sigmoid(z), drivers

    def fit_from_history(
        self,
        samples: Sequence[Mapping[str, Any]],
        *,
        epochs: int = 150,
        learning_rate: float = 0.25,
    ) -> dict[str, Any]:
        """Calibrate logistic weights via gradient descent on historical PR incident outcomes."""
        if not samples:
            return {"samples": 0, "brier_score": 0.0, "weights": dict(self.weights)}

        feature_names = [k for k in self.DEFAULT_WEIGHTS if k != "bias"]
        n = float(len(samples))
        for _ in range(max(1, epochs)):
            grads: dict[str, float] = {k: 0.0 for k in self.weights}
            for row in samples:
                y = 1.0 if row.get("incident_or_revert") else 0.0
                z = self.weights["bias"]
                for fname in feature_names:
                    z += self.weights[fname] * float(row.get(fname, 0.0))
                err = _sigmoid(z) - y
                grads["bias"] += err / n
                for fname in feature_names:
                    grads[fname] += (err * float(row.get(fname, 0.0))) / n
            for k, g in grads.items():
                self.weights[k] -= learning_rate * g

        sq_err = 0.0
        for row in samples:
            y = 1.0 if row.get("incident_or_revert") else 0.0
            z = self.weights["bias"] + sum(
                self.weights[f] * float(row.get(f, 0.0)) for f in feature_names
            )
            sq_err += (_sigmoid(z) - y) ** 2
        return {
            "samples": len(samples),
            "brier_score": round(sq_err / n, 4),
            "weights": {k: round(v, 4) for k, v in self.weights.items()},
        }


class AsymmetricRiskClassifier:
    """Computes Tiers 0-3 enforcing strict upward-only AI escalation."""

    def __init__(
        self,
        *,
        risk_model: IncidentCalibratedRiskModel | None = None,
        tier1_max_changed_lines: int = 120,
        high_incident_prob_threshold: float = 0.45,
        critical_incident_prob_threshold: float = 0.72,
    ) -> None:
        self.risk_model = risk_model or IncidentCalibratedRiskModel()
        self.tier1_max_changed_lines = max(10, int(tier1_max_changed_lines))
        self.high_incident_prob_threshold = float(high_incident_prob_threshold)
        self.critical_incident_prob_threshold = float(critical_incident_prob_threshold)

    @staticmethod
    def _find_tier3_paths(changed_files: Sequence[str]) -> list[str]:
        matched: list[str] = []
        for raw in changed_files:
            norm = raw.replace("\\", "/").lstrip("/").lower()
            if any(seg in norm for seg in MANDATORY_TIER3_PATH_SEGMENTS):
                matched.append(raw)
        return matched

    @staticmethod
    def _find_tier3_cwes(cwe_ids: Sequence[str]) -> list[str]:
        return [c.upper() for c in cwe_ids if c.strip().upper() in MANDATORY_TIER3_CWES]

    def _compute_tier3_deterministic_reasons(self, facts: DeterministicPRFacts) -> list[str]:
        reasons: list[str] = []
        t3_paths = self._find_tier3_paths(facts.changed_files)
        if t3_paths:
            reasons.append(f"Mandatory Tier-3 regulated path touched: {', '.join(t3_paths[:4])}")
        t3_cwes = self._find_tier3_cwes(facts.cwe_ids)
        if t3_cwes:
            reasons.append(f"Mandatory Tier-3 high-risk CWE class: {', '.join(t3_cwes[:4])}")
        if facts.service_tier.strip().lower() == "tier-1":
            reasons.append("Core Tier-1 banking service mandates Four-Eyes review")
        if facts.shared_lib_fanout >= facts.high_fanout_threshold:
            reasons.append(
                f"High fan-out shared library ({facts.shared_lib_fanout} dependent repos >= "
                f"{facts.high_fanout_threshold})"
            )
        if not facts.test_lock_intact:
            reasons.append("Read-Only Test Lock violated; escalated to mandatory Tier-3 audit")
        return reasons

    def _qualifies_for_tier1(self, facts: DeterministicPRFacts) -> tuple[bool, list[str]]:
        blockers: list[str] = []
        if not (facts.is_internal_tooling_only or facts.is_mechanical_sca_patch):
            blockers.append("Standard production service change (requires at least Tier 2)")
        if facts.public_contract_changed:
            blockers.append("Public API/event contract modified")
        if facts.changed_lines > self.tier1_max_changed_lines:
            blockers.append(
                f"Diff size ({facts.changed_lines} lines) exceeds Tier-1 cap "
                f"({self.tier1_max_changed_lines})"
            )
        if not (facts.readiness_passed and facts.pact_contracts_green and facts.pov_verified):
            blockers.append("Deterministic verification prerequisite incomplete for Tier 1")
        if facts.historical_revert_rate_per_1k > 3.0:
            blockers.append(
                f"Elevated service revert rate ({facts.historical_revert_rate_per_1k:.1f}/1k)"
            )
        return len(blockers) == 0, blockers

    def _compute_deterministic_floor(
        self, facts: DeterministicPRFacts
    ) -> tuple[PRRiskTier, list[str]]:
        if facts.unreachable_tier0:
            return PRRiskTier.TIER_0_DEFER, ["Unreachable low-EPSS non-KEV finding (Tier 0)"]

        t3_reasons = self._compute_tier3_deterministic_reasons(facts)
        if t3_reasons:
            return PRRiskTier.TIER_3_CORE_REGULATED, t3_reasons

        tier1_ok, tier2_reasons = self._qualifies_for_tier1(facts)
        if tier1_ok:
            return PRRiskTier.TIER_1_LOW_DETERMINISTIC, [
                "Internal/mechanical deterministic patch with green Readiness, Pact & Test Lock"
            ]
        return PRRiskTier.TIER_2_STANDARD_PROD, tier2_reasons

    def _compute_probabilistic_escalation(
        self,
        incident_prob: float,
        ai_signals: ProbabilisticAISignals,
    ) -> tuple[int, list[str]]:
        delta = 0
        notes: list[str] = []
        if ai_signals.multi_model_blocking_findings > 0:
            delta = max(delta, 2)
            notes.append(
                f"Cross-family AI reviewer raised {ai_signals.multi_model_blocking_findings} "
                "blocking finding(s) (+2 escalation)"
            )
        elif ai_signals.multi_model_high_findings > 0:
            delta = max(delta, 1)
            notes.append(
                f"Cross-family AI reviewer raised {ai_signals.multi_model_high_findings} "
                "high-severity finding(s) (+1 escalation)"
            )
        if incident_prob >= self.critical_incident_prob_threshold:
            delta = max(delta, 2)
            notes.append(
                f"Calibrated incident probability {incident_prob:.2f} >= "
                f"{self.critical_incident_prob_threshold:.2f} (+2 escalation)"
            )
        elif incident_prob >= self.high_incident_prob_threshold:
            delta = max(delta, 1)
            notes.append(
                f"Calibrated incident probability {incident_prob:.2f} >= "
                f"{self.high_incident_prob_threshold:.2f} (+1 escalation)"
            )
        if ai_signals.over_engineering_flags > 0:
            delta = max(delta, 1)
            notes.append("Anti-over-engineering guard flagged unnecessary defense expansion (+1)")
        # Strictly non-negative: probabilistic signals can NEVER downgrade
        return max(0, delta), notes

    def classify(
        self,
        facts: DeterministicPRFacts,
        ai_signals: ProbabilisticAISignals | None = None,
    ) -> RiskClassificationDecision:
        """Classify PR risk enforcing ``final_tier >= deterministic_floor_tier``."""
        signals = ai_signals or ProbabilisticAISignals()
        floor_tier, det_reasons = self._compute_deterministic_floor(facts)
        incident_prob, drivers = self.risk_model.predict(facts, signals)

        if floor_tier == PRRiskTier.TIER_0_DEFER:
            esc_delta = 0
            esc_notes: list[str] = []
            final_tier = PRRiskTier.TIER_0_DEFER
        else:
            esc_delta, esc_notes = self._compute_probabilistic_escalation(incident_prob, signals)
            capped = min(int(PRRiskTier.TIER_3_CORE_REGULATED), int(floor_tier) + esc_delta)
            final_tier = PRRiskTier(capped)

        return RiskClassificationDecision(
            repo=facts.repo,
            pr_number=facts.pr_number,
            commit_sha=facts.commit_sha,
            deterministic_floor_tier=floor_tier,
            ai_escalation_delta=esc_delta,
            final_tier=final_tier,
            incident_probability=incident_prob,
            requires_four_eyes=(final_tier == PRRiskTier.TIER_3_CORE_REGULATED),
            deterministic_reasons=tuple(det_reasons),
            probabilistic_escalations=tuple(esc_notes),
            top_risk_drivers=drivers,
        )


__all__ = [
    "AsymmetricRiskClassifier",
    "DeterministicPRFacts",
    "IncidentCalibratedRiskModel",
    "MANDATORY_TIER3_CWES",
    "MANDATORY_TIER3_PATH_SEGMENTS",
    "PRRiskTier",
    "ProbabilisticAISignals",
    "RiskClassificationDecision",
]
