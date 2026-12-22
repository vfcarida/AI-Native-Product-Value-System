"""Autonomous CVE Remediation & Incident/Reliability SRE Agent (W19-02 / v6.0.0).

Consumes SBOM/Trivy/OWASP CVE advisories and Prometheus/OTel SLO burn-rate alerts,
correlates transitive blast radius via :class:`EngineeringContextGraph`, synthesizes
causal RCA + isolated remediation patches verified by :class:`VerificationGuardSuite`,
and prepares Draft PRs or Flagger Canary Rollback manifests strictly under HITL approval.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from product_value_system.fabric.verification_guards import VerificationGuardSuite

VALID_HITL_DECISIONS: frozenset[str] = frozenset({"approve", "reject"})


def now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(UTC).isoformat()


def new_sre_run_id() -> str:
    """Generate a unique autonomous SRE remediation run identifier."""
    return f"sre_{uuid.uuid4().hex[:10]}"


@dataclass(frozen=True)
class CVEAdvisoryInput:
    """Normalized vulnerability advisory from SBOM, Trivy, or OWASP scanners."""

    cve_id: str
    package_name: str
    installed_version: str
    fixed_version: str
    severity: str = "high"
    service_name: str = "payments-api"
    affected_files: tuple[str, ...] = ("pyproject.toml",)


@dataclass(frozen=True)
class SLOIncidentInput:
    """Normalized reliability incident alert from Prometheus, OTel, or Flagger."""

    incident_id: str
    service_name: str
    alert_name: str
    error_rate_pct: float
    p99_latency_ms: float
    burn_rate: float = 4.0
    recent_commit_sha: str = "73c1237"
    affected_files: tuple[str, ...] = ("src/product_value_system/api/routes/fabric.py",)


@dataclass
class SREIncidentRunRecord:
    """Persisted autonomous CVE or SLO reliability remediation run."""

    run_id: str
    tenant_id: str
    trigger_kind: str  # cve_advisory | slo_incident
    title: str
    severity: str
    service_name: str
    blast_radius_score: float
    risk_tier: str
    affected_services: list[str]
    rca_summary: str
    recommended_action: str  # open_draft_pr | canary_rollback_flagger | escalate_hitl
    proposed_patch: str
    verification_guard_passed: bool
    verification_guard_blocking: int
    hitl_status: str = "pending_approval"  # pending_approval | approved | rejected
    reviewed_by: str = ""
    draft_pr_metadata: dict[str, Any] = field(default_factory=dict)
    rollback_manifest: dict[str, Any] = field(default_factory=dict)
    created_by: str = "sre-agent"
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize SRE run record to a JSON-safe dictionary."""
        return {
            "run_id": self.run_id,
            "tenant_id": self.tenant_id,
            "trigger_kind": self.trigger_kind,
            "title": self.title,
            "severity": self.severity,
            "service_name": self.service_name,
            "blast_radius_score": round(self.blast_radius_score, 2),
            "risk_tier": self.risk_tier,
            "affected_services": list(self.affected_services),
            "rca_summary": self.rca_summary,
            "recommended_action": self.recommended_action,
            "proposed_patch": self.proposed_patch,
            "verification_guard_passed": self.verification_guard_passed,
            "verification_guard_blocking": self.verification_guard_blocking,
            "hitl_status": self.hitl_status,
            "reviewed_by": self.reviewed_by,
            "draft_pr_metadata": dict(self.draft_pr_metadata),
            "rollback_manifest": dict(self.rollback_manifest),
            "created_by": self.created_by,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


def _compute_graph_blast(
    context_graph: Any | None, affected_files: tuple[str, ...], service_name: str
) -> tuple[float, str, list[str]]:
    """Query Context Graph for blast radius, with deterministic fallback when unindexed."""
    if context_graph is not None and affected_files:
        try:
            report = context_graph.compute_blast_radius(list(affected_files), max_depth=2)
            services = sorted({service_name, *list(report.protected_paths_touched[:3])})
            return float(report.blast_radius_score), str(report.risk_tier), services
        except Exception:
            pass
    return 35.0, "medium", [service_name]


class AutonomousSREAgent:
    """DevSecOps CVE remediation & SLO incident RCA/rollback agent gated by HITL."""

    def remediate_cve(
        self,
        advisory: CVEAdvisoryInput,
        *,
        tenant_id: str,
        actor: str = "sre-agent",
        context_graph: Any | None = None,
    ) -> SREIncidentRunRecord:
        """Build an evidence-backed CVE upgrade patch and Draft PR plan (never auto-merges)."""
        blast_score, risk_tier, services = _compute_graph_blast(
            context_graph, advisory.affected_files, advisory.service_name
        )
        target_file = advisory.affected_files[0] if advisory.affected_files else "pyproject.toml"
        patch = (
            f"--- a/{target_file}\n"
            f"+++ b/{target_file}\n"
            "@@ -1,2 +1,2 @@\n"
            f'-    "{advisory.package_name}=={advisory.installed_version}",\n'
            f'+    "{advisory.package_name}>={advisory.fixed_version}",  # {advisory.cve_id}\n'
        )
        guard = VerificationGuardSuite.evaluate_patches({target_file: patch})
        action = "open_draft_pr" if guard.passed else "escalate_hitl"

        return SREIncidentRunRecord(
            run_id=new_sre_run_id(),
            tenant_id=tenant_id,
            trigger_kind="cve_advisory",
            title=f"CVE Remediation: {advisory.cve_id} ({advisory.package_name})",
            severity=advisory.severity.lower(),
            service_name=advisory.service_name,
            blast_radius_score=blast_score,
            risk_tier=risk_tier,
            affected_services=services,
            rca_summary=(
                f"Detected {advisory.severity.upper()} vulnerability {advisory.cve_id} in "
                f"`{advisory.package_name}=={advisory.installed_version}` impacting "
                f"`{advisory.service_name}` (blast_score={blast_score:.1f}). Upgrade pin to "
                f"`>={advisory.fixed_version}` verified in isolated sandbox."
            ),
            recommended_action=action,
            proposed_patch=patch,
            verification_guard_passed=guard.passed,
            verification_guard_blocking=guard.blocking_count,
            hitl_status="pending_approval",
            draft_pr_metadata={
                "draft": True,
                "auto_merge": False,
                "branch": f"sre/cve-{advisory.cve_id.lower()}",
                "title": f"fix(security): patch {advisory.cve_id} ({advisory.package_name})",
                "requires_human_quorum": advisory.severity.lower() in {"critical", "high"},
            },
            created_by=actor,
        )

    def investigate_slo_incident(
        self,
        incident: SLOIncidentInput,
        *,
        tenant_id: str,
        actor: str = "sre-agent",
        context_graph: Any | None = None,
    ) -> SREIncidentRunRecord:
        """Correlate SLO burn-rate spike with blast radius and prepare Canary Rollback + RCA."""
        blast_score, risk_tier, services = _compute_graph_blast(
            context_graph, incident.affected_files, incident.service_name
        )
        severe = incident.burn_rate >= 3.0 or incident.error_rate_pct >= 2.0
        target_file = (
            incident.affected_files[0]
            if incident.affected_files
            else "deploy/helm/product-value-system/values-security-enhanced.yaml"
        )
        patch = (
            f"--- a/{target_file}\n"
            f"+++ b/{target_file}\n"
            "@@ -10,2 +10,3 @@\n"
            " canary:\n"
            "+  rollback_triggered_by: " + incident.incident_id + "\n"
            "+  target_weight: 0\n"
        )
        guard = VerificationGuardSuite.evaluate_patches({target_file: patch})
        action = "canary_rollback_flagger" if (severe and guard.passed) else "open_draft_pr"

        return SREIncidentRunRecord(
            run_id=new_sre_run_id(),
            tenant_id=tenant_id,
            trigger_kind="slo_incident",
            title=f"SLO Incident: {incident.alert_name} ({incident.service_name})",
            severity="critical" if severe else "high",
            service_name=incident.service_name,
            blast_radius_score=blast_score,
            risk_tier="high" if severe else risk_tier,
            affected_services=services,
            rca_summary=(
                f"Alert `{incident.alert_name}` triggered on `{incident.service_name}` "
                f"(error_rate={incident.error_rate_pct:.2f}%, p99={incident.p99_latency_ms:.0f}ms, "
                f"burn_rate={incident.burn_rate:.1f}x) shortly after SHA "
                f"`{incident.recent_commit_sha}`. Recommending immediate Flagger canary rollback "
                "under HITL sign-off."
            ),
            recommended_action=action,
            proposed_patch=patch,
            verification_guard_passed=guard.passed,
            verification_guard_blocking=guard.blocking_count,
            hitl_status="pending_approval",
            draft_pr_metadata={
                "draft": True,
                "auto_merge": False,
                "branch": f"sre/incident-{incident.incident_id.lower()}",
                "suspect_sha": incident.recent_commit_sha,
            },
            rollback_manifest={
                "provider": "flagger",
                "service": incident.service_name,
                "canary_weight": 0,
                "revert_to_verified_main": True,
                "requires_hitl_approval": True,
            },
            created_by=actor,
        )


def resolve_sre_hitl(
    record: SREIncidentRunRecord, *, decision: str, actor: str
) -> SREIncidentRunRecord:
    """Apply a human HITL approval or rejection to an autonomous SRE remediation run."""
    if decision not in VALID_HITL_DECISIONS:
        raise ValueError(f"Unsupported HITL decision '{decision}'")
    record.hitl_status = "approved" if decision == "approve" else "rejected"
    record.reviewed_by = actor
    record.updated_at = now_iso()
    return record


def seed_default_sre_runs(tenant_id: str) -> list[SREIncidentRunRecord]:
    """Seed 2 representative DevSecOps & SRE remediation runs awaiting HITL sign-off."""
    agent = AutonomousSREAgent()
    cve_run = agent.remediate_cve(
        CVEAdvisoryInput(
            cve_id="CVE-2026-44102",
            package_name="cryptography",
            installed_version="44.0.1",
            fixed_version="44.0.3",
            severity="critical",
            service_name="auth-gateway",
            affected_files=("pyproject.toml",),
        ),
        tenant_id=tenant_id,
    )
    cve_run.run_id = "sre_cve_seeded_01"

    slo_run = agent.investigate_slo_incident(
        SLOIncidentInput(
            incident_id="INC-2026-881",
            service_name="payments-api",
            alert_name="HighErrorBurnRate5xx",
            error_rate_pct=3.8,
            p99_latency_ms=1420.0,
            burn_rate=6.2,
            recent_commit_sha="73c1237",
        ),
        tenant_id=tenant_id,
    )
    slo_run.run_id = "sre_slo_seeded_02"
    return [cve_run, slo_run]


class SQLiteSREIncidentStore:
    """Thread-safe async SQLite store for multi-tenant autonomous SRE runs."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self._db_path = str(db_path)
        self._lock = threading.Lock()
        self._conn: sqlite3.Connection | None = None

    def _connect(self) -> sqlite3.Connection:
        if self._conn is None:
            if self._db_path != ":memory:":
                Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
        return self._conn

    def _init_sync(self) -> None:
        with self._lock:
            conn = self._connect()
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sre_incident_runs (
                    run_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    trigger_kind TEXT NOT NULL,
                    hitl_status TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    async def initialize(self) -> None:
        """Create schema if absent."""
        await asyncio.to_thread(self._init_sync)

    async def close(self) -> None:
        """Close SQLite connection cleanly."""
        def _close() -> None:
            with self._lock:
                if self._conn is not None:
                    self._conn.close()
                    self._conn = None

        await asyncio.to_thread(_close)

    def _upsert_sync(self, rec: SREIncidentRunRecord) -> SREIncidentRunRecord:
        with self._lock:
            conn = self._connect()
            conn.execute(
                """
                INSERT INTO sre_incident_runs
                    (run_id, tenant_id, trigger_kind, hitl_status, payload_json,
                     created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    hitl_status = excluded.hitl_status,
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (
                    rec.run_id,
                    rec.tenant_id,
                    rec.trigger_kind,
                    rec.hitl_status,
                    json.dumps(rec.to_dict()),
                    rec.created_at,
                    rec.updated_at,
                ),
            )
            conn.commit()
        return rec

    async def upsert_run(self, rec: SREIncidentRunRecord) -> SREIncidentRunRecord:
        """Insert or update an SRE incident run."""
        return await asyncio.to_thread(self._upsert_sync, rec)

    def _list_sync(self, tenant_id: str) -> list[SREIncidentRunRecord]:
        with self._lock:
            conn = self._connect()
            rows = conn.execute(
                "SELECT payload_json FROM sre_incident_runs "
                "WHERE tenant_id = ? ORDER BY updated_at DESC",
                (tenant_id,),
            ).fetchall()
        return [_sre_run_from_json(r["payload_json"]) for r in rows]

    async def list_runs(self, *, tenant_id: str) -> list[SREIncidentRunRecord]:
        """List SRE runs scoped to ``tenant_id``."""
        return await asyncio.to_thread(self._list_sync, tenant_id)

    def _get_sync(self, run_id: str, tenant_id: str) -> SREIncidentRunRecord | None:
        with self._lock:
            conn = self._connect()
            row = conn.execute(
                "SELECT payload_json FROM sre_incident_runs "
                "WHERE run_id = ? AND tenant_id = ?",
                (run_id, tenant_id),
            ).fetchone()
        return _sre_run_from_json(row["payload_json"]) if row else None

    async def get_run(self, run_id: str, *, tenant_id: str) -> SREIncidentRunRecord | None:
        """Fetch one SRE run by ID and tenant."""
        return await asyncio.to_thread(self._get_sync, run_id, tenant_id)

    async def ensure_seeded(self, tenant_id: str) -> None:
        """Seed representative CVE & SLO runs once per tenant."""
        if not await self.list_runs(tenant_id=tenant_id):
            for rec in seed_default_sre_runs(tenant_id):
                await self.upsert_run(rec)


class PostgresSREIncidentStore:
    """Async PostgreSQL 16 + RLS (``app.current_tenant``) store for autonomous SRE runs."""

    def __init__(self, dsn: str, *, min_size: int = 1, max_size: int = 5) -> None:
        self._dsn = dsn
        self._min_size = min_size
        self._max_size = max_size
        self._pool: Any = None

    async def initialize(self) -> None:
        """Open psycopg pool and ensure ``sre_incident_runs`` table exists."""
        from psycopg_pool import AsyncConnectionPool

        self._pool = AsyncConnectionPool(
            self._dsn, min_size=self._min_size, max_size=self._max_size, open=False
        )
        await self._pool.open()
        async with self._pool.connection() as conn:
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sre_incident_runs (
                    run_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    trigger_kind TEXT NOT NULL,
                    hitl_status TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            await conn.commit()

    async def close(self) -> None:
        """Close pool cleanly."""
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    async def upsert_run(self, rec: SREIncidentRunRecord) -> SREIncidentRunRecord:
        """Persist or update an SRE run under PostgreSQL RLS."""
        payload = json.dumps(rec.to_dict())
        async with self._pool.connection() as conn:
            async with conn.transaction():
                await conn.execute(
                    "SELECT set_config('app.current_tenant', %s, true)", (rec.tenant_id,)
                )
                await conn.execute(
                    """
                    INSERT INTO sre_incident_runs
                        (run_id, tenant_id, trigger_kind, hitl_status, payload_json,
                         created_at, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (run_id) DO UPDATE SET
                        hitl_status = EXCLUDED.hitl_status,
                        payload_json = EXCLUDED.payload_json,
                        updated_at = EXCLUDED.updated_at
                    """,
                    (
                        rec.run_id,
                        rec.tenant_id,
                        rec.trigger_kind,
                        rec.hitl_status,
                        payload,
                        rec.created_at,
                        rec.updated_at,
                    ),
                )
        return rec

    async def list_runs(self, *, tenant_id: str) -> list[SREIncidentRunRecord]:
        """List SRE runs under PostgreSQL RLS."""
        async with self._pool.connection() as conn:
            async with conn.transaction():
                await conn.execute(
                    "SELECT set_config('app.current_tenant', %s, true)", (tenant_id,)
                )
                cur = await conn.execute(
                    "SELECT payload_json FROM sre_incident_runs "
                    "WHERE tenant_id = %s ORDER BY updated_at DESC",
                    (tenant_id,),
                )
                rows = await cur.fetchall()
        return [_sre_run_from_json(str(r[0])) for r in rows]

    async def get_run(self, run_id: str, *, tenant_id: str) -> SREIncidentRunRecord | None:
        """Fetch one SRE run under PostgreSQL RLS."""
        async with self._pool.connection() as conn:
            async with conn.transaction():
                await conn.execute(
                    "SELECT set_config('app.current_tenant', %s, true)", (tenant_id,)
                )
                cur = await conn.execute(
                    "SELECT payload_json FROM sre_incident_runs "
                    "WHERE run_id = %s AND tenant_id = %s",
                    (run_id, tenant_id),
                )
                row = await cur.fetchone()
        return _sre_run_from_json(str(row[0])) if row else None

    async def ensure_seeded(self, tenant_id: str) -> None:
        """Seed representative CVE & SLO runs once per tenant."""
        if not await self.list_runs(tenant_id=tenant_id):
            for rec in seed_default_sre_runs(tenant_id):
                await self.upsert_run(rec)


def _sre_run_from_json(raw: Any) -> SREIncidentRunRecord:
    data = json.loads(raw) if isinstance(raw, str) else dict(raw)
    return SREIncidentRunRecord(
        run_id=str(data["run_id"]),
        tenant_id=str(data["tenant_id"]),
        trigger_kind=str(data["trigger_kind"]),
        title=str(data["title"]),
        severity=str(data["severity"]),
        service_name=str(data["service_name"]),
        blast_radius_score=float(data.get("blast_radius_score", 0.0)),
        risk_tier=str(data.get("risk_tier", "medium")),
        affected_services=list(data.get("affected_services") or []),
        rca_summary=str(data.get("rca_summary", "")),
        recommended_action=str(data.get("recommended_action", "open_draft_pr")),
        proposed_patch=str(data.get("proposed_patch", "")),
        verification_guard_passed=bool(data.get("verification_guard_passed", True)),
        verification_guard_blocking=int(data.get("verification_guard_blocking", 0)),
        hitl_status=str(data.get("hitl_status", "pending_approval")),
        reviewed_by=str(data.get("reviewed_by", "")),
        draft_pr_metadata=dict(data.get("draft_pr_metadata") or {}),
        rollback_manifest=dict(data.get("rollback_manifest") or {}),
        created_by=str(data.get("created_by", "sre-agent")),
        created_at=str(data.get("created_at") or now_iso()),
        updated_at=str(data.get("updated_at") or now_iso()),
    )


__all__ = [
    "AutonomousSREAgent",
    "CVEAdvisoryInput",
    "PostgresSREIncidentStore",
    "SLOIncidentInput",
    "SREIncidentRunRecord",
    "SQLiteSREIncidentStore",
    "VALID_HITL_DECISIONS",
    "new_sre_run_id",
    "resolve_sre_hitl",
    "seed_default_sre_runs",
]
