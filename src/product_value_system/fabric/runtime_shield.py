"""Parallel Runtime Containment Shield Registry (Wave 26A — eBPF / WAF Live Shielding).

Decouples immediate exposure containment (MTTD + Time-to-Contain in minutes) from
rushed production code patches by managing cryptographically signed compensating
controls (eBPF Tetragon/Falco, WAF virtual patches, API Gateway rules, feature-flag
kill switches) through a safe lifecycle:
``draft -> log_and_pass -> enforce -> retired_after_patch``.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from product_value_system.compliance.signing import AuditSigner, generate_signing_key

ShieldTechnology = Literal[
    "ebpf_tetragon",
    "ebpf_falco",
    "waf_virtual_patch",
    "api_gateway_rule",
    "feature_flag_kill",
]
ShieldLifecycleStage = Literal[
    "draft",
    "log_and_pass",
    "enforce",
    "retired_after_patch",
]

_ALLOWED_TRANSITIONS: dict[ShieldLifecycleStage, frozenset[ShieldLifecycleStage]] = {
    "draft": frozenset({"log_and_pass"}),
    "log_and_pass": frozenset({"enforce", "retired_after_patch"}),
    "enforce": frozenset({"retired_after_patch", "log_and_pass"}),
    "retired_after_patch": frozenset(),
}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _parse_iso(ts: str) -> datetime:
    parsed = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


@dataclass
class RuntimeShieldPolicy:
    """Cryptographically signed runtime compensating control for an active exposure."""

    shield_id: str
    tenant_id: str
    finding_id: str
    repo: str
    service_name: str
    technology: ShieldTechnology
    stage: ShieldLifecycleStage
    rule_spec: dict[str, Any]
    detected_at: str
    contained_at: str | None = None
    time_to_contain_minutes: float | None = None
    created_by: str = "secops-controller"
    updated_at: str = field(default_factory=_now_iso)
    signature_hmac: str = ""
    key_fingerprint: str = ""
    retired_by_commit_sha: str = ""

    def signable_payload(self) -> dict[str, Any]:
        """Return canonical signable fields for cryptographic policy integrity."""
        return {
            "shield_id": self.shield_id,
            "tenant_id": self.tenant_id,
            "finding_id": self.finding_id,
            "repo": self.repo,
            "service_name": self.service_name,
            "technology": self.technology,
            "stage": self.stage,
            "rule_spec": self.rule_spec,
            "detected_at": self.detected_at,
            "retired_by_commit_sha": self.retired_by_commit_sha,
        }

    def to_dict(self) -> dict[str, Any]:
        """Serialize runtime shield policy to a JSON-safe dictionary."""
        return {
            "shield_id": self.shield_id,
            "tenant_id": self.tenant_id,
            "finding_id": self.finding_id,
            "repo": self.repo,
            "service_name": self.service_name,
            "technology": self.technology,
            "stage": self.stage,
            "rule_spec": dict(self.rule_spec),
            "detected_at": self.detected_at,
            "contained_at": self.contained_at,
            "time_to_contain_minutes": (
                round(self.time_to_contain_minutes, 2)
                if self.time_to_contain_minutes is not None
                else None
            ),
            "created_by": self.created_by,
            "updated_at": self.updated_at,
            "signature_hmac": self.signature_hmac,
            "key_fingerprint": self.key_fingerprint,
            "retired_by_commit_sha": self.retired_by_commit_sha,
        }


class RuntimeShieldController:
    """Signs, stages, promotes, and retires live runtime containment shields."""

    def __init__(self, *, signer: AuditSigner | None = None) -> None:
        self._signer = signer or AuditSigner(generate_signing_key(32))
        self._policies: dict[str, RuntimeShieldPolicy] = {}

    def create_shield(
        self,
        *,
        tenant_id: str,
        finding_id: str,
        repo: str,
        service_name: str,
        technology: ShieldTechnology,
        rule_spec: dict[str, Any],
        detected_at: str | None = None,
        created_by: str = "secops-controller",
        initial_stage: ShieldLifecycleStage = "log_and_pass",
    ) -> RuntimeShieldPolicy:
        """Create and sign a runtime containment shield (defaults to ``log_and_pass``)."""
        if initial_stage not in {"draft", "log_and_pass"}:
            raise ValueError(
                "New runtime shields must start in 'draft' or 'log_and_pass' before 'enforce'"
            )
        policy = RuntimeShieldPolicy(
            shield_id=f"shld_{uuid.uuid4().hex[:10]}",
            tenant_id=tenant_id,
            finding_id=finding_id,
            repo=repo,
            service_name=service_name,
            technology=technology,
            stage=initial_stage,
            rule_spec=dict(rule_spec),
            detected_at=detected_at or _now_iso(),
            created_by=created_by,
        )
        self._sign(policy)
        self._policies[policy.shield_id] = policy
        return policy

    def _sign(self, policy: RuntimeShieldPolicy) -> None:
        policy.updated_at = _now_iso()
        policy.signature_hmac = self._signer.sign(policy.signable_payload())
        policy.key_fingerprint = self._signer.key_fingerprint

    def verify_signature(self, policy: RuntimeShieldPolicy) -> bool:
        """Verify cryptographic signature over ``policy`` in constant time."""
        return self._signer.verify(policy.signable_payload(), policy.signature_hmac)

    def transition(
        self,
        shield_id: str,
        target_stage: ShieldLifecycleStage,
        *,
        emergency_kev_override: bool = False,
        retired_by_commit_sha: str = "",
        now_iso: str | None = None,
    ) -> RuntimeShieldPolicy:
        """Transition a runtime shield stage with fail-closed lifecycle enforcement."""
        policy = self._policies.get(shield_id)
        if policy is None:
            raise KeyError(f"Runtime shield not found: {shield_id}")
        allowed = _ALLOWED_TRANSITIONS[policy.stage]
        allow_emergency = (
            emergency_kev_override and policy.stage == "draft" and target_stage == "enforce"
        )
        if target_stage not in allowed and not allow_emergency:
            raise ValueError(
                f"Invalid shield transition '{policy.stage}' -> '{target_stage}'"
            )

        ts = now_iso or _now_iso()
        policy.stage = target_stage
        if target_stage == "enforce" and policy.contained_at is None:
            policy.contained_at = ts
            delta = (_parse_iso(ts) - _parse_iso(policy.detected_at)).total_seconds() / 60.0
            policy.time_to_contain_minutes = max(0.0, delta)
        if target_stage == "retired_after_patch":
            if not retired_by_commit_sha.strip():
                raise ValueError(
                    "Retiring a runtime shield requires the verified patching commit_sha"
                )
            policy.retired_by_commit_sha = retired_by_commit_sha.strip()
        self._sign(policy)
        return policy

    def list_policies(self, tenant_id: str | None = None) -> list[RuntimeShieldPolicy]:
        """Return all registered shields optionally filtered by tenant."""
        items = list(self._policies.values())
        if tenant_id is not None:
            items = [p for p in items if p.tenant_id == tenant_id]
        return items

    def metrics_summary(self, tenant_id: str | None = None) -> dict[str, Any]:
        """Compute active runtime containment and median time-to-contain metrics."""
        policies = self.list_policies(tenant_id=tenant_id)
        enforced = [p for p in policies if p.stage == "enforce"]
        log_only = [p for p in policies if p.stage == "log_and_pass"]
        retired = [p for p in policies if p.stage == "retired_after_patch"]
        ttc_values = sorted(
            p.time_to_contain_minutes
            for p in policies
            if p.time_to_contain_minutes is not None
        )
        median_ttc = (
            ttc_values[len(ttc_values) // 2] if ttc_values else None
        )
        return {
            "total_shields": len(policies),
            "enforced_count": len(enforced),
            "log_and_pass_count": len(log_only),
            "retired_count": len(retired),
            "median_time_to_contain_minutes": (
                round(median_ttc, 2) if median_ttc is not None else None
            ),
        }


__all__ = [
    "RuntimeShieldController",
    "RuntimeShieldPolicy",
    "ShieldLifecycleStage",
    "ShieldTechnology",
]
