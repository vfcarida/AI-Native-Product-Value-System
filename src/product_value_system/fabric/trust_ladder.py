"""Incremental Trust Maturity Ladder & Auto-Demotion Circuit Breaker (Wave 26B).

Operationalizes graduated autonomy per repository/domain:
- ``Mode 0 (Observe-Only)``: default for every new repo; computes risk tiers and logs
  counterfactuals against human decisions without blocking or auto-approving.
- ``Mode 1 (Advisory / Lead-Scout)``: posts PoV & evidence dossiers to accelerate human
  review while enforcing deterministic fail-closed gates.
- ``Mode 2 (Guarded Tier-1 Auto-Merge)``: permits policy-based auto-merge strictly on
  Tier-1 deterministic PRs with mandatory weekly blind audit sampling.
- ``Mode 3 (Fleet Autonomy)``: Tier-1 auto-merge + Tier-2 single Code Owner + wave-based
  canary rollouts; Tier-3 ALWAYS enforces mandatory Four-Eyes human approval.

Any SLO breach, Sev1/Sev2 incident, silent-failure spike, or flaky-suite regression
immediately trips the Circuit Breaker and demotes the repository's trust level.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import IntEnum
from typing import Any, Literal

from product_value_system.fabric.risk_tier_engine import PRRiskTier, RiskClassificationDecision

ApprovalWorkflowAction = Literal[
    "tier0_deferred_no_pr",
    "observe_only_logged",
    "advisory_human_review",
    "auto_merge_tier1_policy",
    "human_single_code_owner",
    "human_four_eyes_mandatory",
]


class TrustMaturityMode(IntEnum):
    """Graduated operational autonomy levels per repository or business domain."""

    MODE_0_OBSERVE_ONLY = 0
    MODE_1_ADVISORY = 1
    MODE_2_GUARDED_TIER1_AUTOMERGE = 2
    MODE_3_FLEET_AUTONOMY = 3


def _now_utc_iso() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True)
class TrustCalibrationMetrics:
    """Rolling evidence metrics governing trust promotion and circuit-breaker demotion."""

    days_in_current_mode: int = 0
    counterfactual_decisions_observed: int = 0
    human_agreement_rate: float = 0.0
    weighted_kappa: float = 0.0
    tricorder_effective_fp_rate: float = 0.0
    flaky_test_rate: float = 0.0
    revert_rate_per_1k: float = 0.0
    silent_failure_audit_rate: float = 0.0
    sev1_sev2_escaped_incidents: int = 0
    aca_canary_validated: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Serialize trust calibration metrics to a JSON-safe dictionary."""
        return {
            "days_in_current_mode": self.days_in_current_mode,
            "counterfactual_decisions_observed": self.counterfactual_decisions_observed,
            "human_agreement_rate": round(self.human_agreement_rate, 4),
            "weighted_kappa": round(self.weighted_kappa, 4),
            "tricorder_effective_fp_rate": round(self.tricorder_effective_fp_rate, 4),
            "flaky_test_rate": round(self.flaky_test_rate, 4),
            "revert_rate_per_1k": round(self.revert_rate_per_1k, 2),
            "silent_failure_audit_rate": round(self.silent_failure_audit_rate, 4),
            "sev1_sev2_escaped_incidents": self.sev1_sev2_escaped_incidents,
            "aca_canary_validated": self.aca_canary_validated,
        }


