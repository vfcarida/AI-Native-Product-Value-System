"""Multi-tenant SQLite & PostgreSQL 16 RLS store for Wave 26 PR Governance (v7.4.0).

Persists the five Wave 26 tenant-scoped governance tables:
- ``pr_remediation_intake`` (Gate 1 findings + runtime containment shields)
- ``pr_governance_decisions`` (Gate 2-5 asymmetric risk, PoV, readiness, SoD decisions)
- ``repo_trust_maturity`` (Mode 0..3 incremental trust ladder & circuit breakers)
- ``pr_attestation_ledger`` (5-link signed in-toto/SLSA bundles with 5-year retention)
- ``fleet_rollout_waves`` (Gate 6 multi-repo canary waves & Mann-Whitney/Welch ACA)

Offloads all blocking ``sqlite3`` calls via ``asyncio.to_thread`` protected by a
``threading.RLock`` and uses ``SET LOCAL app.current_tenant`` in PostgreSQL ``asyncpg``
transactions for strict multi-tenant RLS isolation.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from product_value_system.compliance.pr_attestation import PRAttestationIssuer
from product_value_system.compliance.signing import AuditSigner


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _parse_json(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    return {}


_SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS pr_remediation_intake (
    record_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    repo TEXT NOT NULL,
    disposition_or_stage TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pr_intake_tenant ON pr_remediation_intake(tenant_id, kind);

CREATE TABLE IF NOT EXISTS pr_governance_decisions (
    decision_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    repo TEXT NOT NULL,
    pr_number INTEGER NOT NULL,
    commit_sha TEXT NOT NULL,
    final_tier INTEGER NOT NULL,
    approval_status TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pr_dec_tenant ON pr_governance_decisions(tenant_id, final_tier);

CREATE TABLE IF NOT EXISTS repo_trust_maturity (
    repo_key TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    repo TEXT NOT NULL,
    trust_mode INTEGER NOT NULL,
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_repo_trust_tenant ON repo_trust_maturity(tenant_id, repo);

CREATE TABLE IF NOT EXISTS pr_attestation_ledger (
    attestation_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    repo TEXT NOT NULL,
    pr_number INTEGER NOT NULL,
    commit_sha TEXT NOT NULL,
    retain_until TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pr_att_tenant ON pr_attestation_ledger(tenant_id, repo);

CREATE TABLE IF NOT EXISTS fleet_rollout_waves (
    wave_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    campaign_id TEXT NOT NULL,
    wave_index INTEGER NOT NULL,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_fleet_waves_tenant ON fleet_rollout_waves(tenant_id, campaign_id);
"""


