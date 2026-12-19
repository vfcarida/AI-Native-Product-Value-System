"""Async SQLite store for Specs, ADRs, Delivery Board Work Items & Outcomes (Wave 11.3+11.4).

Shares the same local SQLite database path as ``SQLiteProductPlatformStore`` while
keeping each domain table's CRUD focused, thread-safe, and non-blocking via
``asyncio.to_thread`` + ``threading.RLock``.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar

_T = TypeVar("_T")

VALID_BOARD_COLUMNS: tuple[str, ...] = (
    "discovery",
    "spec_ready",
    "queued",
    "in_progress",
    "ci_review",
    "green_lane",
    "shipped",
    "measuring",
)
VALID_SPEC_STATUSES: frozenset[str] = frozenset({"draft", "in_review", "approved"})
VALID_ADR_STATUSES: frozenset[str] = frozenset({"proposed", "accepted", "deprecated", "superseded"})


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _loads_json(raw: Any, default: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


@dataclass
class ProductSpecRecord:
    """Executable Product Specification co-authored by PM, Designer, and Engineers."""

    spec_id: str
    tenant_id: str
    title: str
    initiative_id: str | None = None
    problem_statement: str = ""
    acceptance_criteria: list[str] = field(default_factory=list)
    ux_prototype_url: str = ""
    ux_states: list[str] = field(default_factory=list)
    completeness_score: float = 0.0
    validation_issues: list[dict[str, Any]] = field(default_factory=list)
    four_agent_review: dict[str, Any] = field(default_factory=dict)
    status: str = "draft"
    created_by: str = "system"
    created_at: str = field(default_factory=_now_iso)
    updated_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize executable spec record to a JSON-safe dictionary."""
        return {
            "spec_id": self.spec_id,
            "tenant_id": self.tenant_id,
            "initiative_id": self.initiative_id,
            "title": self.title,
            "problem_statement": self.problem_statement,
            "acceptance_criteria": list(self.acceptance_criteria),
            "ux_prototype_url": self.ux_prototype_url,
            "ux_states": list(self.ux_states),
            "completeness_score": round(self.completeness_score, 1),
            "validation_issues": list(self.validation_issues),
            "four_agent_review": dict(self.four_agent_review),
            "status": self.status,
            "created_by": self.created_by,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class ProductADRRecord:
    """Architecture Decision Record linked to an Initiative and Executable Spec."""

    adr_id: str
    tenant_id: str
    title: str
    initiative_id: str | None = None
    spec_id: str | None = None
    status: str = "proposed"
    context: str = ""
    decision: str = ""
    consequences: list[str] = field(default_factory=list)
    created_by: str = "system"
    created_at: str = field(default_factory=_now_iso)
    updated_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize ADR record to a JSON-safe dictionary."""
        return {
            "adr_id": self.adr_id,
            "tenant_id": self.tenant_id,
            "initiative_id": self.initiative_id,
            "spec_id": self.spec_id,
            "title": self.title,
            "status": self.status,
            "context": self.context,
            "decision": self.decision,
            "consequences": list(self.consequences),
            "created_by": self.created_by,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class WorkItemRecord:
    """Product Delivery Board card assignable to a human engineer or autonomous agent."""

    item_id: str
    tenant_id: str
    title: str
    description: str = ""
    initiative_id: str | None = None
    column_name: str = "queued"
    assignee_type: str = "human"
    assignee_id: str = ""
    spec_id: str | None = None
    run_id: str | None = None
    external_ref: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=_now_iso)
    updated_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize board work item to a JSON-safe dictionary."""
        return {
            "item_id": self.item_id,
            "tenant_id": self.tenant_id,
            "initiative_id": self.initiative_id,
            "title": self.title,
            "description": self.description,
            "column_name": self.column_name,
            "assignee_type": self.assignee_type,
            "assignee_id": self.assignee_id,
            "spec_id": self.spec_id,
            "run_id": self.run_id,
            "external_ref": self.external_ref,
            "metadata": dict(self.metadata),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class ProductOutcomeRecord:
    """Post-launch causal outcome measurement comparing Digital Twin forecast vs. reality."""

    outcome_id: str
    tenant_id: str
    metric_name: str
    initiative_id: str | None = None
    baseline_value: float = 0.0
    twin_predicted_delta_pct: float = 0.0
    actual_value: float = 0.0
    actual_delta_pct: float = 0.0
    causal_lift_pct: float = 0.0
    attribution_method: str = "did"
    confidence_interval: list[float] = field(default_factory=list)
    ai_cost_usd: float = 0.0
    estimated_value_usd: float = 0.0
    roi_multiple: float = 0.0
    calibration_note: str = ""
    created_by: str = "system"
    created_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize post-launch outcome record to a JSON-safe dictionary."""
        return {
            "outcome_id": self.outcome_id,
            "tenant_id": self.tenant_id,
            "initiative_id": self.initiative_id,
            "metric_name": self.metric_name,
            "baseline_value": round(self.baseline_value, 4),
            "twin_predicted_delta_pct": round(self.twin_predicted_delta_pct, 2),
            "actual_value": round(self.actual_value, 4),
            "actual_delta_pct": round(self.actual_delta_pct, 2),
            "causal_lift_pct": round(self.causal_lift_pct, 2),
            "attribution_method": self.attribution_method,
            "confidence_interval": list(self.confidence_interval),
            "ai_cost_usd": round(self.ai_cost_usd, 2),
            "estimated_value_usd": round(self.estimated_value_usd, 2),
            "roi_multiple": round(self.roi_multiple, 2),
            "calibration_note": self.calibration_note,
            "created_by": self.created_by,
            "created_at": self.created_at,
        }


_SQLITE_DELIVERY_SCHEMA = """
CREATE TABLE IF NOT EXISTS product_specs (
    spec_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    initiative_id TEXT,
    title TEXT NOT NULL,
    problem_statement TEXT NOT NULL DEFAULT '',
    acceptance_criteria_json TEXT NOT NULL DEFAULT '[]',
    ux_prototype_url TEXT NOT NULL DEFAULT '',
    ux_states_json TEXT NOT NULL DEFAULT '[]',
    completeness_score REAL NOT NULL DEFAULT 0.0,
    validation_issues_json TEXT NOT NULL DEFAULT '[]',
    four_agent_review_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'draft',
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_product_specs_tenant_init
    ON product_specs(tenant_id, initiative_id);

CREATE TABLE IF NOT EXISTS product_adrs (
    adr_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    initiative_id TEXT,
    spec_id TEXT,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'proposed',
    context TEXT NOT NULL DEFAULT '',
    decision TEXT NOT NULL DEFAULT '',
    consequences_json TEXT NOT NULL DEFAULT '[]',
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_product_adrs_tenant_spec ON product_adrs(tenant_id, spec_id);

CREATE TABLE IF NOT EXISTS work_items (
    item_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    initiative_id TEXT,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    column_name TEXT NOT NULL DEFAULT 'queued',
    assignee_type TEXT NOT NULL DEFAULT 'human',
    assignee_id TEXT NOT NULL DEFAULT '',
    spec_id TEXT,
    run_id TEXT,
    external_ref TEXT NOT NULL DEFAULT '',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_work_items_tenant_col ON work_items(tenant_id, column_name);

CREATE TABLE IF NOT EXISTS product_outcomes (
    outcome_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    initiative_id TEXT,
    metric_name TEXT NOT NULL,
    baseline_value REAL NOT NULL DEFAULT 0.0,
    twin_predicted_delta_pct REAL NOT NULL DEFAULT 0.0,
    actual_value REAL NOT NULL DEFAULT 0.0,
    actual_delta_pct REAL NOT NULL DEFAULT 0.0,
    causal_lift_pct REAL NOT NULL DEFAULT 0.0,
    attribution_method TEXT NOT NULL DEFAULT 'did',
    confidence_interval_json TEXT NOT NULL DEFAULT '[]',
    ai_cost_usd REAL NOT NULL DEFAULT 0.0,
    estimated_value_usd REAL NOT NULL DEFAULT 0.0,
    roi_multiple REAL NOT NULL DEFAULT 0.0,
    calibration_note TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_product_outcomes_tenant_init
    ON product_outcomes(tenant_id, initiative_id);
"""


class SQLiteDeliveryStore:
    """Non-blocking SQLite store for Wave 11.3+11.4 Specs, ADRs, Board, and Outcomes."""

    def __init__(self, db_path: Path | str = ":memory:") -> None:
        self.db_path = str(db_path)
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None

    async def _run_db(self, fn: Callable[..., _T], *args: Any, **kwargs: Any) -> _T:
        def _locked() -> _T:
            with self._lock:
                return fn(*args, **kwargs)

        return await asyncio.to_thread(_locked)

    def _initialize_sync(self) -> None:
        if self._conn is not None:
            return
        is_mem = self.db_path == ":memory:"
        if not is_mem:
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path, timeout=30.0, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA busy_timeout = 5000")
        if not is_mem:
            self._conn.execute("PRAGMA journal_mode = WAL")
            self._conn.execute("PRAGMA synchronous = NORMAL")
        self._conn.executescript(_SQLITE_DELIVERY_SCHEMA)
        self._conn.commit()

    def _conn_or_init(self) -> sqlite3.Connection:
        if self._conn is None:
            self._initialize_sync()
        assert self._conn is not None
        return self._conn

    async def initialize(self) -> None:
        """Initialize the delivery tables off the event loop."""
        await self._run_db(self._initialize_sync)

    async def close(self) -> None:
        """Close the SQLite connection cleanly."""

        def _close_sync() -> None:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

        await self._run_db(_close_sync)

    # ------------------------------------------------------------------
    # Executable Specs
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_spec(r: sqlite3.Row) -> ProductSpecRecord:
        return ProductSpecRecord(
            spec_id=str(r["spec_id"]),
            tenant_id=str(r["tenant_id"]),
            initiative_id=str(r["initiative_id"]) if r["initiative_id"] else None,
            title=str(r["title"]),
            problem_statement=str(r["problem_statement"]),
            acceptance_criteria=list(_loads_json(r["acceptance_criteria_json"], [])),
            ux_prototype_url=str(r["ux_prototype_url"]),
            ux_states=list(_loads_json(r["ux_states_json"], [])),
            completeness_score=float(r["completeness_score"]),
            validation_issues=list(_loads_json(r["validation_issues_json"], [])),
            four_agent_review=dict(_loads_json(r["four_agent_review_json"], {})),
            status=str(r["status"]),
            created_by=str(r["created_by"]),
            created_at=str(r["created_at"]),
            updated_at=str(r["updated_at"]),
        )

    async def upsert_spec(self, rec: ProductSpecRecord) -> ProductSpecRecord:
        """Insert or update a tenant-scoped executable specification."""

        def _sync() -> ProductSpecRecord:
            conn = self._conn_or_init()
            rec.updated_at = _now_iso()
            conn.execute(
                """
                INSERT INTO product_specs (
                    spec_id, tenant_id, initiative_id, title, problem_statement,
                    acceptance_criteria_json, ux_prototype_url, ux_states_json,
                    completeness_score, validation_issues_json, four_agent_review_json,
                    status, created_by, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(spec_id) DO UPDATE SET
                    title = excluded.title,
                    problem_statement = excluded.problem_statement,
                    acceptance_criteria_json = excluded.acceptance_criteria_json,
                    ux_prototype_url = excluded.ux_prototype_url,
                    ux_states_json = excluded.ux_states_json,
                    completeness_score = excluded.completeness_score,
                    validation_issues_json = excluded.validation_issues_json,
                    four_agent_review_json = excluded.four_agent_review_json,
                    status = excluded.status,
                    updated_at = excluded.updated_at
                """,
                (
                    rec.spec_id,
                    rec.tenant_id,
                    rec.initiative_id,
                    rec.title,
                    rec.problem_statement,
                    json.dumps(rec.acceptance_criteria),
                    rec.ux_prototype_url,
                    json.dumps(rec.ux_states),
                    float(rec.completeness_score),
                    json.dumps(rec.validation_issues),
                    json.dumps(rec.four_agent_review),
                    rec.status,
                    rec.created_by,
                    rec.created_at,
                    rec.updated_at,
                ),
            )
            conn.commit()
            return rec

        return await self._run_db(_sync)

    async def get_spec(self, spec_id: str, *, tenant_id: str) -> ProductSpecRecord | None:
        """Fetch a single executable spec scoped to ``tenant_id``."""

        def _sync() -> ProductSpecRecord | None:
            r = self._conn_or_init().execute(
                "SELECT * FROM product_specs WHERE spec_id = ? AND tenant_id = ?",
                (spec_id, tenant_id),
            ).fetchone()
            return None if r is None else self._row_to_spec(r)

        return await self._run_db(_sync)

    async def list_specs(
        self, *, tenant_id: str, initiative_id: str | None = None
    ) -> list[ProductSpecRecord]:
        """List executable specifications for ``tenant_id``."""

        def _sync() -> list[ProductSpecRecord]:
            conn = self._conn_or_init()
            if initiative_id:
                rows = conn.execute(
                    "SELECT * FROM product_specs WHERE tenant_id = ? AND initiative_id = ? "
                    "ORDER BY updated_at DESC",
                    (tenant_id, initiative_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM product_specs WHERE tenant_id = ? ORDER BY updated_at DESC",
                    (tenant_id,),
                ).fetchall()
            return [self._row_to_spec(r) for r in rows]

        return await self._run_db(_sync)

    # ------------------------------------------------------------------
    # ADRs
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_adr(r: sqlite3.Row) -> ProductADRRecord:
        return ProductADRRecord(
            adr_id=str(r["adr_id"]),
            tenant_id=str(r["tenant_id"]),
            initiative_id=str(r["initiative_id"]) if r["initiative_id"] else None,
            spec_id=str(r["spec_id"]) if r["spec_id"] else None,
            title=str(r["title"]),
            status=str(r["status"]),
            context=str(r["context"]),
            decision=str(r["decision"]),
            consequences=list(_loads_json(r["consequences_json"], [])),
            created_by=str(r["created_by"]),
            created_at=str(r["created_at"]),
            updated_at=str(r["updated_at"]),
        )

    async def upsert_adr(self, rec: ProductADRRecord) -> ProductADRRecord:
        """Insert or update an Architecture Decision Record."""

        def _sync() -> ProductADRRecord:
            conn = self._conn_or_init()
            rec.updated_at = _now_iso()
            conn.execute(
                """
                INSERT INTO product_adrs (
                    adr_id, tenant_id, initiative_id, spec_id, title, status,
                    context, decision, consequences_json, created_by, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(adr_id) DO UPDATE SET
                    title = excluded.title,
                    status = excluded.status,
                    context = excluded.context,
                    decision = excluded.decision,
                    consequences_json = excluded.consequences_json,
                    updated_at = excluded.updated_at
                """,
                (
                    rec.adr_id,
                    rec.tenant_id,
                    rec.initiative_id,
                    rec.spec_id,
                    rec.title,
                    rec.status,
                    rec.context,
                    rec.decision,
                    json.dumps(rec.consequences),
                    rec.created_by,
                    rec.created_at,
                    rec.updated_at,
                ),
            )
            conn.commit()
            return rec

        return await self._run_db(_sync)

    async def get_adr(self, adr_id: str, *, tenant_id: str) -> ProductADRRecord | None:
        """Fetch an ADR by ID scoped to ``tenant_id``."""

        def _sync() -> ProductADRRecord | None:
            r = self._conn_or_init().execute(
                "SELECT * FROM product_adrs WHERE adr_id = ? AND tenant_id = ?",
                (adr_id, tenant_id),
            ).fetchone()
            return None if r is None else self._row_to_adr(r)

        return await self._run_db(_sync)

    async def list_adrs(
        self,
        *,
        tenant_id: str,
        initiative_id: str | None = None,
        spec_id: str | None = None,
    ) -> list[ProductADRRecord]:
        """List ADRs filtered by optional initiative or spec."""

        def _sync() -> list[ProductADRRecord]:
            clauses = ["tenant_id = ?"]
            params: list[Any] = [tenant_id]
            if initiative_id:
                clauses.append("initiative_id = ?")
                params.append(initiative_id)
            if spec_id:
                clauses.append("spec_id = ?")
                params.append(spec_id)
            where = " AND ".join(clauses)
            rows = self._conn_or_init().execute(
                f"SELECT * FROM product_adrs WHERE {where} ORDER BY updated_at DESC",
                params,
            ).fetchall()
            return [self._row_to_adr(r) for r in rows]

        return await self._run_db(_sync)

    # ------------------------------------------------------------------
    # Product Delivery Board Work Items
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_work_item(r: sqlite3.Row) -> WorkItemRecord:
        return WorkItemRecord(
            item_id=str(r["item_id"]),
            tenant_id=str(r["tenant_id"]),
            initiative_id=str(r["initiative_id"]) if r["initiative_id"] else None,
            title=str(r["title"]),
            description=str(r["description"]),
            column_name=str(r["column_name"]),
            assignee_type=str(r["assignee_type"]),
            assignee_id=str(r["assignee_id"]),
            spec_id=str(r["spec_id"]) if r["spec_id"] else None,
            run_id=str(r["run_id"]) if r["run_id"] else None,
            external_ref=str(r["external_ref"]),
            metadata=dict(_loads_json(r["metadata_json"], {})),
            created_at=str(r["created_at"]),
            updated_at=str(r["updated_at"]),
        )

    async def upsert_work_item(self, rec: WorkItemRecord) -> WorkItemRecord:
        """Create or update a Delivery Board card."""

        def _sync() -> WorkItemRecord:
            conn = self._conn_or_init()
            rec.updated_at = _now_iso()
            conn.execute(
                """
                INSERT INTO work_items (
                    item_id, tenant_id, initiative_id, title, description,
                    column_name, assignee_type, assignee_id, spec_id, run_id,
                    external_ref, metadata_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(item_id) DO UPDATE SET
                    title = excluded.title,
                    description = excluded.description,
                    column_name = excluded.column_name,
                    assignee_type = excluded.assignee_type,
                    assignee_id = excluded.assignee_id,
                    spec_id = excluded.spec_id,
                    run_id = excluded.run_id,
                    external_ref = excluded.external_ref,
                    metadata_json = excluded.metadata_json,
                    updated_at = excluded.updated_at
                """,
                (
                    rec.item_id,
                    rec.tenant_id,
                    rec.initiative_id,
                    rec.title,
                    rec.description,
                    rec.column_name,
                    rec.assignee_type,
                    rec.assignee_id,
                    rec.spec_id,
                    rec.run_id,
                    rec.external_ref,
                    json.dumps(rec.metadata),
                    rec.created_at,
                    rec.updated_at,
                ),
            )
            conn.commit()
            return rec

        return await self._run_db(_sync)

    async def get_work_item(self, item_id: str, *, tenant_id: str) -> WorkItemRecord | None:
        """Fetch a single board work item scoped to ``tenant_id``."""

        def _sync() -> WorkItemRecord | None:
            r = self._conn_or_init().execute(
                "SELECT * FROM work_items WHERE item_id = ? AND tenant_id = ?",
                (item_id, tenant_id),
            ).fetchone()
            return None if r is None else self._row_to_work_item(r)

        return await self._run_db(_sync)

    async def list_work_items(
        self,
        *,
        tenant_id: str,
        initiative_id: str | None = None,
        column_name: str | None = None,
    ) -> list[WorkItemRecord]:
        """List board work items filtered by initiative and/or lifecycle column."""

        def _sync() -> list[WorkItemRecord]:
            clauses = ["tenant_id = ?"]
            params: list[Any] = [tenant_id]
            if initiative_id:
                clauses.append("initiative_id = ?")
                params.append(initiative_id)
            if column_name:
                clauses.append("column_name = ?")
                params.append(column_name)
            where = " AND ".join(clauses)
            rows = self._conn_or_init().execute(
                f"SELECT * FROM work_items WHERE {where} ORDER BY updated_at DESC",
                params,
            ).fetchall()
            return [self._row_to_work_item(r) for r in rows]

        return await self._run_db(_sync)

    async def delete_work_item(self, item_id: str, *, tenant_id: str) -> bool:
        """Delete a board card scoped to ``tenant_id``."""

        def _sync() -> bool:
            conn = self._conn_or_init()
            cur = conn.execute(
                "DELETE FROM work_items WHERE item_id = ? AND tenant_id = ?",
                (item_id, tenant_id),
            )
            conn.commit()
            return cur.rowcount > 0

        return await self._run_db(_sync)

    # ------------------------------------------------------------------
    # Post-Launch Outcomes & Causal ROI
    # ------------------------------------------------------------------

    async def save_outcome(self, rec: ProductOutcomeRecord) -> ProductOutcomeRecord:
        """Persist a post-launch causal outcome and Twin-vs-Reality calibration record."""

        def _sync() -> ProductOutcomeRecord:
            conn = self._conn_or_init()
            conn.execute(
                """
                INSERT OR REPLACE INTO product_outcomes (
                    outcome_id, tenant_id, initiative_id, metric_name, baseline_value,
                    twin_predicted_delta_pct, actual_value, actual_delta_pct,
                    causal_lift_pct, attribution_method, confidence_interval_json,
                    ai_cost_usd, estimated_value_usd, roi_multiple, calibration_note,
                    created_by, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec.outcome_id,
                    rec.tenant_id,
                    rec.initiative_id,
                    rec.metric_name,
                    float(rec.baseline_value),
                    float(rec.twin_predicted_delta_pct),
                    float(rec.actual_value),
                    float(rec.actual_delta_pct),
                    float(rec.causal_lift_pct),
                    rec.attribution_method,
                    json.dumps(rec.confidence_interval),
                    float(rec.ai_cost_usd),
                    float(rec.estimated_value_usd),
                    float(rec.roi_multiple),
                    rec.calibration_note,
                    rec.created_by,
                    rec.created_at,
                ),
            )
            conn.commit()
            return rec

        return await self._run_db(_sync)

    async def list_outcomes(
        self, *, tenant_id: str, initiative_id: str | None = None
    ) -> list[ProductOutcomeRecord]:
        """List post-launch causal outcome measurements for ``tenant_id``."""

        def _sync() -> list[ProductOutcomeRecord]:
            conn = self._conn_or_init()
            if initiative_id:
                rows = conn.execute(
                    "SELECT * FROM product_outcomes WHERE tenant_id = ? AND initiative_id = ? "
                    "ORDER BY created_at DESC",
                    (tenant_id, initiative_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM product_outcomes WHERE tenant_id = ? ORDER BY created_at DESC",
                    (tenant_id,),
                ).fetchall()
            return [
                ProductOutcomeRecord(
                    outcome_id=str(r["outcome_id"]),
                    tenant_id=str(r["tenant_id"]),
                    initiative_id=str(r["initiative_id"]) if r["initiative_id"] else None,
                    metric_name=str(r["metric_name"]),
                    baseline_value=float(r["baseline_value"]),
                    twin_predicted_delta_pct=float(r["twin_predicted_delta_pct"]),
                    actual_value=float(r["actual_value"]),
                    actual_delta_pct=float(r["actual_delta_pct"]),
                    causal_lift_pct=float(r["causal_lift_pct"]),
                    attribution_method=str(r["attribution_method"]),
                    confidence_interval=[
                        float(x) for x in _loads_json(r["confidence_interval_json"], [])
                    ],
                    ai_cost_usd=float(r["ai_cost_usd"]),
                    estimated_value_usd=float(r["estimated_value_usd"]),
                    roi_multiple=float(r["roi_multiple"]),
                    calibration_note=str(r["calibration_note"]),
                    created_by=str(r["created_by"]),
                    created_at=str(r["created_at"]),
                )
                for r in rows
            ]

        return await self._run_db(_sync)


def new_spec_id() -> str:
    """Generate a unique executable spec identifier."""
    return _new_id("spec")


def new_adr_id() -> str:
    """Generate a unique ADR identifier."""
    return _new_id("adr")


def new_work_item_id() -> str:
    """Generate a unique Delivery Board work item identifier."""
    return _new_id("item")


def new_outcome_id() -> str:
    """Generate a unique post-launch outcome identifier."""
    return _new_id("out")


__all__ = [
    "ProductADRRecord",
    "ProductOutcomeRecord",
    "ProductSpecRecord",
    "SQLiteDeliveryStore",
    "VALID_ADR_STATUSES",
    "VALID_BOARD_COLUMNS",
    "VALID_SPEC_STATUSES",
    "WorkItemRecord",
    "new_adr_id",
    "new_outcome_id",
    "new_spec_id",
    "new_work_item_id",
]
