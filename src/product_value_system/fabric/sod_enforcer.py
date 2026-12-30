"""Four-Role Cryptographic Segregation of Duties (SoD) Enforcer (Wave 26B).

Enforces banking regulatory Segregation of Duties (CMN 4.893/2021, CMN 5.274/2025,
BCB 538/2025, SOX ITGC, PCI-DSS, ISO/IEC 27001 A.5.3 & A.8.32) across four
cryptographically distinct identities:
1. ``Requester`` (campaign owner / engineer who triggered the agent — treated as author)
2. ``Implementer`` (dedicated AI agent service identity — never personal dev account;
   forbidden from approving, merging, or deploying)
3. ``Independent Approver(s)`` (1 Code Owner in Tier 2; mandatory Four-Eyes of 2 distinct
   humans — Code Owner + AppSec/Domain Specialist — in Tier 3)
4. ``Deployer`` (CI/CD workload identity deploying only exact verified+approved SHA)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from product_value_system.fabric.risk_tier_engine import PRRiskTier

ApproverRole = Literal["code_owner", "appsec", "domain_specialist", "policy_engine"]


def _now_utc_iso() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True)
class ApproverAttestation:
    """Single human or formal-policy approval attestation bound to an exact commit SHA."""

    approver_id: str
    role: ApproverRole
    commit_sha: str
    is_human: bool = True
    review_findings_acknowledged: bool = True
    approved_at: str = field(default_factory=_now_utc_iso)
    comment: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize approver attestation to a JSON-safe dictionary."""
        return {
            "approver_id": self.approver_id,
            "role": self.role,
            "commit_sha": self.commit_sha,
            "is_human": self.is_human,
            "review_findings_acknowledged": self.review_findings_acknowledged,
            "approved_at": self.approved_at,
            "comment": self.comment,
        }


@dataclass(frozen=True)
class FourRoleIdentitySet:
    """All four governance identities participating in a PR-to-Prod transition."""

    requester_id: str
    implementer_agent_id: str
    commit_sha: str
    verified_commit_sha: str
    implementer_is_service_identity: bool = True
    approvers: tuple[ApproverAttestation, ...] = ()
    deployer_workload_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize four-role identity set to a JSON-safe dictionary."""
        return {
            "requester_id": self.requester_id,
            "implementer_agent_id": self.implementer_agent_id,
            "implementer_is_service_identity": self.implementer_is_service_identity,
            "commit_sha": self.commit_sha,
            "verified_commit_sha": self.verified_commit_sha,
            "approvers": [a.to_dict() for a in self.approvers],
            "deployer_workload_id": self.deployer_workload_id,
        }


@dataclass(frozen=True)
class SoDDecision:
    """Audit verdict emitted by :class:`SegregationOfDutiesEnforcer`."""

    compliant: bool
    risk_tier: PRRiskTier
    violations: tuple[str, ...]
    distinct_human_approvers: tuple[str, ...]
    four_eyes_satisfied: bool
    can_deploy: bool
    evaluated_at: str = field(default_factory=_now_utc_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize SoD verdict to a JSON-safe dictionary."""
        return {
            "compliant": self.compliant,
            "risk_tier": int(self.risk_tier),
            "risk_tier_label": self.risk_tier.name,
            "violations": list(self.violations),
            "distinct_human_approvers": list(self.distinct_human_approvers),
            "four_eyes_satisfied": self.four_eyes_satisfied,
            "can_deploy": self.can_deploy,
            "evaluated_at": self.evaluated_at,
        }