def _build_seed_bundle(
    tenant_id: str, issuer: PRAttestationIssuer
) -> dict[str, list[dict[str, Any]]]:
    """Build curated banking-scale Wave 26 demonstration records for a fresh tenant."""
    now = _now_iso()
    shield_signer = AuditSigner(f"pvs-wave26-seed-key-{tenant_id}-00001".encode())
    shield_id = f"shld_{tenant_id[:6]}_pix01"
    shield_signable = {
        "shield_id": shield_id,
        "tenant_id": tenant_id,
        "finding_id": "mythos-2026-pix-001",
        "repo": "bank/pix-gateway",
        "service_name": "pix-gateway",
        "technology": "ebpf_tetragon",
        "stage": "enforce",
        "rule_spec": {"block_syscall": "execve", "waf_rule": "sqli-strict-pix-v3"},
        "detected_at": "2026-12-30T10:00:00+00:00",
        "retired_by_commit_sha": "",
    }
    shield_payload = {
        **shield_signable,
        "contained_at": "2026-12-30T10:09:00+00:00",
        "time_to_contain_minutes": 9.0,
        "created_by": "secops-controller",
        "updated_at": now,
        "signature_hmac": shield_signer.sign(shield_signable),
        "key_fingerprint": shield_signer.key_fingerprint,
    }

    intake_rows = [
        {
            "record_id": f"{tenant_id}:intake:mythos-t0-001",
            "kind": "finding_triage",
            "repo": "bank/reporting-batch",
            "disposition_or_stage": "tier0_deferred",
            "payload": {
                "finding_id": "mythos-t0-001",
                "scanner": "mythos-preview",
                "repo": "bank/reporting-batch",
                "team": "analytics",
                "campaign_id": "camp-q4-cve",
                "campaign_owner": "appsec-lead@bank.com",
                "severity": "high",
                "cve_id": "CVE-2026-41102",
                "epss_score": 0.018,
                "in_cisa_kev": False,
                "internet_exposed": False,
                "reachability_state": "unreachable",
                "disposition": "tier0_deferred",
                "opens_pr_candidate": False,
                "requires_runtime_shield": False,
                "reasons": [
                    "Unreachable statically and in runtime eBPF; low EPSS (0.018); zero PR opened."
                ],
                "re_evaluate_triggers": ["cve_enters_cisa_kev", "runtime_ebpf_module_loaded"],
            },
        },
        {
            "record_id": f"{tenant_id}:intake:fortify-cobol-002",
            "kind": "finding_triage",
            "repo": "bank/core-settlement-cobol",
            "disposition_or_stage": "dedicated_unanalyzed_queue",
            "payload": {
                "finding_id": "fortify-cobol-002",
                "scanner": "fortify",
                "repo": "bank/core-settlement-cobol",
                "team": "mainframe-core",
                "campaign_id": "camp-q4-cve",
                "campaign_owner": "appsec-lead@bank.com",
                "severity": "critical",
                "epss_score": 0.12,
                "in_cisa_kev": False,
                "internet_exposed": False,
                "reachability_state": "unanalyzed",
                "disposition": "dedicated_unanalyzed_queue",
                "opens_pr_candidate": False,
                "requires_runtime_shield": False,
                "reasons": [
                    "Legacy COBOL reachability is 'unanalyzed'; segregated from Tier-0 deferral."
                ],
            },
        },
        {
            "record_id": f"{tenant_id}:intake:mythos-2026-pix-001",
            "kind": "finding_triage",
            "repo": "bank/pix-gateway",
            "disposition_or_stage": "admitted_for_pov",
            "payload": {
                "finding_id": "mythos-2026-pix-001",
                "scanner": "mythos-preview",
                "repo": "bank/pix-gateway",
                "team": "payments-pix",
                "campaign_id": "camp-q4-cve",
                "campaign_owner": "appsec-lead@bank.com",
                "severity": "critical",
                "cwe_id": "CWE-89",
                "cve_id": "CVE-2026-99101",
                "epss_score": 0.94,
                "in_cisa_kev": True,
                "internet_exposed": True,
                "reachability_state": "reachable",
                "disposition": "admitted_for_pov",
                "opens_pr_candidate": True,
                "requires_runtime_shield": True,
                "sla_hours": 24,
                "reasons": [
                    "Active CISA KEV reachable in runtime eBPF; admitted for Gate 2 PoV.",
                    "Runtime eBPF Tetragon shield enforced in 9.0 min.",
                ],
            },
        },
        {
            "record_id": f"{tenant_id}:{shield_id}",
            "kind": "runtime_shield",
            "repo": "bank/pix-gateway",
            "disposition_or_stage": "enforce",
            "payload": shield_payload,
        },
    ]

    att = issuer.issue(
        tenant_id=tenant_id,
        repo="bank/internal-dev-cli",
        pr_number=412,
        commit_sha="a1b2c3d4e5f6",
        intention={
            "finding_id": "sca-bump-412",
            "scanner": "dependabot-internal-proxy",
            "risk_tier": 1,
            "campaign_owner": "platform-lead@bank.com",
        },
        provenance={
            "requester_id": "platform-lead@bank.com",
            "implementer_agent_id": "spiffe://pvs/agent/lst-openrewrite-01",
            "model_version": "deterministic-openrewrite-8.42",
        },
        verification={
            "commit_sha": "a1b2c3d4e5f6",
            "readiness_passed": True,
            "test_lock_intact": True,
            "pact_can_i_deploy": True,
        },
        approval={
            "commit_sha": "a1b2c3d4e5f6",
            "sod_compliant": True,
            "four_eyes_satisfied": False,
            "approvers": [{"approver_id": "policy-tier1-automerge", "role": "policy_engine"}],
        },
        release={
            "commit_sha": "a1b2c3d4e5f6",
            "deployer_workload_id": "spiffe://ci/github-actions-deployer",
            "artifact_digest_sha256": "sha256:" + "9" * 64,
            "canary_verdict": "promote",
        },
    )

    decisions = [
        {
            "decision_id": f"prdec_{tenant_id}_t3_pix",
            "repo": "bank/pix-gateway",
            "pr_number": 908,
            "commit_sha": "f00dbabe9081",
            "final_tier": 3,
            "approval_status": "awaiting_four_eyes",
            "payload": {
                "decision_id": f"prdec_{tenant_id}_t3_pix",
                "repo": "bank/pix-gateway",
                "pr_number": 908,
                "commit_sha": "f00dbabe9081",
                "title": "fix(pix): parameterize instant settlement lookup (CWE-89)",
                "finding_id": "mythos-2026-pix-001",
                "requester_id": "appsec-lead@bank.com",
                "implementer_agent_id": "spiffe://pvs/agent/mythos-remediator-02",
                "deployer_workload_id": "spiffe://ci/argocd-prod-deployer",
                "trust_mode": 1,
                "trust_mode_label": "MODE_1_ADVISORY",
                "approval_action": "human_four_eyes_mandatory",
                "approval_status": "awaiting_four_eyes",
                "classification": {
                    "deterministic_floor_tier": 3,
                    "deterministic_floor_label": "TIER_3_CORE_REGULATED",
                    "ai_escalation_delta": 0,
                    "final_tier": 3,
                    "final_tier_label": "TIER_3_CORE_REGULATED",
                    "incident_probability": 0.61,
                    "requires_four_eyes": True,
                    "deterministic_reasons": [
                        "Mandatory Tier-3 regulated path touched: src/pix/settlement_query.py",
                        "Mandatory Tier-3 high-risk CWE class: CWE-89",
                    ],
                    "probabilistic_escalations": [],
                    "top_risk_drivers": ["fanout_norm=0.70 (+1.02)"],
                },
                "pov": {
                    "passed": True,
                    "gates_passed": {
                        "pov_reproduced_pre_patch": True,
                        "pov_neutralized_post_patch": True,
                        "existing_suite_green": True,
                        "differential_fuzz_clean": True,
                        "sandbox_secretless": True,
                        "commit_sha_bound": True,
                    },
                },
                "readiness": {
                    "ready": True,
                    "passed_checks": [
                        "build",
                        "unit_tests",
                        "readonly_test_lock",
                        "pov_three_gate",
                        "jittest",
                        "security_pbt",
                        "pact_contracts",
                        "secondary_static_analysis",
                        "security_scan",
                    ],
                    "missing_checks": [],
                    "blocking_reasons": [],
                },
                "non_shadow": {
                    "passed": True,
                    "blocking_layers": [],
                },
                "approvers": [
                    {
                        "approver_id": "staff-pix-owner@bank.com",
                        "role": "code_owner",
                        "commit_sha": "f00dbabe9081",
                        "is_human": True,
                        "review_findings_acknowledged": True,
                        "approved_at": now,
                        "comment": "PoV verified; awaiting independent AppSec second eye.",
                    }
                ],
                "sod": {
                    "compliant": False,
                    "four_eyes_satisfied": False,
                    "violations": [
                        "Tier-3 Core/Regulated PR mandates Four-Eyes: >=2 distinct independent "
                        "human approvers (Code Owner + AppSec/Domain Specialist)"
                    ],
                },
                "attestation_id": None,
            },
        },
        {
            "decision_id": f"prdec_{tenant_id}_t1_cli",
            "repo": "bank/internal-dev-cli",
            "pr_number": 412,
            "commit_sha": "a1b2c3d4e5f6",
            "final_tier": 1,
            "approval_status": "approved_merged",
            "payload": {
                "decision_id": f"prdec_{tenant_id}_t1_cli",
                "repo": "bank/internal-dev-cli",
                "pr_number": 412,
                "commit_sha": "a1b2c3d4e5f6",
                "title": "chore(deps): bump internal proxy urllib3 patch (LST recipe)",
                "finding_id": "sca-bump-412",
                "requester_id": "platform-lead@bank.com",
                "implementer_agent_id": "spiffe://pvs/agent/lst-openrewrite-01",
                "deployer_workload_id": "spiffe://ci/github-actions-deployer",
                "trust_mode": 2,
                "trust_mode_label": "MODE_2_GUARDED_TIER1_AUTOMERGE",
                "approval_action": "auto_merge_tier1_policy",
                "approval_status": "approved_merged",
                "classification": {
                    "deterministic_floor_tier": 1,
                    "deterministic_floor_label": "TIER_1_LOW_DETERMINISTIC",
                    "ai_escalation_delta": 0,
                    "final_tier": 1,
                    "final_tier_label": "TIER_1_LOW_DETERMINISTIC",
                    "incident_probability": 0.08,
                    "requires_four_eyes": False,
                    "deterministic_reasons": [
                        "Internal/mechanical deterministic patch with green Readiness, Pact & Lock"
                    ],
                    "probabilistic_escalations": [],
                    "top_risk_drivers": [],
                },
                "pov": {"passed": True, "gates_passed": {"commit_sha_bound": True}},
                "readiness": {
                    "ready": True,
                    "passed_checks": [
                        "build",
                        "unit_tests",
                        "readonly_test_lock",
                        "pact_contracts",
                    ],
                    "missing_checks": [],
                    "blocking_reasons": [],
                },
                "non_shadow": {"passed": True, "blocking_layers": []},
                "approvers": [
                    {
                        "approver_id": "policy-tier1-automerge",
                        "role": "policy_engine",
                        "commit_sha": "a1b2c3d4e5f6",
                        "is_human": False,
                        "review_findings_acknowledged": True,
                        "approved_at": now,
                        "comment": (
                            "Auto-approved under Mode 2 Tier-1 policy; queued for blind audit"
                        ),
                    }
                ],
                "sod": {"compliant": True, "four_eyes_satisfied": False, "violations": []},
                "attestation_id": att.attestation_id,
            },
        },
    ]

    trust_rows = [
        {
            "repo_key": f"{tenant_id}:bank/pix-gateway",
            "repo": "bank/pix-gateway",
            "trust_mode": 1,
            "payload": {
                "repo": "bank/pix-gateway",
                "trust_mode": 1,
                "trust_mode_label": "MODE_1_ADVISORY",
                "metrics": {
                    "days_in_current_mode": 42,
                    "counterfactual_decisions_observed": 64,
                    "human_agreement_rate": 0.92,
                    "weighted_kappa": 0.78,
                    "tricorder_effective_fp_rate": 0.055,
                    "flaky_test_rate": 0.0018,
                    "revert_rate_per_1k": 1.4,
                    "silent_failure_audit_rate": 0.01,
                    "sev1_sev2_escaped_incidents": 0,
                    "aca_canary_validated": True,
                },
                "last_transition": "Promoted Mode 0 -> Mode 1 after 30d shadow calibration",
            },
        },
        {
            "repo_key": f"{tenant_id}:bank/internal-dev-cli",
            "repo": "bank/internal-dev-cli",
            "trust_mode": 2,
            "payload": {
                "repo": "bank/internal-dev-cli",
                "trust_mode": 2,
                "trust_mode_label": "MODE_2_GUARDED_TIER1_AUTOMERGE",
                "metrics": {
                    "days_in_current_mode": 65,
                    "counterfactual_decisions_observed": 112,
                    "human_agreement_rate": 0.96,
                    "weighted_kappa": 0.84,
                    "tricorder_effective_fp_rate": 0.042,
                    "flaky_test_rate": 0.0012,
                    "revert_rate_per_1k": 1.1,
                    "silent_failure_audit_rate": 0.008,
                    "sev1_sev2_escaped_incidents": 0,
                    "aca_canary_validated": True,
                },
                "last_transition": "Promoted Mode 1 -> Mode 2 with weekly blind audit sampling",
            },
        },
        {
            "repo_key": f"{tenant_id}:bank/cards-onboarding",
            "repo": "bank/cards-onboarding",
            "trust_mode": 0,
            "payload": {
                "repo": "bank/cards-onboarding",
                "trust_mode": 0,
                "trust_mode_label": "MODE_0_OBSERVE_ONLY",
                "metrics": {
                    "days_in_current_mode": 14,
                    "counterfactual_decisions_observed": 18,
                    "human_agreement_rate": 0.88,
                    "weighted_kappa": 0.72,
                    "tricorder_effective_fp_rate": 0.078,
                    "flaky_test_rate": 0.004,
                    "revert_rate_per_1k": 2.1,
                    "silent_failure_audit_rate": 0.0,
                    "sev1_sev2_escaped_incidents": 0,
                    "aca_canary_validated": False,
                },
                "last_transition": "Onboarded safe-by-default in Mode 0 (Observe-Only)",
            },
        },
    ]

    waves = [
        {
            "wave_id": f"wave_{tenant_id}_pilot_0",
            "campaign_id": "camp-q4-cve",
            "wave_index": 0,
            "status": "baking",
            "payload": {
                "wave_id": f"wave_{tenant_id}_pilot_0",
                "campaign_id": "camp-q4-cve",
                "wave_index": 0,
                "repos": ["bank/internal-dev-cli", "bank/cards-onboarding"],
                "bake_window_hours": 48,
                "status": "baking",
                "aca_report": None,
                "fleet_halted": False,
            },
        },
        {
            "wave_id": f"wave_{tenant_id}_fleet_1",
            "campaign_id": "camp-q4-cve",
            "wave_index": 1,
            "status": "pending",
            "payload": {
                "wave_id": f"wave_{tenant_id}_fleet_1",
                "campaign_id": "camp-q4-cve",
                "wave_index": 1,
                "repos": ["bank/pix-gateway", "bank/ledger-core", "bank/fraud-scoring"],
                "bake_window_hours": 24,
                "status": "pending",
                "aca_report": None,
                "fleet_halted": False,
            },
        },
    ]

    return {
        "intake": intake_rows,
        "decisions": decisions,
        "trust": trust_rows,
        "attestations": [att.to_dict()],
        "waves": waves,
    }


