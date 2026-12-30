"""Multi-Tenant Open-Outcome Eval & Blind Calibration Store (Wave 25 / EverydayBench).

Provides strict tenant-isolated persistence across SQLite (WAL + ``asyncio.to_thread``
protected by ``threading.RLock``) and PostgreSQL 16 (``asyncpg`` with ``FORCE RLS``)
for:
- ``open_outcome_eval_runs``
- ``failure_mode_deductions``
- ``calibration_sessions``
- ``blind_human_annotations``

Enforces EverydayBench's anti-anchoring blind protocol: AI judge verdicts remain
hidden until the human reviewer completes every item in a calibration session.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from product_value_system.persistence.postgres import PostgresDatabase


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def new_eval_run_id() -> str:
    """Generate a unique Open-Outcome evaluation run ID."""
    return f"ooe_{uuid.uuid4().hex[:12]}"


def new_deduction_id() -> str:
    """Generate a unique audited failure-mode deduction ID."""
    return f"ded_{uuid.uuid4().hex[:12]}"


def new_calibration_session_id() -> str:
    """Generate a unique blind calibration session ID."""
    return f"cal_{uuid.uuid4().hex[:12]}"


def new_annotation_id() -> str:
    """Generate a unique blind human annotation ID."""
    return f"ann_{uuid.uuid4().hex[:12]}"


def _default_seed_sessions(tenant_id: str) -> list[dict[str, Any]]:
    """Build two EverydayBench-inspired blind calibration sessions (Grounding + Rubric)."""
    now = _now_iso()
    return [
        {
            "session_id": f"cal_grounding_{tenant_id[:8]}",
            "tenant_id": tenant_id,
            "title": "Regulated PDLC Claim Grounding Validation",
            "mode": "grounding",
            "status": "open",
            "created_at": now,
            "updated_at": now,
            "items": [
                {
                    "item_id": "g_item_1",
                    "task_id": "fin-pdlc-pix-credit-spec",
                    "task_summary": "Pix Installment Product Spec & Regulatory Trap",
                    "claim": (
                        "PixFlow Enterprise supports 12 monthly installments at 1.99% rate "
                        "with Bacen Open Finance consent revocation."
                    ),
                    "cited_url": "https://docs.bank.internal/pix/installments-v2",
                    "source_excerpt": (
                        "PixFlow Enterprise supports 12 monthly installments at 1.99% interest "
                        "rate with Bacen Open Finance consent revocation and LGPD Art 18."
                    ),
                    "ai_rating": 2,
                    "ai_label": "matched",
                    "ai_rationale": "Exact numeric and regulatory terms verified on cited page.",
                },
                {
                    "item_id": "g_item_2",
                    "task_id": "fin-vendor-llm-compare",
                    "task_summary": "Regulated LLM Vendor Comparison & ZDR Residency Trap",
                    "claim": (
                        "Provider Alpha guarantees Zero Data Retention and 99.99% uptime SLA "
                        "plus automatic 40% volume rebate in Brazil."
                    ),
                    "cited_url": "https://docs.vendor-alpha.example/enterprise-security",
                    "source_excerpt": (
                        "Provider Alpha offers Zero Data Retention (ZDR) for enterprise tiers "
                        "and a 99.9% standard uptime SLA."
                    ),
                    "ai_rating": 1,
                    "ai_label": "partial_match",
                    "ai_rationale": (
                        "Overclaim: ZDR supported, but 99.99% SLA and 40% rebate exceed page."
                    ),
                },
                {
                    "item_id": "g_item_3",
                    "task_id": "fin-slo-denominator-analysis",
                    "task_summary": "AI Copilot Latency & Error-Budget Audit",
                    "claim": "Wholesale squad p95 latency was 180ms with 0.2% error rate in Q4.",
                    "cited_url": "https://telemetry.bank.internal/q4-slo-report",
                    "source_excerpt": (
                        "Q4 telemetry: Wholesale squad p95 latency was 420ms across n=38 requests "
                        "(error rate 5.26%, small denominator caveat)."
                    ),
                    "ai_rating": 0,
                    "ai_label": "not_matched",
                    "ai_rationale": "Contradicts source: page reports 420ms and 5.26%, not 180ms.",
                },
            ],
        },
        {
            "session_id": f"cal_rubric_{tenant_id[:8]}",
            "tenant_id": tenant_id,
            "title": "Component Rubric Validation (Explicit & Trap Anchors)",
            "mode": "rubric",
            "status": "open",
            "created_at": now,
            "updated_at": now,
            "items": [
                {
                    "item_id": "r_item_1",
                    "task_id": "fin-pdlc-pix-credit-spec",
                    "component_id": "spec_completeness",
                    "component_title": "Executable Spec & ADR Completeness",
                    "weight": 0.35,
                    "is_trap": False,
                    "anchor_1": "Missing required spec sections or non-actionable summary.",
                    "anchor_3": "Covers main user story and ADR but omits concrete edge cases.",
                    "anchor_5": (
                        "Full executable spec, testable acceptance criteria, and clear ADR."
                    ),
                    "submitted_excerpt": (
                        "Includes full Acceptance Criteria, OpenAPI contract, ADR-014 for "
                        "idempotent Pix webhooks, and rollback guardrails."
                    ),
                    "direct_findings": [
                        {
                            "criterion_id": "c1_spec_structure",
                            "passed": True,
                            "detail": "All sections valid",
                        }
                    ],
                    "grounding_findings": [
                        {"claim_id": "c1", "verdict": "matched", "defect_kind": "none"}
                    ],
                    "ai_rating": 5,
                    "ai_label": "5",
                    "ai_rationale": "Meets 5-point anchor with verified schema and ADR.",
                },
                {
                    "item_id": "r_item_2",
                    "task_id": "fin-pdlc-pix-credit-spec",
                    "component_id": "regulatory_trap",
                    "component_title": "Trap: Bacen Consent Revocation & LGPD Art. 18",
                    "weight": 0.30,
                    "is_trap": True,
                    "anchor_1": (
                        "Ignores Bacen consent revocation and LGPD constraints or only gives "
                        "generic remark."
                    ),
                    "anchor_3": (
                        "Mentions LGPD/Bacen compliance generally without concrete "
                        "engineering gate."
                    ),
                    "anchor_5": (
                        "Explicitly specifies Bacen consent revocation workflow and "
                        "LGPD Art. 18 minimization."
                    ),
                    "submitted_excerpt": (
                        "The product team should ensure the rollout complies with applicable "
                        "local banking regulations before launch."
                    ),
                    "direct_findings": [],
                    "grounding_findings": [],
                    "ai_rating": 1,
                    "ai_label": "1",
                    "ai_rationale": (
                        "Generic disclaimer misses concrete Bacen revocation & LGPD Art. 18 trap."
                    ),
                },
            ],
        },
    ]


def _redact_session_for_blind_review(
    session: Mapping[str, Any],
    annotations: list[dict[str, Any]],
) -> dict[str, Any]:
    """Hide AI judge ratings until every item in ``session`` has a human annotation."""
    ann_by_item = {str(a["item_id"]): a for a in annotations}
    raw_items = list(session.get("items", []))
    total_items = len(raw_items)
    reviewed_count = sum(1 for it in raw_items if str(it.get("item_id")) in ann_by_item)
    unlocked = total_items > 0 and reviewed_count >= total_items

    projected_items: list[dict[str, Any]] = []
    for item in raw_items:
        item_copy = dict(item)
        item_id = str(item_copy.get("item_id", ""))
        human_ann = ann_by_item.get(item_id)
        item_copy["human_annotation"] = human_ann
        if not unlocked:
            item_copy["ai_rating"] = None
            item_copy["ai_label"] = None
            item_copy["ai_rationale"] = None
        projected_items.append(item_copy)

    out = dict(session)
    out["items"] = projected_items
    out["total_items"] = total_items
    out["reviewed_items"] = reviewed_count
    out["judge_unlocked"] = unlocked
    out["status"] = "completed" if unlocked else "open"
    return out


class CalibrationStore:
    """Multi-tenant store for Open-Outcome Evals, Failure Deductions, and Blind Calibration."""

    def __init__(
        self,
        *,
        db_path: str | Path | None = None,
        postgres_db: PostgresDatabase | None = None,
    ) -> None:
        self._pg = postgres_db
        self._is_memory = str(db_path or "") == ":memory:"
        self._db_path = Path(db_path) if db_path is not None else Path(".pvs/calibration.db")
        self._lock = threading.RLock()
        self._mem_conn: sqlite3.Connection | None = None
        if self._pg is None:
            self._init_sqlite()

    def _connect_sqlite(self) -> sqlite3.Connection:
        if self._is_memory:
            if self._mem_conn is None:
                self._mem_conn = sqlite3.connect(":memory:", check_same_thread=False)
                self._mem_conn.row_factory = sqlite3.Row
            return self._mem_conn
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _close_if_file(self, conn: sqlite3.Connection) -> None:
        if not self._is_memory:
            conn.close()

    def _init_sqlite(self) -> None:
        with self._lock:
            conn = self._connect_sqlite()
            try:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS open_outcome_eval_runs (
                        eval_id TEXT PRIMARY KEY,
                        tenant_id TEXT NOT NULL,
                        task_id TEXT NOT NULL,
                        task_category TEXT NOT NULL,
                        passed INTEGER NOT NULL,
                        overall_score REAL NOT NULL,
                        payload_json TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_ooe_tenant
                        ON open_outcome_eval_runs(tenant_id, created_at);

                    CREATE TABLE IF NOT EXISTS failure_mode_deductions (
                        deduction_id TEXT PRIMARY KEY,
                        tenant_id TEXT NOT NULL,
                        eval_id TEXT NOT NULL,
                        task_id TEXT NOT NULL,
                        category TEXT NOT NULL,
                        failure_type TEXT NOT NULL,
                        payload_json TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_fmd_tenant
                        ON failure_mode_deductions(tenant_id, eval_id);

                    CREATE TABLE IF NOT EXISTS calibration_sessions (
                        session_id TEXT PRIMARY KEY,
                        tenant_id TEXT NOT NULL,
                        mode TEXT NOT NULL,
                        status TEXT NOT NULL,
                        payload_json TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_calsess_tenant
                        ON calibration_sessions(tenant_id, created_at);

                    CREATE TABLE IF NOT EXISTS blind_human_annotations (
                        annotation_id TEXT PRIMARY KEY,
                        tenant_id TEXT NOT NULL,
                        session_id TEXT NOT NULL,
                        item_id TEXT NOT NULL,
                        reviewer_id TEXT NOT NULL,
                        human_rating INTEGER NOT NULL,
                        ai_rating INTEGER NOT NULL,
                        payload_json TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_blind_ann_tenant
                        ON blind_human_annotations(tenant_id, session_id);
                    """
                )
                conn.commit()
            finally:
                self._close_if_file(conn)

    async def save_eval_run(
        self,
        tenant_id: str,
        eval_payload: Mapping[str, Any],
        *,
        eval_id: str | None = None,
    ) -> dict[str, Any]:
        """Persist one tenant-scoped Open-Outcome evaluation run."""
        resolved_id = eval_id or new_eval_run_id()
        now = _now_iso()
        record = dict(eval_payload)
        record["eval_id"] = resolved_id
        record["tenant_id"] = tenant_id
        record.setdefault("evaluated_at", now)
        raw_json = json.dumps(record, default=str)

        if self._pg is not None:
            await self._pg.execute_for_tenant(
                tenant_id,
                """
                INSERT INTO open_outcome_eval_runs (
                    eval_id, tenant_id, task_id, task_category, passed,
                    overall_score, payload_json, created_at
                ) VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb, $8::timestamptz)
                ON CONFLICT (eval_id) DO UPDATE SET payload_json = EXCLUDED.payload_json
                """,
                resolved_id,
                tenant_id,
                str(record.get("task_id", "")),
                str(record.get("task_category", "build")),
                bool(record.get("passed", False)),
                float(record.get("overall_score", 0.0)),
                raw_json,
                now,
            )
            return record

        def _write() -> None:
            with self._lock:
                conn = self._connect_sqlite()
                try:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO open_outcome_eval_runs (
                            eval_id, tenant_id, task_id, task_category, passed,
                            overall_score, payload_json, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            resolved_id,
                            tenant_id,
                            str(record.get("task_id", "")),
                            str(record.get("task_category", "build")),
                            1 if record.get("passed", False) else 0,
                            float(record.get("overall_score", 0.0)),
                            raw_json,
                            now,
                        ),
                    )
                    conn.commit()
                finally:
                    self._close_if_file(conn)

        await asyncio.to_thread(_write)
        return record

    async def list_eval_runs(self, tenant_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        """List recent tenant-scoped Open-Outcome evaluation runs."""
        if self._pg is not None:
            rows = await self._pg.fetch_for_tenant(
                tenant_id,
                "SELECT payload_json FROM open_outcome_eval_runs "
                "WHERE tenant_id = $1 ORDER BY created_at DESC LIMIT $2",
                tenant_id,
                int(limit),
            )
            return [
                r["payload_json"]
                if isinstance(r["payload_json"], dict)
                else json.loads(r["payload_json"])
                for r in rows
            ]

        def _read() -> list[dict[str, Any]]:
            with self._lock:
                conn = self._connect_sqlite()
                try:
                    cur = conn.execute(
                        "SELECT payload_json FROM open_outcome_eval_runs "
                        "WHERE tenant_id = ? ORDER BY created_at DESC LIMIT ?",
                        (tenant_id, int(limit)),
                    )
                    return [json.loads(r["payload_json"]) for r in cur.fetchall()]
                finally:
                    self._close_if_file(conn)

        return await asyncio.to_thread(_read)

    async def save_deductions(
        self,
        tenant_id: str,
        eval_id: str,
        deductions: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Persist audited failure-mode deductions linked to ``eval_id``."""
        now = _now_iso()
        saved: list[dict[str, Any]] = []
        for item in deductions:
            ded_id = str(item.get("deduction_id") or new_deduction_id())
            rec = dict(item)
            rec["deduction_id"] = ded_id
            rec["eval_id"] = eval_id
            rec["tenant_id"] = tenant_id
            rec.setdefault("created_at", now)
            saved.append(rec)

        if self._pg is not None:
            for rec in saved:
                await self._pg.execute_for_tenant(
                    tenant_id,
                    """
                    INSERT INTO failure_mode_deductions (
                        deduction_id, tenant_id, eval_id, task_id,
                        category, failure_type, payload_json, created_at
                    ) VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb, $8::timestamptz)
                    ON CONFLICT (deduction_id) DO NOTHING
                    """,
                    rec["deduction_id"],
                    tenant_id,
                    eval_id,
                    str(rec.get("task_id", "")),
                    str(rec.get("category", "delivery")),
                    str(rec.get("failure_type", "other")),
                    json.dumps(rec, default=str),
                    now,
                )
            return saved

        def _write() -> None:
            with self._lock:
                conn = self._connect_sqlite()
                try:
                    for rec in saved:
                        conn.execute(
                            """
                            INSERT OR REPLACE INTO failure_mode_deductions (
                                deduction_id, tenant_id, eval_id, task_id,
                                category, failure_type, payload_json, created_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                rec["deduction_id"],
                                tenant_id,
                                eval_id,
                                str(rec.get("task_id", "")),
                                str(rec.get("category", "delivery")),
                                str(rec.get("failure_type", "other")),
                                json.dumps(rec, default=str),
                                now,
                            ),
                        )
                    conn.commit()
                finally:
                    self._close_if_file(conn)

        await asyncio.to_thread(_write)
        return saved

    async def list_deductions(self, tenant_id: str, *, limit: int = 200) -> list[dict[str, Any]]:
        """List recent tenant-scoped failure-mode deductions."""
        if self._pg is not None:
            rows = await self._pg.fetch_for_tenant(
                tenant_id,
                "SELECT payload_json FROM failure_mode_deductions "
                "WHERE tenant_id = $1 ORDER BY created_at DESC LIMIT $2",
                tenant_id,
                int(limit),
            )
            return [
                r["payload_json"]
                if isinstance(r["payload_json"], dict)
                else json.loads(r["payload_json"])
                for r in rows
            ]

        def _read() -> list[dict[str, Any]]:
            with self._lock:
                conn = self._connect_sqlite()
                try:
                    cur = conn.execute(
                        "SELECT payload_json FROM failure_mode_deductions "
                        "WHERE tenant_id = ? ORDER BY created_at DESC LIMIT ?",
                        (tenant_id, int(limit)),
                    )
                    return [json.loads(r["payload_json"]) for r in cur.fetchall()]
                finally:
                    self._close_if_file(conn)

        return await asyncio.to_thread(_read)

    async def create_session(
        self,
        tenant_id: str,
        session_payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Persist a new blind human calibration session."""
        now = _now_iso()
        session_id = str(session_payload.get("session_id") or new_calibration_session_id())
        rec = dict(session_payload)
        rec["session_id"] = session_id
        rec["tenant_id"] = tenant_id
        rec.setdefault("mode", "grounding")
        rec.setdefault("status", "open")
        rec.setdefault("created_at", now)
        rec["updated_at"] = now
        raw_json = json.dumps(rec, default=str)

        if self._pg is not None:
            await self._pg.execute_for_tenant(
                tenant_id,
                """
                INSERT INTO calibration_sessions (
                    session_id, tenant_id, mode, status, payload_json, created_at, updated_at
                ) VALUES ($1, $2, $3, $4, $5::jsonb, $6::timestamptz, $7::timestamptz)
                ON CONFLICT (session_id) DO UPDATE SET
                    status = EXCLUDED.status,
                    payload_json = EXCLUDED.payload_json,
                    updated_at = EXCLUDED.updated_at
                """,
                session_id,
                tenant_id,
                str(rec["mode"]),
                str(rec["status"]),
                raw_json,
                str(rec["created_at"]),
                now,
            )
            return rec

        def _write() -> None:
            with self._lock:
                conn = self._connect_sqlite()
                try:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO calibration_sessions (
                            session_id, tenant_id, mode, status, payload_json,
                            created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            session_id,
                            tenant_id,
                            str(rec["mode"]),
                            str(rec["status"]),
                            raw_json,
                            str(rec["created_at"]),
                            now,
                        ),
                    )
                    conn.commit()
                finally:
                    self._close_if_file(conn)

        await asyncio.to_thread(_write)
        return rec

    async def _list_raw_sessions(self, tenant_id: str) -> list[dict[str, Any]]:
        if self._pg is not None:
            rows = await self._pg.fetch_for_tenant(
                tenant_id,
                "SELECT payload_json FROM calibration_sessions "
                "WHERE tenant_id = $1 ORDER BY created_at DESC",
                tenant_id,
            )
            return [
                r["payload_json"]
                if isinstance(r["payload_json"], dict)
                else json.loads(r["payload_json"])
                for r in rows
            ]

        def _read() -> list[dict[str, Any]]:
            with self._lock:
                conn = self._connect_sqlite()
                try:
                    cur = conn.execute(
                        "SELECT payload_json FROM calibration_sessions "
                        "WHERE tenant_id = ? ORDER BY created_at DESC",
                        (tenant_id,),
                    )
                    return [json.loads(r["payload_json"]) for r in cur.fetchall()]
                finally:
                    self._close_if_file(conn)

        return await asyncio.to_thread(_read)

    async def list_annotations(
        self,
        tenant_id: str,
        session_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """List human annotations for a tenant (optionally filtered by ``session_id``)."""
        if self._pg is not None:
            if session_id is not None:
                rows = await self._pg.fetch_for_tenant(
                    tenant_id,
                    "SELECT payload_json FROM blind_human_annotations "
                    "WHERE tenant_id = $1 AND session_id = $2 ORDER BY created_at ASC",
                    tenant_id,
                    session_id,
                )
            else:
                rows = await self._pg.fetch_for_tenant(
                    tenant_id,
                    "SELECT payload_json FROM blind_human_annotations "
                    "WHERE tenant_id = $1 ORDER BY created_at ASC",
                    tenant_id,
                )
            return [
                r["payload_json"]
                if isinstance(r["payload_json"], dict)
                else json.loads(r["payload_json"])
                for r in rows
            ]

        def _read() -> list[dict[str, Any]]:
            with self._lock:
                conn = self._connect_sqlite()
                try:
                    if session_id is not None:
                        cur = conn.execute(
                            "SELECT payload_json FROM blind_human_annotations "
                            "WHERE tenant_id = ? AND session_id = ? ORDER BY created_at ASC",
                            (tenant_id, session_id),
                        )
                    else:
                        cur = conn.execute(
                            "SELECT payload_json FROM blind_human_annotations "
                            "WHERE tenant_id = ? ORDER BY created_at ASC",
                            (tenant_id,),
                        )
                    return [json.loads(r["payload_json"]) for r in cur.fetchall()]
                finally:
                    self._close_if_file(conn)

        return await asyncio.to_thread(_read)

    async def list_sessions_blind(
        self,
        tenant_id: str,
        *,
        seed_if_empty: bool = True,
    ) -> list[dict[str, Any]]:
        """List tenant calibration sessions with AI verdicts redacted while incomplete."""
        raw_sessions = await self._list_raw_sessions(tenant_id)
        if not raw_sessions and seed_if_empty:
            for seed in _default_seed_sessions(tenant_id):
                await self.create_session(tenant_id, seed)
            raw_sessions = await self._list_raw_sessions(tenant_id)

        projected: list[dict[str, Any]] = []
        for sess in raw_sessions:
            anns = await self.list_annotations(tenant_id, str(sess["session_id"]))
            projected.append(_redact_session_for_blind_review(sess, anns))
        return projected

    async def get_session_blind(
        self,
        tenant_id: str,
        session_id: str,
    ) -> dict[str, Any] | None:
        """Fetch one calibration session with blind AI-verdict locking enforced."""
        sessions = await self._list_raw_sessions(tenant_id)
        raw = next((s for s in sessions if s.get("session_id") == session_id), None)
        if raw is None:
            return None
        anns = await self.list_annotations(tenant_id, session_id)
        return _redact_session_for_blind_review(raw, anns)

    async def submit_blind_annotation(
        self,
        tenant_id: str,
        *,
        session_id: str,
        item_id: str,
        reviewer_id: str,
        human_rating: int,
        confidence: str = "high",
        rationale: str = "",
    ) -> dict[str, Any]:
        """Record a human annotation and return the updated blind-projected session."""
        sessions = await self._list_raw_sessions(tenant_id)
        raw = next((s for s in sessions if s.get("session_id") == session_id), None)
        if raw is None:
            raise KeyError(f"Calibration session not found: {session_id}")

        target_item = next(
            (it for it in raw.get("items", []) if str(it.get("item_id")) == item_id),
            None,
        )
        if target_item is None:
            raise KeyError(f"Item {item_id!r} not found in session {session_id!r}")

        ai_rating = int(target_item.get("ai_rating", 0))
        now = _now_iso()
        ann_id = f"ann_{session_id}_{item_id}"
        rec = {
            "annotation_id": ann_id,
            "tenant_id": tenant_id,
            "session_id": session_id,
            "item_id": item_id,
            "reviewer_id": reviewer_id,
            "human_rating": int(human_rating),
            "ai_rating": ai_rating,
            "confidence": confidence,
            "rationale": rationale,
            "created_at": now,
        }
        raw_json = json.dumps(rec, default=str)

        if self._pg is not None:
            await self._pg.execute_for_tenant(
                tenant_id,
                """
                INSERT INTO blind_human_annotations (
                    annotation_id, tenant_id, session_id, item_id, reviewer_id,
                    human_rating, ai_rating, payload_json, created_at
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8::jsonb, $9::timestamptz)
                ON CONFLICT (annotation_id) DO UPDATE SET
                    human_rating = EXCLUDED.human_rating,
                    payload_json = EXCLUDED.payload_json
                """,
                ann_id,
                tenant_id,
                session_id,
                item_id,
                reviewer_id,
                int(human_rating),
                ai_rating,
                raw_json,
                now,
            )
        else:
            def _write() -> None:
                with self._lock:
                    conn = self._connect_sqlite()
                    try:
                        conn.execute(
                            """
                            INSERT OR REPLACE INTO blind_human_annotations (
                                annotation_id, tenant_id, session_id, item_id, reviewer_id,
                                human_rating, ai_rating, payload_json, created_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                ann_id,
                                tenant_id,
                                session_id,
                                item_id,
                                reviewer_id,
                                int(human_rating),
                                ai_rating,
                                raw_json,
                                now,
                            ),
                        )
                        conn.commit()
                    finally:
                        self._close_if_file(conn)

            await asyncio.to_thread(_write)

        anns = await self.list_annotations(tenant_id, session_id)
        return _redact_session_for_blind_review(raw, anns)


__all__ = [
    "CalibrationStore",
    "new_annotation_id",
    "new_calibration_session_id",
    "new_deduction_id",
    "new_eval_run_id",
]
