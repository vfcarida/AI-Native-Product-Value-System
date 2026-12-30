"""Cryptographic 5-Link in-toto/SLSA PR-to-Prod Attestation Chain (Wave 26D).

Generates tamper-evident, HMAC-SHA256-signed ``in-toto`` Statement v1 attestations
linking all five regulatory stages to one exact ``commit_sha``:
1. **Intention**: scanner/Mythos finding ID, CWE/CVE, asymmetric risk tier, campaign owner
2. **Provenance**: agent service identity, model version, human requester, session log hash
3. **Verification**: PoV 3-gate digest, fail-closed Readiness, Read-Only Test Lock, Pact
4. **Approval**: independent human approver(s), 4-role SoD verdict, presented AI findings
5. **Release & Rollback**: container/artifact SHA-256 digest, deployer workload, ACA verdict

Includes 5-year WORM retention metadata (``retain_until = created_at + 5y``) aligned
with BACEN CMN 4.893/2021, CMN 5.274/2025, BCB 538/2025, SOX ITGC, PCI-DSS 6.4,
ISO/IEC 27001 A.5.3/A.8.32, and EU DORA.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from product_value_system.compliance.signing import (
    AuditSigner,
    canonicalize_payload,
    generate_signing_key,
)

IN_TOTO_STATEMENT_TYPE = "https://in-toto.io/Statement/v1"
PVS_PR_PREDICATE_TYPE = "https://pvs.dev/attestations/pr-governance/v1"
DEFAULT_REGULATORY_FRAMEWORKS: tuple[str, ...] = (
    "CMN-4893-2021",
    "CMN-5274-2025",
    "BCB-538-2025",
    "SOX-ITGC",
    "PCI-DSS-6.4",
    "ISO-27001-A5.3-A8.32",
    "EU-DORA",
)


def _now_utc() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class PRAttestationBundle:
    """Immutable 5-link in-toto/SLSA attestation bundle bound to one commit SHA."""

    attestation_id: str
    tenant_id: str
    repo: str
    pr_number: int
    commit_sha: str
    link_1_intention: dict[str, Any]
    link_2_provenance: dict[str, Any]
    link_3_verification: dict[str, Any]
    link_4_approval: dict[str, Any]
    link_5_release: dict[str, Any]
    created_at: str
    retain_until: str
    retention_years: int = 5
    regulatory_frameworks: tuple[str, ...] = DEFAULT_REGULATORY_FRAMEWORKS
    bundle_sha256: str = ""
    signature_hmac: str = ""
    key_fingerprint: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_in_toto_statement(self) -> dict[str, Any]:
        """Render canonical ``in-toto`` Statement v1 payload for signing or export."""
        return {
            "_type": IN_TOTO_STATEMENT_TYPE,
            "predicateType": PVS_PR_PREDICATE_TYPE,
            "subject": [
                {
                    "name": f"{self.repo}#pr-{self.pr_number}",
                    "digest": {"gitCommit": self.commit_sha},
                }
            ],
            "predicate": {
                "attestation_id": self.attestation_id,
                "tenant_id": self.tenant_id,
                "repo": self.repo,
                "pr_number": self.pr_number,
                "commit_sha": self.commit_sha,
                "links": {
                    "1_intention": self.link_1_intention,
                    "2_provenance": self.link_2_provenance,
                    "3_verification": self.link_3_verification,
                    "4_approval": self.link_4_approval,
                    "5_release": self.link_5_release,
                },
                "worm_retention": {
                    "retention_years": self.retention_years,
                    "created_at": self.created_at,
                    "retain_until": self.retain_until,
                    "regulatory_frameworks": list(self.regulatory_frameworks),
                },
            },
        }

    def to_dict(self) -> dict[str, Any]:
        """Serialize complete signed attestation bundle to a JSON-safe dictionary."""
        return {
            "attestation_id": self.attestation_id,
            "tenant_id": self.tenant_id,
            "repo": self.repo,
            "pr_number": self.pr_number,
            "commit_sha": self.commit_sha,
            "created_at": self.created_at,
            "retain_until": self.retain_until,
            "retention_years": self.retention_years,
            "regulatory_frameworks": list(self.regulatory_frameworks),
            "bundle_sha256": self.bundle_sha256,
            "signature_hmac": self.signature_hmac,
            "key_fingerprint": self.key_fingerprint,
            "in_toto_statement": self.to_in_toto_statement(),
        }


class PRAttestationIssuer:
    """Issues and verifies tamper-evident 5-link PR-to-Prod attestation bundles."""

    def __init__(self, *, signer: AuditSigner | None = None) -> None:
        self._signer = signer or AuditSigner(generate_signing_key(32))

    def issue(
        self,
        *,
        tenant_id: str,
        repo: str,
        pr_number: int,
        commit_sha: str,
        intention: Mapping[str, Any],
        provenance: Mapping[str, Any],
        verification: Mapping[str, Any],
        approval: Mapping[str, Any],
        release: Mapping[str, Any],
        retention_years: int = 5,
    ) -> PRAttestationBundle:
        """Issue a signed 5-link attestation verifying cross-link ``commit_sha`` binding."""
        clean_sha = commit_sha.strip()
        if not clean_sha:
            raise ValueError("Cannot issue PR attestation without commit_sha")

        link_3 = {
            **dict(verification),
            "commit_sha": str(verification.get("commit_sha") or clean_sha),
        }
        link_4 = {
            **dict(approval),
            "commit_sha": str(approval.get("commit_sha") or clean_sha),
        }
        link_5 = {
            **dict(release),
            "commit_sha": str(release.get("commit_sha") or clean_sha),
        }
        for label, link in (("verification", link_3), ("approval", link_4), ("release", link_5)):
            if link["commit_sha"] != clean_sha:
                raise ValueError(
                    f"Cross-link SHA mismatch in '{label}': {link['commit_sha']} != {clean_sha}"
                )

        now = _now_utc()
        years = max(5, int(retention_years))
        retain_until = (now + timedelta(days=365 * years + (years // 4))).isoformat()
        draft = PRAttestationBundle(
            attestation_id=f"att_{uuid.uuid4().hex[:12]}",
            tenant_id=tenant_id,
            repo=repo,
            pr_number=pr_number,
            commit_sha=clean_sha,
            link_1_intention=dict(intention),
            link_2_provenance=dict(provenance),
            link_3_verification=link_3,
            link_4_approval=link_4,
            link_5_release=link_5,
            created_at=now.isoformat(),
            retain_until=retain_until,
            retention_years=years,
        )
        statement = draft.to_in_toto_statement()
        digest = hashlib.sha256(canonicalize_payload(statement)).hexdigest()
        sig = self._signer.sign(statement)
        return PRAttestationBundle(
            attestation_id=draft.attestation_id,
            tenant_id=draft.tenant_id,
            repo=draft.repo,
            pr_number=draft.pr_number,
            commit_sha=draft.commit_sha,
            link_1_intention=draft.link_1_intention,
            link_2_provenance=draft.link_2_provenance,
            link_3_verification=draft.link_3_verification,
            link_4_approval=draft.link_4_approval,
            link_5_release=draft.link_5_release,
            created_at=draft.created_at,
            retain_until=draft.retain_until,
            retention_years=draft.retention_years,
            regulatory_frameworks=draft.regulatory_frameworks,
            bundle_sha256=digest,
            signature_hmac=sig,
            key_fingerprint=self._signer.key_fingerprint,
        )

    def verify(self, bundle: PRAttestationBundle) -> tuple[bool, tuple[str, ...]]:
        """Verify HMAC signature, SHA-256 digest, 5-year WORM floor, and cross-link SHAs."""
        errors: list[str] = []
        statement = bundle.to_in_toto_statement()
        expected_digest = hashlib.sha256(canonicalize_payload(statement)).hexdigest()
        if bundle.bundle_sha256 != expected_digest:
            errors.append("Bundle SHA-256 digest mismatch (possible payload tampering)")
        if not self._signer.verify(statement, bundle.signature_hmac):
            errors.append("HMAC-SHA256 attestation signature verification failed")
        if bundle.retention_years < 5:
            errors.append("Retention period below BACEN CMN 4.893/5.274 minimum of 5 years")

        for name, link in (
            ("verification", bundle.link_3_verification),
            ("approval", bundle.link_4_approval),
            ("release", bundle.link_5_release),
        ):
            if str(link.get("commit_sha", "")) != bundle.commit_sha:
                errors.append(f"Cross-link commit_sha mismatch in {name} link")
        return len(errors) == 0, tuple(errors)


__all__ = [
    "DEFAULT_REGULATORY_FRAMEWORKS",
    "IN_TOTO_STATEMENT_TYPE",
    "PRAttestationBundle",
    "PRAttestationIssuer",
    "PVS_PR_PREDICATE_TYPE",
]