class SQLitePRGovernanceStore:
    """Thread-safe async SQLite store for Wave 26 PR governance (dev/test parity)."""

    def __init__(
        self,
        db_path: Path | str = ":memory:",
        *,
        attestation_issuer: PRAttestationIssuer | None = None,
    ) -> None:
        self.db_path = str(db_path)
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None
        self.issuer = attestation_issuer or PRAttestationIssuer(
            signer=AuditSigner(b"pvs-wave26-pr-governance-local-signing-key")
        )

    def _get_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            if self.db_path != ":memory:":
                Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(self.db_path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.executescript(_SQLITE_SCHEMA)
            self._conn = conn
        return self._conn

    async def initialize(self) -> None:
        """Initialize SQLite schema."""
        def _init() -> None:
            with self._lock:
                self._get_conn()

        await asyncio.to_thread(_init)

    async def close(self) -> None:
        """Close SQLite connection cleanly."""
        def _close() -> None:
            with self._lock:
                if self._conn is not None:
                    self._conn.close()
                    self._conn = None

        await asyncio.to_thread(_close)

    async def ensure_seeded(self, tenant_id: str) -> None:
        """Seed realistic banking PR governance data once per empty tenant."""
        def _seed() -> None:
            with self._lock:
                conn = self._get_conn()
                row = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM pr_governance_decisions WHERE tenant_id = ?",
                    (tenant_id,),
                ).fetchone()
                if row and int(row["cnt"]) > 0:
                    return
                now = _now_iso()
                bundle = _build_seed_bundle(tenant_id, self.issuer)
                for item in bundle["intake"]:
                    conn.execute(
                        "INSERT OR IGNORE INTO pr_remediation_intake VALUES (?,?,?,?,?,?,?,?)",
                        (
                            item["record_id"],
                            tenant_id,
                            item["kind"],
                            item["repo"],
                            item["disposition_or_stage"],
                            json.dumps(item["payload"]),
                            now,
                            now,
                        ),
                    )
                for dec in bundle["decisions"]:
                    conn.execute(
                        "INSERT OR IGNORE INTO pr_governance_decisions "
                        "VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (
                            dec["decision_id"],
                            tenant_id,
                            dec["repo"],
                            dec["pr_number"],
                            dec["commit_sha"],
                            dec["final_tier"],
                            dec["approval_status"],
                            json.dumps(dec["payload"]),
                            now,
                            now,
                        ),
                    )
                for tr in bundle["trust"]:
                    conn.execute(
                        "INSERT OR IGNORE INTO repo_trust_maturity VALUES (?,?,?,?,?,?)",
                        (
                            tr["repo_key"],
                            tenant_id,
                            tr["repo"],
                            tr["trust_mode"],
                            json.dumps(tr["payload"]),
                            now,
                        ),
                    )
                for att in bundle["attestations"]:
                    conn.execute(
                        "INSERT OR IGNORE INTO pr_attestation_ledger VALUES (?,?,?,?,?,?,?,?)",
                        (
                            att["attestation_id"],
                            tenant_id,
                            att["repo"],
                            att["pr_number"],
                            att["commit_sha"],
                            att["retain_until"],
                            json.dumps(att),
                            att["created_at"],
                        ),
                    )
                for wv in bundle["waves"]:
                    conn.execute(
                        "INSERT OR IGNORE INTO fleet_rollout_waves VALUES (?,?,?,?,?,?,?)",
                        (
                            wv["wave_id"],
                            tenant_id,
                            wv["campaign_id"],
                            wv["wave_index"],
                            wv["status"],
                            json.dumps(wv["payload"]),
                            now,
                        ),
                    )
                conn.commit()

        await asyncio.to_thread(_seed)

    async def upsert_intake_record(
        self,
        tenant_id: str,
        *,
        record_id: str,
        kind: str,
        repo: str,
        disposition_or_stage: str,
        payload: dict[str, Any],
    ) -> None:
        """Persist one Gate 1 triage record or runtime containment shield."""
        def _op() -> None:
            now = _now_iso()
            with self._lock:
                conn = self._get_conn()
                conn.execute(
                    "INSERT OR REPLACE INTO pr_remediation_intake VALUES (?,?,?,?,?,?,?,?)",
                    (
                        record_id,
                        tenant_id,
                        kind,
                        repo,
                        disposition_or_stage,
                        json.dumps(payload),
                        now,
                        now,
                    ),
                )
                conn.commit()

        await asyncio.to_thread(_op)

    async def list_intake_records(
        self, tenant_id: str, *, kind: str | None = None
    ) -> list[dict[str, Any]]:
        """List intake triage records or runtime shields scoped to ``tenant_id``."""
        await self.ensure_seeded(tenant_id)

        def _op() -> list[dict[str, Any]]:
            with self._lock:
                conn = self._get_conn()
                if kind:
                    rows = conn.execute(
                        "SELECT record_id, kind, disposition_or_stage, payload_json "
                        "FROM pr_remediation_intake WHERE tenant_id = ? AND kind = ? "
                        "ORDER BY updated_at DESC",
                        (tenant_id, kind),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT record_id, kind, disposition_or_stage, payload_json "
                        "FROM pr_remediation_intake WHERE tenant_id = ? "
                        "ORDER BY updated_at DESC",
                        (tenant_id,),
                    ).fetchall()
                return [
                    {
                        "record_id": r["record_id"],
                        "kind": r["kind"],
                        "disposition_or_stage": r["disposition_or_stage"],
                        **_parse_json(r["payload_json"]),
                    }
                    for r in rows
                ]

        return await asyncio.to_thread(_op)

    async def save_decision(self, tenant_id: str, decision: dict[str, Any]) -> dict[str, Any]:
        """Insert or update a PR governance decision scoped to ``tenant_id``."""
        did = str(decision.get("decision_id") or f"prdec_{uuid.uuid4().hex[:10]}")
        stored = {**decision, "decision_id": did}
        tier = int(
            stored.get("final_tier")
            or stored.get("classification", {}).get("final_tier", 2)
        )

        def _op() -> None:
            now = _now_iso()
            with self._lock:
                conn = self._get_conn()
                conn.execute(
                    "INSERT OR REPLACE INTO pr_governance_decisions "
                    "VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        did,
                        tenant_id,
                        str(stored.get("repo", "")),
                        int(stored.get("pr_number", 0)),
                        str(stored.get("commit_sha", "")),
                        tier,
                        str(stored.get("approval_status", "pending")),
                        json.dumps(stored),
                        now,
                        now,
                    ),
                )
                conn.commit()

        await asyncio.to_thread(_op)
        return stored

    async def list_decisions(self, tenant_id: str) -> list[dict[str, Any]]:
        """List PR governance decisions scoped to ``tenant_id``."""
        await self.ensure_seeded(tenant_id)

        def _op() -> list[dict[str, Any]]:
            with self._lock:
                conn = self._get_conn()
                rows = conn.execute(
                    "SELECT payload_json FROM pr_governance_decisions "
                    "WHERE tenant_id = ? ORDER BY updated_at DESC",
                    (tenant_id,),
                ).fetchall()
                return [_parse_json(r["payload_json"]) for r in rows]

        return await asyncio.to_thread(_op)

    async def get_decision(self, tenant_id: str, decision_id: str) -> dict[str, Any] | None:
        """Fetch one PR governance decision strictly scoped to ``tenant_id``."""
        await self.ensure_seeded(tenant_id)

        def _op() -> dict[str, Any] | None:
            with self._lock:
                conn = self._get_conn()
                row = conn.execute(
                    "SELECT payload_json FROM pr_governance_decisions "
                    "WHERE tenant_id = ? AND decision_id = ?",
                    (tenant_id, decision_id),
                ).fetchone()
                return _parse_json(row["payload_json"]) if row else None

        return await asyncio.to_thread(_op)

    async def upsert_repo_trust(
        self, tenant_id: str, repo: str, trust_mode: int, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """Persist repository trust maturity state scoped to ``tenant_id``."""
        repo_key = f"{tenant_id}:{repo}"

        def _op() -> None:
            now = _now_iso()
            with self._lock:
                conn = self._get_conn()
                conn.execute(
                    "INSERT OR REPLACE INTO repo_trust_maturity VALUES (?,?,?,?,?,?)",
                    (repo_key, tenant_id, repo, int(trust_mode), json.dumps(payload), now),
                )
                conn.commit()

        await asyncio.to_thread(_op)
        return payload

    async def list_repo_trust(self, tenant_id: str) -> list[dict[str, Any]]:
        """List repository trust ladder records scoped to ``tenant_id``."""
        await self.ensure_seeded(tenant_id)

        def _op() -> list[dict[str, Any]]:
            with self._lock:
                conn = self._get_conn()
                rows = conn.execute(
                    "SELECT payload_json FROM repo_trust_maturity "
                    "WHERE tenant_id = ? ORDER BY repo ASC",
                    (tenant_id,),
                ).fetchall()
                return [_parse_json(r["payload_json"]) for r in rows]

        return await asyncio.to_thread(_op)

    async def get_repo_trust(self, tenant_id: str, repo: str) -> dict[str, Any] | None:
        """Fetch one repository's trust maturity state."""
        await self.ensure_seeded(tenant_id)

        def _op() -> dict[str, Any] | None:
            with self._lock:
                conn = self._get_conn()
                row = conn.execute(
                    "SELECT payload_json FROM repo_trust_maturity "
                    "WHERE tenant_id = ? AND repo = ?",
                    (tenant_id, repo),
                ).fetchone()
                return _parse_json(row["payload_json"]) if row else None

        return await asyncio.to_thread(_op)

    async def save_attestation(self, tenant_id: str, bundle_dict: dict[str, Any]) -> None:
        """Store an immutable 5-link signed attestation bundle."""
        def _op() -> None:
            with self._lock:
                conn = self._get_conn()
                conn.execute(
                    "INSERT OR REPLACE INTO pr_attestation_ledger VALUES (?,?,?,?,?,?,?,?)",
                    (
                        str(bundle_dict["attestation_id"]),
                        tenant_id,
                        str(bundle_dict["repo"]),
                        int(bundle_dict["pr_number"]),
                        str(bundle_dict["commit_sha"]),
                        str(bundle_dict["retain_until"]),
                        json.dumps(bundle_dict),
                        str(bundle_dict["created_at"]),
                    ),
                )
                conn.commit()

        await asyncio.to_thread(_op)

    async def get_attestation(
        self, tenant_id: str, attestation_id: str
    ) -> dict[str, Any] | None:
        """Fetch a signed 5-link attestation bundle scoped to ``tenant_id``."""
        await self.ensure_seeded(tenant_id)

        def _op() -> dict[str, Any] | None:
            with self._lock:
                conn = self._get_conn()
                row = conn.execute(
                    "SELECT payload_json FROM pr_attestation_ledger "
                    "WHERE tenant_id = ? AND attestation_id = ?",
                    (tenant_id, attestation_id),
                ).fetchone()
                return _parse_json(row["payload_json"]) if row else None

        return await asyncio.to_thread(_op)

    async def list_attestations(self, tenant_id: str) -> list[dict[str, Any]]:
        """List signed 5-link attestation bundles scoped to ``tenant_id``."""
        await self.ensure_seeded(tenant_id)

        def _op() -> list[dict[str, Any]]:
            with self._lock:
                conn = self._get_conn()
                rows = conn.execute(
                    "SELECT payload_json FROM pr_attestation_ledger "
                    "WHERE tenant_id = ? ORDER BY created_at DESC",
                    (tenant_id,),
                ).fetchall()
                return [_parse_json(r["payload_json"]) for r in rows]

        return await asyncio.to_thread(_op)

    async def upsert_wave(self, tenant_id: str, wave_dict: dict[str, Any]) -> None:
        """Persist one canary rollout wave record."""
        def _op() -> None:
            now = _now_iso()
            with self._lock:
                conn = self._get_conn()
                conn.execute(
                    "INSERT OR REPLACE INTO fleet_rollout_waves VALUES (?,?,?,?,?,?,?)",
                    (
                        str(wave_dict["wave_id"]),
                        tenant_id,
                        str(wave_dict["campaign_id"]),
                        int(wave_dict["wave_index"]),
                        str(wave_dict["status"]),
                        json.dumps(wave_dict),
                        now,
                    ),
                )
                conn.commit()

        await asyncio.to_thread(_op)

    async def list_waves(self, tenant_id: str) -> list[dict[str, Any]]:
        """List fleet rollout waves scoped to ``tenant_id``."""
        await self.ensure_seeded(tenant_id)

        def _op() -> list[dict[str, Any]]:
            with self._lock:
                conn = self._get_conn()
                rows = conn.execute(
                    "SELECT payload_json FROM fleet_rollout_waves "
                    "WHERE tenant_id = ? ORDER BY campaign_id, wave_index ASC",
                    (tenant_id,),
                ).fetchall()
                return [_parse_json(r["payload_json"]) for r in rows]

        return await asyncio.to_thread(_op)


class PostgresPRGovernanceStore:
    """PostgreSQL 16 FORCE RLS store for Wave 26 PR governance using ``asyncpg``."""

    def __init__(
        self,
        pool_manager: Any,
        *,
        attestation_issuer: PRAttestationIssuer | None = None,
    ) -> None:
        self._pool = pool_manager
        self.issuer = attestation_issuer or PRAttestationIssuer(
            signer=AuditSigner(b"pvs-wave26-pr-governance-pg-signing-key")
        )

    async def initialize(self) -> None:
        """Tables are provisioned via Alembic migration 019 with FORCE RLS."""

    async def close(self) -> None:
        """Pool lifecycle is owned by the control plane."""

    async def ensure_seeded(self, tenant_id: str) -> None:
        """Seed initial banking governance data inside an RLS-scoped transaction."""
        async with self._pool.tenant_transaction(tenant_id) as conn:
            cnt = await conn.fetchval(
                "SELECT COUNT(*) FROM pr_governance_decisions WHERE tenant_id = $1",
                tenant_id,
            )
            if cnt and int(cnt) > 0:
                return
            now = datetime.now(UTC)
            bundle = _build_seed_bundle(tenant_id, self.issuer)
            for item in bundle["intake"]:
                await conn.execute(
                    "INSERT INTO pr_remediation_intake VALUES ($1,$2,$3,$4,$5,$6::jsonb,$7,$8) "
                    "ON CONFLICT DO NOTHING",
                    item["record_id"],
                    tenant_id,
                    item["kind"],
                    item["repo"],
                    item["disposition_or_stage"],
                    json.dumps(item["payload"]),
                    now,
                    now,
                )
            for dec in bundle["decisions"]:
                await conn.execute(
                    "INSERT INTO pr_governance_decisions "
                    "VALUES ($1,$2,$3,$4,$5,$6,$7,$8::jsonb,$9,$10) ON CONFLICT DO NOTHING",
                    dec["decision_id"],
                    tenant_id,
                    dec["repo"],
                    dec["pr_number"],
                    dec["commit_sha"],
                    dec["final_tier"],
                    dec["approval_status"],
                    json.dumps(dec["payload"]),
                    now,
                    now,
                )
            for tr in bundle["trust"]:
                await conn.execute(
                    "INSERT INTO repo_trust_maturity VALUES ($1,$2,$3,$4,$5::jsonb,$6) "
                    "ON CONFLICT DO NOTHING",
                    tr["repo_key"],
                    tenant_id,
                    tr["repo"],
                    tr["trust_mode"],
                    json.dumps(tr["payload"]),
                    now,
                )
            for att in bundle["attestations"]:
                await conn.execute(
                    "INSERT INTO pr_attestation_ledger VALUES ($1,$2,$3,$4,$5,$6,$7::jsonb,$8) "
                    "ON CONFLICT DO NOTHING",
                    att["attestation_id"],
                    tenant_id,
                    att["repo"],
                    att["pr_number"],
                    att["commit_sha"],
                    datetime.fromisoformat(att["retain_until"]),
                    json.dumps(att),
                    datetime.fromisoformat(att["created_at"]),
                )
            for wv in bundle["waves"]:
                await conn.execute(
                    "INSERT INTO fleet_rollout_waves VALUES ($1,$2,$3,$4,$5,$6::jsonb,$7) "
                    "ON CONFLICT DO NOTHING",
                    wv["wave_id"],
                    tenant_id,
                    wv["campaign_id"],
                    wv["wave_index"],
                    wv["status"],
                    json.dumps(wv["payload"]),
                    now,
                )

    async def upsert_intake_record(
        self,
        tenant_id: str,
        *,
        record_id: str,
        kind: str,
        repo: str,
        disposition_or_stage: str,
        payload: dict[str, Any],
    ) -> None:
        """Persist one intake finding or runtime shield in PostgreSQL."""
        now = datetime.now(UTC)
        async with self._pool.tenant_transaction(tenant_id) as conn:
            await conn.execute(
                "INSERT INTO pr_remediation_intake VALUES ($1,$2,$3,$4,$5,$6::jsonb,$7,$8) "
                "ON CONFLICT (record_id) DO UPDATE SET "
                "disposition_or_stage = EXCLUDED.disposition_or_stage, "
                "payload_json = EXCLUDED.payload_json, updated_at = EXCLUDED.updated_at",
                record_id,
                tenant_id,
                kind,
                repo,
                disposition_or_stage,
                json.dumps(payload),
                now,
                now,
            )

    async def list_intake_records(
        self, tenant_id: str, *, kind: str | None = None
    ) -> list[dict[str, Any]]:
        """List intake/shield records under PostgreSQL RLS."""
        await self.ensure_seeded(tenant_id)
        async with self._pool.tenant_transaction(tenant_id) as conn:
            if kind:
                rows = await conn.fetch(
                    "SELECT record_id, kind, disposition_or_stage, payload_json "
                    "FROM pr_remediation_intake WHERE tenant_id = $1 AND kind = $2 "
                    "ORDER BY updated_at DESC",
                    tenant_id,
                    kind,
                )
            else:
                rows = await conn.fetch(
                    "SELECT record_id, kind, disposition_or_stage, payload_json "
                    "FROM pr_remediation_intake WHERE tenant_id = $1 ORDER BY updated_at DESC",
                    tenant_id,
                )
            return [
                {
                    "record_id": r["record_id"],
                    "kind": r["kind"],
                    "disposition_or_stage": r["disposition_or_stage"],
                    **_parse_json(r["payload_json"]),
                }
                for r in rows
            ]

    async def save_decision(self, tenant_id: str, decision: dict[str, Any]) -> dict[str, Any]:
        """Persist PR governance decision under PostgreSQL RLS."""
        did = str(decision.get("decision_id") or f"prdec_{uuid.uuid4().hex[:10]}")
        stored = {**decision, "decision_id": did}
        tier = int(
            stored.get("final_tier")
            or stored.get("classification", {}).get("final_tier", 2)
        )
        now = datetime.now(UTC)
        async with self._pool.tenant_transaction(tenant_id) as conn:
            await conn.execute(
                "INSERT INTO pr_governance_decisions "
                "VALUES ($1,$2,$3,$4,$5,$6,$7,$8::jsonb,$9,$10) "
                "ON CONFLICT (decision_id) DO UPDATE SET final_tier = EXCLUDED.final_tier, "
                "approval_status = EXCLUDED.approval_status, payload_json = EXCLUDED.payload_json, "
                "updated_at = EXCLUDED.updated_at",
                did,
                tenant_id,
                str(stored.get("repo", "")),
                int(stored.get("pr_number", 0)),
                str(stored.get("commit_sha", "")),
                tier,
                str(stored.get("approval_status", "pending")),
                json.dumps(stored),
                now,
                now,
            )
        return stored

    async def list_decisions(self, tenant_id: str) -> list[dict[str, Any]]:
        """List PR governance decisions under PostgreSQL RLS."""
        await self.ensure_seeded(tenant_id)
        async with self._pool.tenant_transaction(tenant_id) as conn:
            rows = await conn.fetch(
                "SELECT payload_json FROM pr_governance_decisions "
                "WHERE tenant_id = $1 ORDER BY updated_at DESC",
                tenant_id,
            )
            return [_parse_json(r["payload_json"]) for r in rows]

    async def get_decision(self, tenant_id: str, decision_id: str) -> dict[str, Any] | None:
        """Fetch one PR governance decision under PostgreSQL RLS."""
        await self.ensure_seeded(tenant_id)
        async with self._pool.tenant_transaction(tenant_id) as conn:
            row = await conn.fetchrow(
                "SELECT payload_json FROM pr_governance_decisions "
                "WHERE tenant_id = $1 AND decision_id = $2",
                tenant_id,
                decision_id,
            )
            return _parse_json(row["payload_json"]) if row else None

    async def upsert_repo_trust(
        self, tenant_id: str, repo: str, trust_mode: int, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """Persist repository trust maturity state under PostgreSQL RLS."""
        now = datetime.now(UTC)
        async with self._pool.tenant_transaction(tenant_id) as conn:
            await conn.execute(
                "INSERT INTO repo_trust_maturity VALUES ($1,$2,$3,$4,$5::jsonb,$6) "
                "ON CONFLICT (repo_key) DO UPDATE SET trust_mode = EXCLUDED.trust_mode, "
                "payload_json = EXCLUDED.payload_json, updated_at = EXCLUDED.updated_at",
                f"{tenant_id}:{repo}",
                tenant_id,
                repo,
                int(trust_mode),
                json.dumps(payload),
                now,
            )
        return payload

    async def list_repo_trust(self, tenant_id: str) -> list[dict[str, Any]]:
        """List repository trust ladder records under PostgreSQL RLS."""
        await self.ensure_seeded(tenant_id)
        async with self._pool.tenant_transaction(tenant_id) as conn:
            rows = await conn.fetch(
                "SELECT payload_json FROM repo_trust_maturity "
                "WHERE tenant_id = $1 ORDER BY repo ASC",
                tenant_id,
            )
            return [_parse_json(r["payload_json"]) for r in rows]

    async def get_repo_trust(self, tenant_id: str, repo: str) -> dict[str, Any] | None:
        """Fetch one repository's trust maturity state under PostgreSQL RLS."""
        await self.ensure_seeded(tenant_id)
        async with self._pool.tenant_transaction(tenant_id) as conn:
            row = await conn.fetchrow(
                "SELECT payload_json FROM repo_trust_maturity "
                "WHERE tenant_id = $1 AND repo = $2",
                tenant_id,
                repo,
            )
            return _parse_json(row["payload_json"]) if row else None

    async def save_attestation(self, tenant_id: str, bundle_dict: dict[str, Any]) -> None:
        """Store an immutable 5-link attestation bundle under PostgreSQL RLS."""
        async with self._pool.tenant_transaction(tenant_id) as conn:
            await conn.execute(
                "INSERT INTO pr_attestation_ledger VALUES ($1,$2,$3,$4,$5,$6,$7::jsonb,$8) "
                "ON CONFLICT (attestation_id) DO NOTHING",
                str(bundle_dict["attestation_id"]),
                tenant_id,
                str(bundle_dict["repo"]),
                int(bundle_dict["pr_number"]),
                str(bundle_dict["commit_sha"]),
                datetime.fromisoformat(str(bundle_dict["retain_until"])),
                json.dumps(bundle_dict),
                datetime.fromisoformat(str(bundle_dict["created_at"])),
            )

    async def get_attestation(
        self, tenant_id: str, attestation_id: str
    ) -> dict[str, Any] | None:
        """Fetch one attestation bundle under PostgreSQL RLS."""
        await self.ensure_seeded(tenant_id)
        async with self._pool.tenant_transaction(tenant_id) as conn:
            row = await conn.fetchrow(
                "SELECT payload_json FROM pr_attestation_ledger "
                "WHERE tenant_id = $1 AND attestation_id = $2",
                tenant_id,
                attestation_id,
            )
            return _parse_json(row["payload_json"]) if row else None

    async def list_attestations(self, tenant_id: str) -> list[dict[str, Any]]:
        """List attestation bundles under PostgreSQL RLS."""
        await self.ensure_seeded(tenant_id)
        async with self._pool.tenant_transaction(tenant_id) as conn:
            rows = await conn.fetch(
                "SELECT payload_json FROM pr_attestation_ledger "
                "WHERE tenant_id = $1 ORDER BY created_at DESC",
                tenant_id,
            )
            return [_parse_json(r["payload_json"]) for r in rows]

    async def upsert_wave(self, tenant_id: str, wave_dict: dict[str, Any]) -> None:
        """Persist one canary rollout wave under PostgreSQL RLS."""
        now = datetime.now(UTC)
        async with self._pool.tenant_transaction(tenant_id) as conn:
            await conn.execute(
                "INSERT INTO fleet_rollout_waves VALUES ($1,$2,$3,$4,$5,$6::jsonb,$7) "
                "ON CONFLICT (wave_id) DO UPDATE SET status = EXCLUDED.status, "
                "payload_json = EXCLUDED.payload_json, updated_at = EXCLUDED.updated_at",
                str(wave_dict["wave_id"]),
                tenant_id,
                str(wave_dict["campaign_id"]),
                int(wave_dict["wave_index"]),
                str(wave_dict["status"]),
                json.dumps(wave_dict),
                now,
            )

    async def list_waves(self, tenant_id: str) -> list[dict[str, Any]]:
        """List canary rollout waves under PostgreSQL RLS."""
        await self.ensure_seeded(tenant_id)
        async with self._pool.tenant_transaction(tenant_id) as conn:
            rows = await conn.fetch(
                "SELECT payload_json FROM fleet_rollout_waves "
                "WHERE tenant_id = $1 ORDER BY campaign_id, wave_index ASC",
                tenant_id,
            )
            return [_parse_json(r["payload_json"]) for r in rows]


__all__ = [
    "PostgresPRGovernanceStore",
    "SQLitePRGovernanceStore",
]
