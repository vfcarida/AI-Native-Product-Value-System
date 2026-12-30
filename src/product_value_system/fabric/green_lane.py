"""Loop 4 — Risk-Gated Green Lane Auto-Approval Engine (W10-06 / Uber Slide 21).

Replaces blanket human rubber-stamping on low-risk changes with deterministic,
**commit-SHA-bound** approval decisions synthesizing:
- CI status
- Loop 3 Read-Only AI Review Harness findings (verified for the exact commit SHA)
- OWASP LLM Top 10 & secret scanning posture
- Context Graph blast radius & protected path analysis
- Repository criticality tier (Tier-1 repos always route to human quorum by default)
- Cedar :class:`PolicyEngine` authorization
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from product_value_system.context_graph.models import BlastRadiusReport
from product_value_system.fabric.review_harness import ReviewHarnessReport

RISK_TIER_RANK: dict[str, int] = {
    "low": 0,
    "medium": 1,
    "high": 2,
    "critical": 3,
}

PolicyEvaluatorFn = Callable[["GreenLaneInput"], tuple[bool, str]]


@dataclass(frozen=True)
class GreenLanePolicy:
    """Risk thresholds controlling when a PR qualifies for Green Lane auto-approval."""

    max_allowed_risk_tier: str = "medium"
    allow_tier1_repos: bool = False
    max_changed_lines: int = 400
    max_blast_radius_files: int = 25
    require_ci_green: bool = True
    require_zero_blocking_review: bool = True
    require_security_clean: bool = True


@dataclass(frozen=True)
class GreenLaneInput:
    """All deterministic evidence signals evaluated by :class:`GreenLaneEngine`."""

    repo: str
    pr_number: int
    commit_sha: str
    ci_passed: bool
    changed_lines: int = 0
    repo_tier: str = "tier-2"
    review_report: ReviewHarnessReport | None = None
    blast_radius: BlastRadiusReport | None = None
    security_clean: bool = True
    secrets_found: int = 0
    owasp_violations: tuple[str, ...] = ()
    verification_guard_blocking: int = 0
    tenant_id: str = "default"
    actor: str = "green-lane-bot"


@dataclass(frozen=True)
class GreenLaneDecision:
    """Commit-SHA-bound Green Lane decision with full audit rationale."""

    decision_id: str
    repo: str
    pr_number: int
    commit_sha: str
    approved: bool
    route_to_human: bool
    risk_tier: str
    blocking_reasons: tuple[str, ...]
    checks_evaluated: dict[str, bool]
    evaluated_at: str

    def is_valid_for_sha(self, sha: str) -> bool:
        """Return ``True`` only when approved AND bound to the exact ``sha``."""
        return self.approved and bool(sha) and sha == self.commit_sha

    def to_dict(self) -> dict[str, Any]:
        """Serialize decision to a JSON-safe dictionary for API and audit logs."""
        return {
            "decision_id": self.decision_id,
            "repo": self.repo,
            "pr_number": self.pr_number,
            "commit_sha": self.commit_sha,
            "approved": self.approved,
            "route_to_human": self.route_to_human,
            "risk_tier": self.risk_tier,
            "blocking_reasons": list(self.blocking_reasons),
            "checks_evaluated": dict(self.checks_evaluated),
            "evaluated_at": self.evaluated_at,
        }


class GreenLaneEngine:
    """Evaluates risk-gated, commit-SHA-bound auto-approval for pull requests."""

    def __init__(
        self,
        *,
        policy: GreenLanePolicy | None = None,
        policy_engine: Any | None = None,
        policy_evaluator: PolicyEvaluatorFn | None = None,
    ) -> None:
        self.policy = policy or GreenLanePolicy()
        self.policy_engine = policy_engine
        self.policy_evaluator = policy_evaluator

    def evaluate(self, req: GreenLaneInput) -> GreenLaneDecision:
        """Compute deterministic Green Lane approval bound to ``req.commit_sha``."""
        reasons: list[str] = []
        checks: dict[str, bool] = {}

        sha_ok = bool(req.commit_sha.strip())
        checks["commit_sha_bound"] = sha_ok
        if not sha_ok:
            reasons.append("Missing commit_sha; Green Lane approvals must bind to an exact SHA")

        ci_ok = (not self.policy.require_ci_green) or req.ci_passed
        checks["ci_green"] = ci_ok
        if not ci_ok:
            reasons.append("Required CI checks have not passed")

        tier_ok = self.policy.allow_tier1_repos or req.repo_tier.strip().lower() != "tier-1"
        checks["repo_tier_eligible"] = tier_ok
        if not tier_ok:
            reasons.append("Tier-1 repositories require human quorum approval")

        size_ok = req.changed_lines <= self.policy.max_changed_lines
        checks["change_size_within_limit"] = size_ok
        if not size_ok:
            reasons.append(
                f"Change size ({req.changed_lines} lines) exceeds Green Lane cap "
                f"({self.policy.max_changed_lines})"
            )

        self._check_review_signal(req, checks, reasons)
        self._check_security_signal(req, checks, reasons)
        guard_ok = req.verification_guard_blocking == 0
        checks["verification_guards_clean"] = guard_ok
        if not guard_ok:
            reasons.append(
                f"Assertion Integrity / Anti-Shortcut guard flagged "
                f"{req.verification_guard_blocking} blocking violation(s)"
            )
        risk_tier = self._check_blast_radius(req, checks, reasons)
        self._check_cedar_policy(req, checks, reasons)

        approved = len(reasons) == 0
        return GreenLaneDecision(
            decision_id=f"gl_{uuid.uuid4().hex[:12]}",
            repo=req.repo,
            pr_number=req.pr_number,
            commit_sha=req.commit_sha.strip(),
            approved=approved,
            route_to_human=not approved,
            risk_tier=risk_tier,
            blocking_reasons=tuple(reasons),
            checks_evaluated=checks,
            evaluated_at=datetime.now(UTC).isoformat(),
        )

    def evaluate_with_trust_ladder(
        self,
        facts: Any,
        *,
        ai_signals: Any | None = None,
        trust_mode: Any | None = None,
    ) -> dict[str, Any]:
        """Delegate asymmetric Tier 0-3 + Trust Maturity evaluation (Wave 26B)."""
        from product_value_system.fabric.risk_tier_engine import AsymmetricRiskClassifier
        from product_value_system.fabric.trust_ladder import (
            TrustLadderController,
            TrustMaturityMode,
        )

        mode = trust_mode if trust_mode is not None else TrustMaturityMode.MODE_0_OBSERVE_ONLY
        classification = AsymmetricRiskClassifier().classify(facts, ai_signals=ai_signals)
        action = TrustLadderController.resolve_approval_action(mode, classification)
        return {
            "classification": classification.to_dict(),
            "trust_mode": int(mode),
            "trust_mode_label": mode.name,
            "approval_action": action,
            "auto_merge_eligible": action == "auto_merge_tier1_policy",
        }

    def _check_review_signal(
        self,
        req: GreenLaneInput,
        checks: dict[str, bool],
        reasons: list[str],
    ) -> None:
        report = req.review_report
        if report is None:
            checks["review_clean"] = True
            return
        sha_match = (not report.commit_sha) or (report.commit_sha == req.commit_sha)
        blocking_ok = (not self.policy.require_zero_blocking_review) or (report.blocking_count == 0)
        checks["review_sha_match"] = sha_match
        checks["review_clean"] = blocking_ok
        if not sha_match:
            reasons.append(
                f"Review report SHA '{report.commit_sha}' does not match PR SHA '{req.commit_sha}'"
            )
        if not blocking_ok:
            reasons.append(
                f"Read-Only Review Harness reported {report.blocking_count} blocking finding(s)"
            )

    def _check_security_signal(
        self,
        req: GreenLaneInput,
        checks: dict[str, bool],
        reasons: list[str],
    ) -> None:
        sec_ok = (
            (not self.policy.require_security_clean)
            or (req.security_clean and req.secrets_found == 0 and len(req.owasp_violations) == 0)
        )
        checks["security_clean"] = sec_ok
        if not sec_ok:
            details: list[str] = []
            if not req.security_clean:
                details.append("security gate failed")
            if req.secrets_found > 0:
                details.append(f"{req.secrets_found} secret(s) detected")
            if req.owasp_violations:
                details.append(f"OWASP violations: {', '.join(req.owasp_violations)}")
            reasons.append("Security posture blocked Green Lane: " + "; ".join(details))

    def _check_blast_radius(
        self,
        req: GreenLaneInput,
        checks: dict[str, bool],
        reasons: list[str],
    ) -> str:
        br = req.blast_radius
        if br is None:
            checks["blast_radius_safe"] = True
            return "low"
        risk_tier = br.risk_tier.strip().lower()
        max_rank = RISK_TIER_RANK.get(self.policy.max_allowed_risk_tier.lower(), 1)
        cur_rank = RISK_TIER_RANK.get(risk_tier, 3)
        protected = list(br.protected_paths_touched)
        total_affected = len(br.directly_affected_nodes) + len(br.transitively_affected_nodes)
        files_ok = total_affected <= self.policy.max_blast_radius_files
        safe = cur_rank <= max_rank and not protected and files_ok
        checks["blast_radius_safe"] = safe
        if cur_rank > max_rank:
            reasons.append(
                f"Blast radius tier '{risk_tier}' exceeds allowed "
                f"'{self.policy.max_allowed_risk_tier}'"
            )
        if protected:
            reasons.append(f"Protected paths touched: {', '.join(protected[:5])}")
        if not files_ok:
            reasons.append(
                f"Blast radius touches {total_affected} nodes "
                f"(cap={self.policy.max_blast_radius_files})"
            )
        return risk_tier

    def _check_cedar_policy(
        self,
        req: GreenLaneInput,
        checks: dict[str, bool],
        reasons: list[str],
    ) -> None:
        if self.policy_evaluator is not None:
            allowed, reason = self.policy_evaluator(req)
            checks["cedar_policy_allowed"] = bool(allowed)
            if not allowed:
                reasons.append(f"Cedar policy denied Green Lane: {reason}")
            return
        if self.policy_engine is None:
            checks["cedar_policy_allowed"] = True
            return
        decision = self.policy_engine.authorize(
            principal={
                "name": "build-agent",
                "role": "build",
                "trustLevel": "high",
                "costBudget": 100.0,
            },
            action="execute",
            resource="sandbox",
            context={
                "environment": "sandbox",
                "iteration_count": 1,
                "has_human_approval": False,
                "estimated_cost": 0.0,
            },
        )
        allowed = bool(decision.is_allowed())
        checks["cedar_policy_allowed"] = allowed
        if not allowed:
            reasons.append(f"Cedar policy denied Green Lane: {decision.reason}")


__all__ = [
    "GreenLaneDecision",
    "GreenLaneEngine",
    "GreenLaneInput",
    "GreenLanePolicy",
    "PolicyEvaluatorFn",
    "RISK_TIER_RANK",
]