@dataclass(frozen=True)
class TrustTransitionDecision:
    """Recorded promotion, hold, or automatic circuit-breaker demotion decision."""

    repo: str
    previous_mode: TrustMaturityMode
    new_mode: TrustMaturityMode
    action: Literal["promote", "demote_circuit_breaker", "hold"]
    reasons: tuple[str, ...]
    metrics: TrustCalibrationMetrics
    evaluated_at: str = field(default_factory=_now_utc_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize transition decision to a JSON-safe dictionary."""
        return {
            "repo": self.repo,
            "previous_mode": int(self.previous_mode),
            "previous_mode_label": self.previous_mode.name,
            "new_mode": int(self.new_mode),
            "new_mode_label": self.new_mode.name,
            "action": self.action,
            "reasons": list(self.reasons),
            "metrics": self.metrics.to_dict(),
            "evaluated_at": self.evaluated_at,
        }


class TrustLadderController:
    """Evaluates evidence-backed trust promotions and instant demotion circuit breakers."""

    @staticmethod
    def evaluate_circuit_breaker(
        repo: str,
        current_mode: TrustMaturityMode,
        metrics: TrustCalibrationMetrics,
    ) -> TrustTransitionDecision | None:
        """Return an immediate demotion decision when safety guardrails are breached."""
        if current_mode == TrustMaturityMode.MODE_0_OBSERVE_ONLY:
            return None

        reasons: list[str] = []
        target: TrustMaturityMode = current_mode

        if metrics.flaky_test_rate > 0.02:
            reasons.append(f"Flaky test rate {metrics.flaky_test_rate:.2%} > 2.0% safety ceiling")
            target = TrustMaturityMode.MODE_0_OBSERVE_ONLY
        if metrics.tricorder_effective_fp_rate > 0.15:
            reasons.append(
                f"Tricorder effective FP rate {metrics.tricorder_effective_fp_rate:.2%} > 15.0%"
            )
            target = min(target, TrustMaturityMode.MODE_0_OBSERVE_ONLY)

        if current_mode >= TrustMaturityMode.MODE_2_GUARDED_TIER1_AUTOMERGE:
            if metrics.sev1_sev2_escaped_incidents > 0:
                reasons.append(
                    f"{metrics.sev1_sev2_escaped_incidents} escaped Sev1/Sev2 incident(s) detected"
                )
                target = min(target, TrustMaturityMode.MODE_1_ADVISORY)
            if metrics.silent_failure_audit_rate > 0.02:
                reasons.append(
                    f"Blind audit silent-failure rate {metrics.silent_failure_audit_rate:.2%} > 2%"
                )
                target = min(target, TrustMaturityMode.MODE_1_ADVISORY)

        if (
            current_mode == TrustMaturityMode.MODE_3_FLEET_AUTONOMY
            and metrics.revert_rate_per_1k > 3.0
        ):
            reasons.append(f"Revert rate {metrics.revert_rate_per_1k:.1f}/1k PRs > 3.0/1k limit")
            target = min(target, TrustMaturityMode.MODE_2_GUARDED_TIER1_AUTOMERGE)

        if not reasons or target == current_mode:
            return None
        return TrustTransitionDecision(
            repo=repo,
            previous_mode=current_mode,
            new_mode=TrustMaturityMode(target),
            action="demote_circuit_breaker",
            reasons=tuple(reasons),
            metrics=metrics,
        )

    @staticmethod
    def _gaps_mode0_to_1(m: TrustCalibrationMetrics) -> list[str]:
        gaps: list[str] = []
        if m.days_in_current_mode < 30:
            gaps.append(f"Need >=30 days in Mode 0 (current={m.days_in_current_mode})")
        if m.counterfactual_decisions_observed < 20:
            gaps.append("Need >=20 counterfactual decisions observed")
        if m.human_agreement_rate < 0.85:
            gaps.append(f"Human agreement {m.human_agreement_rate:.2%} < 85%")
        if m.tricorder_effective_fp_rate >= 0.10:
            gaps.append(f"Tricorder FP rate {m.tricorder_effective_fp_rate:.2%} >= 10%")
        if m.flaky_test_rate >= 0.01:
            gaps.append(f"Flaky test rate {m.flaky_test_rate:.2%} >= 1.0%")
        return gaps

    @staticmethod
    def _gaps_mode1_to_2(m: TrustCalibrationMetrics) -> list[str]:
        gaps: list[str] = []
        if m.days_in_current_mode < 30:
            gaps.append(f"Need >=30 days in Mode 1 (current={m.days_in_current_mode})")
        if m.weighted_kappa < 0.70:
            gaps.append(f"Blind human Weighted kappa {m.weighted_kappa:.2f} < 0.70")
        if m.silent_failure_audit_rate > 0.05:
            gaps.append(f"Silent failure rate {m.silent_failure_audit_rate:.2%} > 5%")
        if m.sev1_sev2_escaped_incidents > 0:
            gaps.append("Zero escaped Sev1/Sev2 incidents required for Mode 2")
        if m.tricorder_effective_fp_rate >= 0.10 or m.flaky_test_rate >= 0.01:
            gaps.append("Tricorder FP (<10%) and flakiness (<1%) must remain green")
        return gaps

    @staticmethod
    def _gaps_mode2_to_3(m: TrustCalibrationMetrics) -> list[str]:
        gaps: list[str] = []
        if m.days_in_current_mode < 60:
            gaps.append(f"Need >=60 days in Mode 2 (current={m.days_in_current_mode})")
        if m.revert_rate_per_1k > 2.0:
            gaps.append(f"Revert rate {m.revert_rate_per_1k:.1f}/1k > 2.0/1k")
        if m.silent_failure_audit_rate > 0.02:
            gaps.append(f"Blind audit silent failure {m.silent_failure_audit_rate:.2%} > 2%")
        if m.sev1_sev2_escaped_incidents > 0 or not m.aca_canary_validated:
            gaps.append("Zero Sev1/Sev2 incidents and validated ACA canary required")
        return gaps

    @classmethod
    def _check_promotion_gates(
        cls,
        current_mode: TrustMaturityMode,
        m: TrustCalibrationMetrics,
    ) -> tuple[TrustMaturityMode | None, list[str]]:
        transitions = {
            TrustMaturityMode.MODE_0_OBSERVE_ONLY: (
                TrustMaturityMode.MODE_1_ADVISORY,
                cls._gaps_mode0_to_1,
            ),
            TrustMaturityMode.MODE_1_ADVISORY: (
                TrustMaturityMode.MODE_2_GUARDED_TIER1_AUTOMERGE,
                cls._gaps_mode1_to_2,
            ),
            TrustMaturityMode.MODE_2_GUARDED_TIER1_AUTOMERGE: (
                TrustMaturityMode.MODE_3_FLEET_AUTONOMY,
                cls._gaps_mode2_to_3,
            ),
        }
        entry = transitions.get(current_mode)
        if entry is None:
            return None, ["Repository is already at maximum Mode 3 (Tier 3 remains Four-Eyes)"]
        target_mode, gap_fn = entry
        gaps = gap_fn(m)
        return (target_mode if not gaps else None), gaps

    @classmethod
    def evaluate_transition(
        cls,
        repo: str,
        current_mode: TrustMaturityMode,
        metrics: TrustCalibrationMetrics,
    ) -> TrustTransitionDecision:
        """Evaluate circuit breaker first, then evidence-backed promotion criteria."""
        demotion = cls.evaluate_circuit_breaker(repo, current_mode, metrics)
        if demotion is not None:
            return demotion

        next_mode, gaps = cls._check_promotion_gates(current_mode, metrics)
        if next_mode is not None:
            return TrustTransitionDecision(
                repo=repo,
                previous_mode=current_mode,
                new_mode=next_mode,
                action="promote",
                reasons=(
                    f"All calibration gates satisfied; eligible for {next_mode.name}",
                ),
                metrics=metrics,
            )
        return TrustTransitionDecision(
            repo=repo,
            previous_mode=current_mode,
            new_mode=current_mode,
            action="hold",
            reasons=tuple(gaps),
            metrics=metrics,
        )

    @staticmethod
    def resolve_approval_action(
        mode: TrustMaturityMode,
        classification: RiskClassificationDecision,
    ) -> ApprovalWorkflowAction:
        """Map ``(TrustMaturityMode, PRRiskTier)`` to the operative approval workflow."""
        tier = classification.final_tier
        if tier == PRRiskTier.TIER_0_DEFER:
            return "tier0_deferred_no_pr"
        if mode == TrustMaturityMode.MODE_0_OBSERVE_ONLY:
            return "observe_only_logged"
        if tier == PRRiskTier.TIER_3_CORE_REGULATED:
            return "human_four_eyes_mandatory"
        if mode == TrustMaturityMode.MODE_1_ADVISORY:
            return "advisory_human_review"
        if tier == PRRiskTier.TIER_1_LOW_DETERMINISTIC:
            return "auto_merge_tier1_policy"
        return "human_single_code_owner"


__all__ = [
    "ApprovalWorkflowAction",
    "TrustCalibrationMetrics",
    "TrustLadderController",
    "TrustMaturityMode",
    "TrustTransitionDecision",
]