class SegregationOfDutiesEnforcer:
    """Validates strict 4-role cryptographic Segregation of Duties across Tiers 0-3."""

    @staticmethod
    def _validate_identity_hygiene(identities: FourRoleIdentitySet) -> list[str]:
        violations: list[str] = []
        req = identities.requester_id.strip()
        imp = identities.implementer_agent_id.strip()
        if not req:
            violations.append("Missing Requester identity (campaign owner / triggering engineer)")
        if not imp:
            violations.append("Missing Implementer agent service identity")
        if not identities.implementer_is_service_identity:
            violations.append(
                "Implementer agent must use a dedicated service identity, never a personal account"
            )
        if req and imp and req.lower() == imp.lower():
            violations.append("Requester and Implementer identities must be distinct")
        if not identities.commit_sha.strip():
            violations.append("Missing commit_sha for SHA-bound SoD enforcement")
        elif identities.verified_commit_sha != identities.commit_sha:
            violations.append(
                f"Verified SHA '{identities.verified_commit_sha}' does not match head "
                f"'{identities.commit_sha}'"
            )
        return violations

    @staticmethod
    def _validate_approvers(
        identities: FourRoleIdentitySet,
    ) -> tuple[list[ApproverAttestation], list[str]]:
        violations: list[str] = []
        valid_human: list[ApproverAttestation] = []
        forbidden = {
            identities.requester_id.strip().lower(),
            identities.implementer_agent_id.strip().lower(),
        }
        seen_ids: set[str] = set()
        for att in identities.approvers:
            aid = att.approver_id.strip()
            low = aid.lower()
            if att.commit_sha != identities.commit_sha:
                violations.append(
                    f"Approver '{aid}' signed stale SHA '{att.commit_sha}' != "
                    f"'{identities.commit_sha}'"
                )
                continue
            if low in forbidden:
                violations.append(
                    f"SoD violation: Requester/Implementer '{aid}' cannot approve own PR"
                )
                continue
            if not att.review_findings_acknowledged:
                violations.append(
                    f"Approver '{aid}' did not acknowledge presented AI/PoV review findings"
                )
                continue
            if att.is_human and low not in seen_ids:
                seen_ids.add(low)
                valid_human.append(att)
        return valid_human, violations

    @staticmethod
    def _validate_tier_quorum(
        risk_tier: PRRiskTier,
        valid_human: list[ApproverAttestation],
        all_approvers: tuple[ApproverAttestation, ...],
        *,
        allow_tier1_policy_automerge: bool,
    ) -> tuple[bool, list[str]]:
        violations: list[str] = []
        roles = {a.role for a in valid_human}
        has_specialist = bool(roles & {"appsec", "domain_specialist"})
        four_eyes = len(valid_human) >= 2 and ("code_owner" in roles) and has_specialist

        if risk_tier == PRRiskTier.TIER_3_CORE_REGULATED:
            if not four_eyes:
                violations.append(
                    "Tier-3 Core/Regulated PR mandates Four-Eyes: >=2 distinct independent "
                    "human approvers (Code Owner + AppSec/Domain Specialist)"
                )
        elif risk_tier == PRRiskTier.TIER_2_STANDARD_PROD:
            if len(valid_human) < 1 or "code_owner" not in roles:
                violations.append(
                    "Tier-2 Production PR requires at least 1 independent human Code Owner"
                )
        elif risk_tier == PRRiskTier.TIER_1_LOW_DETERMINISTIC:
            has_policy = any(a.role == "policy_engine" and not a.is_human for a in all_approvers)
            if len(valid_human) < 1 and not (allow_tier1_policy_automerge and has_policy):
                violations.append(
                    "Tier-1 PR requires 1 human approver or Mode>=2 formal policy attestation"
                )
        return four_eyes, violations

    @staticmethod
    def _validate_deployer(
        identities: FourRoleIdentitySet,
        human_approver_ids: set[str],
    ) -> list[str]:
        dep = identities.deployer_workload_id.strip()
        if not dep:
            return []
        low = dep.lower()
        forbidden = {
            identities.requester_id.strip().lower(),
            identities.implementer_agent_id.strip().lower(),
            *human_approver_ids,
        }
        if low in forbidden:
            return [
                f"SoD violation: Deployer workload '{dep}' must be distinct from "
                "Requester, Implementer, and Approvers"
            ]
        return []

    @classmethod
    def evaluate(
        cls,
        identities: FourRoleIdentitySet,
        *,
        risk_tier: PRRiskTier,
        allow_tier1_policy_automerge: bool = False,
    ) -> SoDDecision:
        """Verify 4-role Segregation of Duties compliance for ``identities``."""
        violations = cls._validate_identity_hygiene(identities)
        valid_human, approver_violations = cls._validate_approvers(identities)
        violations.extend(approver_violations)

        four_eyes, quorum_violations = cls._validate_tier_quorum(
            risk_tier,
            valid_human,
            identities.approvers,
            allow_tier1_policy_automerge=allow_tier1_policy_automerge,
        )
        violations.extend(quorum_violations)

        human_ids = {a.approver_id.strip().lower() for a in valid_human}
        violations.extend(cls._validate_deployer(identities, human_ids))

        compliant = len(violations) == 0
        can_deploy = compliant and bool(identities.deployer_workload_id.strip())
        return SoDDecision(
            compliant=compliant,
            risk_tier=risk_tier,
            violations=tuple(violations),
            distinct_human_approvers=tuple(a.approver_id for a in valid_human),
            four_eyes_satisfied=four_eyes,
            can_deploy=can_deploy,
        )


__all__ = [
    "ApproverAttestation",
    "ApproverRole",
    "FourRoleIdentitySet",
    "SegregationOfDutiesEnforcer",
    "SoDDecision",
]
