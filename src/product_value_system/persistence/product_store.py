"""Async non-blocking SQLite store for Product Value Platform entities (Wave 11 / v5.1.0).

Persists Initiatives (with Opportunity Solution Trees), OWASP ASI06 SHA-256
tamper-verified Product/Team Memories (supporting Memory Inbox human review),
Discovery Artifacts, Digital Twin Simulation Sessions, Experiment Designs, and
Conversational AG-UI Co-Pilot Sessions without blocking the FastAPI event loop.
"""

from __future__ import annotations

import asyncio
import hashlib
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

VALID_INITIATIVE_STAGES: frozenset[str] = frozenset(
    {"discovery", "simulation", "specification", "build", "ship", "measuring"}
)
VALID_MEMORY_SCOPES: frozenset[str] = frozenset(
    {"organization", "product", "squad", "repository"}
)
VALID_MEMORY_STATUSES: frozenset[str] = frozenset({"pending_review", "approved", "rejected"})


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def compute_memory_checksum(
    *,
    memory_id: str,
    tenant_id: str,
    scope: str,
    category: str,
    content: str,
    provenance: str,
) -> str:
    """Compute a deterministic SHA-256 checksum protecting memory integrity (OWASP ASI06)."""
    canonical = json.dumps(
        {
            "memory_id": memory_id,
            "tenant_id": tenant_id,
            "scope": scope,
            "category": category,
            "content": content,
            "provenance": provenance,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass
class InitiativeRecord:
    """Top-level Product/Initiative entity uniting Discovery, Twins, Specs, Board, and Outcomes."""

    initiative_id: str
    tenant_id: str
    product_name: str
    title: str
    problem_statement: str = ""
    target_outcome: str = ""
    stage: str = "discovery"
    owner_id: str = "system"
    repo_ids: list[str] = field(default_factory=list)
    ost: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=_now_iso)
    updated_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this initiative to a JSON-safe dictionary."""
        return {
            "initiative_id": self.initiative_id,
            "tenant_id": self.tenant_id,
            "product_name": self.product_name,
            "title": self.title,
            "problem_statement": self.problem_statement,
            "target_outcome": self.target_outcome,
            "stage": self.stage,
            "owner_id": self.owner_id,
            "repo_ids": list(self.repo_ids),
            "ost": dict(self.ost),
            "metadata": dict(self.metadata),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class ProductMemoryRecord:
    """Inspectable, editable atomic fact in Product/Team Memory with SHA-256 provenance."""

    memory_id: str
    tenant_id: str
    content: str
    initiative_id: str | None = None
    scope: str = "product"
    category: str = "customer_insight"
    provenance: str = ""
    status: str = "pending_review"
    confidence: float = 0.85
    checksum_sha256: str = ""
    created_by: str = "system"
    reviewed_by: str | None = None
    created_at: str = field(default_factory=_now_iso)
    updated_at: str = field(default_factory=_now_iso)

    def __post_init__(self) -> None:
        if not self.checksum_sha256:
            self.checksum_sha256 = self.expected_checksum()

    def expected_checksum(self) -> str:
        """Return the canonical OWASP ASI06 SHA-256 digest for this memory fact."""
        return compute_memory_checksum(
            memory_id=self.memory_id,
            tenant_id=self.tenant_id,
            scope=self.scope,
            category=self.category,
            content=self.content,
            provenance=self.provenance,
        )

    @property
    def integrity_verified(self) -> bool:
        """Return True when stored checksum matches current content and provenance."""
        return bool(self.checksum_sha256) and self.checksum_sha256 == self.expected_checksum()

    def to_dict(self) -> dict[str, Any]:
        """Serialize memory record including OWASP ASI06 integrity verification status."""
        return {
            "memory_id": self.memory_id,
            "tenant_id": self.tenant_id,
            "initiative_id": self.initiative_id,
            "scope": self.scope,
            "category": self.category,
            "content": self.content,
            "provenance": self.provenance,
            "status": self.status,
            "confidence": round(self.confidence, 3),
            "checksum_sha256": self.checksum_sha256,
            "integrity_verified": self.integrity_verified,
            "created_by": self.created_by,
            "reviewed_by": self.reviewed_by,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class DiscoveryArtifactRecord:
    """Persisted interview synthesis, evidence report, or contradiction finding."""

    artifact_id: str
    tenant_id: str
    title: str
    kind: str = "interview"
    initiative_id: str | None = None
    raw_text: str = ""
    structured: dict[str, Any] = field(default_factory=dict)
    created_by: str = "system"
    created_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize discovery artifact to a JSON-safe dictionary."""
        return {
            "artifact_id": self.artifact_id,
            "tenant_id": self.tenant_id,
            "initiative_id": self.initiative_id,
            "kind": self.kind,
            "title": self.title,
            "structured": dict(self.structured),
            "created_by": self.created_by,
            "created_at": self.created_at,
        }


@dataclass
class SimulationSessionRecord:
    """Persisted Digital Twin simulation session (personas, transcript, realism score)."""

    session_id: str
    tenant_id: str
    scenario_id: str
    scenario_name: str = ""
    initiative_id: str | None = None
    prompt_context: str = ""
    persona_ids: list[str] = field(default_factory=list)
    transcript: list[dict[str, Any]] = field(default_factory=list)
    feedback: dict[str, Any] = field(default_factory=dict)
    realism: dict[str, Any] = field(default_factory=dict)
    disclaimer: str = ""
    created_by: str = "system"
    created_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize simulation session to a JSON-safe dictionary."""
        return {
            "session_id": self.session_id,
            "tenant_id": self.tenant_id,
            "initiative_id": self.initiative_id,
            "scenario_id": self.scenario_id,
            "scenario_name": self.scenario_name,
            "prompt_context": self.prompt_context,
            "persona_ids": list(self.persona_ids),
            "transcript": list(self.transcript),
            "feedback": dict(self.feedback),
            "realism": dict(self.realism),
            "disclaimer": self.disclaimer,
            "created_by": self.created_by,
            "created_at": self.created_at,
        }


@dataclass
class ProductExperimentRecord:
    """Persisted A/B experiment design and statistical power calculation."""

    experiment_id: str
    tenant_id: str
    name: str
    initiative_id: str | None = None
    hypothesis: str = ""
    design: dict[str, Any] = field(default_factory=dict)
    power_result: dict[str, Any] = field(default_factory=dict)
    status: str = "draft"
    created_by: str = "system"
    created_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize experiment record to a JSON-safe dictionary."""
        return {
            "experiment_id": self.experiment_id,
            "tenant_id": self.tenant_id,
            "initiative_id": self.initiative_id,
            "name": self.name,
            "hypothesis": self.hypothesis,
            "design": dict(self.design),
            "power_result": dict(self.power_result),
            "status": self.status,
            "created_by": self.created_by,
            "created_at": self.created_at,
        }


@dataclass
class CopilotSessionRecord:
    """Persistent conversational Co-Pilot session anchored to route and initiative."""

    session_id: str
    tenant_id: str
    title: str = "New Copilot Session"
    initiative_id: str | None = None
    active_route: str = "/studio"
    context_pills: list[str] = field(default_factory=list)
    created_by: str = "system"
    created_at: str = field(default_factory=_now_iso)
    updated_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize copilot session metadata to a JSON-safe dictionary."""
        return {
            "session_id": self.session_id,
            "tenant_id": self.tenant_id,
            "initiative_id": self.initiative_id,
            "active_route": self.active_route,
            "context_pills": list(self.context_pills),
            "title": self.title,
            "created_by": self.created_by,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class CopilotMessageRecord:
    """Single user or assistant turn in a conversational AG-UI Co-Pilot session."""

    message_id: str
    session_id: str
    tenant_id: str
    role: str
    content: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    genui_cards: list[dict[str, Any]] = field(default_factory=list)
    created_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize copilot message to a JSON-safe dictionary."""
        return {
            "message_id": self.message_id,
            "session_id": self.session_id,
            "tenant_id": self.tenant_id,
            "role": self.role,
            "content": self.content,
            "tool_calls": list(self.tool_calls),
            "genui_cards": list(self.genui_cards),
            "created_at": self.created_at,
        }


_SQLITE_PRODUCT_SCHEMA = """
CREATE TABLE IF NOT EXISTS initiatives (
    initiative_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    product_name TEXT NOT NULL,
    title TEXT NOT NULL,
    problem_statement TEXT NOT NULL DEFAULT '',
    target_outcome TEXT NOT NULL DEFAULT '',
    stage TEXT NOT NULL DEFAULT 'discovery',
    owner_id TEXT NOT NULL DEFAULT 'system',
    repo_ids_json TEXT NOT NULL DEFAULT '[]',
    ost_json TEXT NOT NULL DEFAULT '{}',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_initiatives_tenant_stage ON initiatives(tenant_id, stage);

CREATE TABLE IF NOT EXISTS product_memories (
    memory_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    initiative_id TEXT,
    scope TEXT NOT NULL DEFAULT 'product',
    category TEXT NOT NULL DEFAULT 'customer_insight',
    content TEXT NOT NULL,
    provenance TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending_review',
    confidence REAL NOT NULL DEFAULT 0.85,
    checksum_sha256 TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT 'system',
    reviewed_by TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_product_memories_tenant_status
    ON product_memories(tenant_id, status);

CREATE TABLE IF NOT EXISTS discovery_artifacts (
    artifact_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    initiative_id TEXT,
    kind TEXT NOT NULL DEFAULT 'interview',
    title TEXT NOT NULL,
    raw_text TEXT NOT NULL DEFAULT '',
    structured_json TEXT NOT NULL DEFAULT '{}',
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_discovery_artifacts_tenant_init
    ON discovery_artifacts(tenant_id, initiative_id);

CREATE TABLE IF NOT EXISTS simulation_sessions (
    session_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    initiative_id TEXT,
    scenario_id TEXT NOT NULL,
    scenario_name TEXT NOT NULL DEFAULT '',
    prompt_context TEXT NOT NULL DEFAULT '',
    persona_ids_json TEXT NOT NULL DEFAULT '[]',
    transcript_json TEXT NOT NULL DEFAULT '[]',
    feedback_json TEXT NOT NULL DEFAULT '{}',
    realism_json TEXT NOT NULL DEFAULT '{}',
    disclaimer TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_simulation_sessions_tenant_init
    ON simulation_sessions(tenant_id, initiative_id);

CREATE TABLE IF NOT EXISTS product_experiments (
    experiment_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    initiative_id TEXT,
    name TEXT NOT NULL,
    hypothesis TEXT NOT NULL DEFAULT '',
    design_json TEXT NOT NULL DEFAULT '{}',
    power_result_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'draft',
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS copilot_sessions (
    session_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    initiative_id TEXT,
    active_route TEXT NOT NULL DEFAULT '/studio',
    context_pills_json TEXT NOT NULL DEFAULT '[]',
    title TEXT NOT NULL DEFAULT 'New Copilot Session',
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS copilot_messages (
    message_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    tool_calls_json TEXT NOT NULL DEFAULT '[]',
    genui_cards_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_copilot_messages_session
    ON copilot_messages(session_id, created_at);
"""


def _loads_json(raw: Any, default: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


class SQLiteProductPlatformStore:
    """Thread-safe non-blocking SQLite store for Wave 11 Product Platform records."""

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
        self._conn.executescript(_SQLITE_PRODUCT_SCHEMA)
        self._conn.commit()

    def _conn_or_init(self) -> sqlite3.Connection:
        if self._conn is None:
            self._initialize_sync()
        assert self._conn is not None
        return self._conn

    async def initialize(self) -> None:
        """Initialize the SQLite schema cleanly off the event loop."""
        await self._run_db(self._initialize_sync)

    async def close(self) -> None:
        """Close the SQLite connection cleanly."""

        def _close_sync() -> None:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

        await self._run_db(_close_sync)

    # ------------------------------------------------------------------
    # Initiatives
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_initiative(row: sqlite3.Row) -> InitiativeRecord:
        return InitiativeRecord(
            initiative_id=str(row["initiative_id"]),
            tenant_id=str(row["tenant_id"]),
            product_name=str(row["product_name"]),
            title=str(row["title"]),
            problem_statement=str(row["problem_statement"]),
            target_outcome=str(row["target_outcome"]),
            stage=str(row["stage"]),
            owner_id=str(row["owner_id"]),
            repo_ids=list(_loads_json(row["repo_ids_json"], [])),
            ost=dict(_loads_json(row["ost_json"], {})),
            metadata=dict(_loads_json(row["metadata_json"], {})),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    async def upsert_initiative(self, rec: InitiativeRecord) -> InitiativeRecord:
        """Insert or update a tenant-scoped product initiative."""

        def _sync() -> InitiativeRecord:
            conn = self._conn_or_init()
            rec.updated_at = _now_iso()
            conn.execute(
                """
                INSERT INTO initiatives (
                    initiative_id, tenant_id, product_name, title, problem_statement,
                    target_outcome, stage, owner_id, repo_ids_json, ost_json,
                    metadata_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(initiative_id) DO UPDATE SET
                    product_name = excluded.product_name,
                    title = excluded.title,
                    problem_statement = excluded.problem_statement,
                    target_outcome = excluded.target_outcome,
                    stage = excluded.stage,
                    owner_id = excluded.owner_id,
                    repo_ids_json = excluded.repo_ids_json,
                    ost_json = excluded.ost_json,
                    metadata_json = excluded.metadata_json,
                    updated_at = excluded.updated_at
                """,
                (
                    rec.initiative_id,
                    rec.tenant_id,
                    rec.product_name,
                    rec.title,
                    rec.problem_statement,
                    rec.target_outcome,
                    rec.stage,
                    rec.owner_id,
                    json.dumps(rec.repo_ids),
                    json.dumps(rec.ost),
                    json.dumps(rec.metadata),
                    rec.created_at,
                    rec.updated_at,
                ),
            )
            conn.commit()
            return rec

        return await self._run_db(_sync)

    async def get_initiative(
        self, initiative_id: str, *, tenant_id: str
    ) -> InitiativeRecord | None:
        """Fetch a single initiative scoped to ``tenant_id``."""

        def _sync() -> InitiativeRecord | None:
            row = self._conn_or_init().execute(
                "SELECT * FROM initiatives WHERE initiative_id = ? AND tenant_id = ?",
                (initiative_id, tenant_id),
            ).fetchone()
            return None if row is None else self._row_to_initiative(row)

        return await self._run_db(_sync)

    async def list_initiatives(
        self, *, tenant_id: str, stage: str | None = None
    ) -> list[InitiativeRecord]:
        """List initiatives for ``tenant_id`` ordered by most recently updated."""

        def _sync() -> list[InitiativeRecord]:
            conn = self._conn_or_init()
            if stage:
                rows = conn.execute(
                    "SELECT * FROM initiatives WHERE tenant_id = ? AND stage = ? "
                    "ORDER BY updated_at DESC",
                    (tenant_id, stage),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM initiatives WHERE tenant_id = ? ORDER BY updated_at DESC",
                    (tenant_id,),
                ).fetchall()
            return [self._row_to_initiative(r) for r in rows]

        return await self._run_db(_sync)

    # ------------------------------------------------------------------
    # Product & Team Memories (with Memory Inbox review & ASI06 checksum)
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_memory(row: sqlite3.Row) -> ProductMemoryRecord:
        return ProductMemoryRecord(
            memory_id=str(row["memory_id"]),
            tenant_id=str(row["tenant_id"]),
            initiative_id=str(row["initiative_id"]) if row["initiative_id"] else None,
            scope=str(row["scope"]),
            category=str(row["category"]),
            content=str(row["content"]),
            provenance=str(row["provenance"]),
            status=str(row["status"]),
            confidence=float(row["confidence"]),
            checksum_sha256=str(row["checksum_sha256"]),
            created_by=str(row["created_by"]),
            reviewed_by=str(row["reviewed_by"]) if row["reviewed_by"] else None,
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    async def upsert_memory(self, rec: ProductMemoryRecord) -> ProductMemoryRecord:
        """Persist a product/team memory fact with freshly verified SHA-256 checksum."""

        def _sync() -> ProductMemoryRecord:
            conn = self._conn_or_init()
            rec.updated_at = _now_iso()
            rec.checksum_sha256 = rec.expected_checksum()
            conn.execute(
                """
                INSERT INTO product_memories (
                    memory_id, tenant_id, initiative_id, scope, category, content,
                    provenance, status, confidence, checksum_sha256, created_by,
                    reviewed_by, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(memory_id) DO UPDATE SET
                    initiative_id = excluded.initiative_id,
                    scope = excluded.scope,
                    category = excluded.category,
                    content = excluded.content,
                    provenance = excluded.provenance,
                    status = excluded.status,
                    confidence = excluded.confidence,
                    checksum_sha256 = excluded.checksum_sha256,
                    reviewed_by = excluded.reviewed_by,
                    updated_at = excluded.updated_at
                """,
                (
                    rec.memory_id,
                    rec.tenant_id,
                    rec.initiative_id,
                    rec.scope,
                    rec.category,
                    rec.content,
                    rec.provenance,
                    rec.status,
                    float(rec.confidence),
                    rec.checksum_sha256,
                    rec.created_by,
                    rec.reviewed_by,
                    rec.created_at,
                    rec.updated_at,
                ),
            )
            conn.commit()
            return rec

        return await self._run_db(_sync)

    async def get_memory(self, memory_id: str, *, tenant_id: str) -> ProductMemoryRecord | None:
        """Fetch a single memory fact by ID scoped to ``tenant_id``."""

        def _sync() -> ProductMemoryRecord | None:
            row = self._conn_or_init().execute(
                "SELECT * FROM product_memories WHERE memory_id = ? AND tenant_id = ?",
                (memory_id, tenant_id),
            ).fetchone()
            return None if row is None else self._row_to_memory(row)

        return await self._run_db(_sync)

    async def list_memories(
        self,
        *,
        tenant_id: str,
        status: str | None = None,
        scope: str | None = None,
        initiative_id: str | None = None,
    ) -> list[ProductMemoryRecord]:
        """List memories filtered by status, scope, and/or initiative."""

        def _sync() -> list[ProductMemoryRecord]:
            clauses = ["tenant_id = ?"]
            params: list[Any] = [tenant_id]
            if status:
                clauses.append("status = ?")
                params.append(status)
            if scope:
                clauses.append("scope = ?")
                params.append(scope)
            if initiative_id:
                clauses.append("initiative_id = ?")
                params.append(initiative_id)
            where = " AND ".join(clauses)
            sql = f"SELECT * FROM product_memories WHERE {where} ORDER BY updated_at DESC"
            rows = self._conn_or_init().execute(sql, params).fetchall()
            return [self._row_to_memory(r) for r in rows]

        return await self._run_db(_sync)

    async def delete_memory(self, memory_id: str, *, tenant_id: str) -> bool:
        """Delete a memory fact scoped to ``tenant_id``."""

        def _sync() -> bool:
            conn = self._conn_or_init()
            cur = conn.execute(
                "DELETE FROM product_memories WHERE memory_id = ? AND tenant_id = ?",
                (memory_id, tenant_id),
            )
            conn.commit()
            return cur.rowcount > 0

        return await self._run_db(_sync)

    # ------------------------------------------------------------------
    # Discovery Artifacts, Simulations & Experiments
    # ------------------------------------------------------------------

    async def save_discovery_artifact(
        self, rec: DiscoveryArtifactRecord
    ) -> DiscoveryArtifactRecord:
        """Persist a discovery interview synthesis or evidence report."""

        def _sync() -> DiscoveryArtifactRecord:
            conn = self._conn_or_init()
            conn.execute(
                """
                INSERT OR REPLACE INTO discovery_artifacts (
                    artifact_id, tenant_id, initiative_id, kind, title,
                    raw_text, structured_json, created_by, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec.artifact_id,
                    rec.tenant_id,
                    rec.initiative_id,
                    rec.kind,
                    rec.title,
                    rec.raw_text,
                    json.dumps(rec.structured),
                    rec.created_by,
                    rec.created_at,
                ),
            )
            conn.commit()
            return rec

        return await self._run_db(_sync)

    async def list_discovery_artifacts(
        self, *, tenant_id: str, initiative_id: str | None = None
    ) -> list[DiscoveryArtifactRecord]:
        """List persisted discovery artifacts for a tenant/initiative."""

        def _sync() -> list[DiscoveryArtifactRecord]:
            conn = self._conn_or_init()
            if initiative_id:
                rows = conn.execute(
                    "SELECT * FROM discovery_artifacts WHERE tenant_id = ? AND initiative_id = ? "
                    "ORDER BY created_at DESC",
                    (tenant_id, initiative_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM discovery_artifacts "
                    "WHERE tenant_id = ? ORDER BY created_at DESC",
                    (tenant_id,),
                ).fetchall()
            return [
                DiscoveryArtifactRecord(
                    artifact_id=str(r["artifact_id"]),
                    tenant_id=str(r["tenant_id"]),
                    initiative_id=str(r["initiative_id"]) if r["initiative_id"] else None,
                    kind=str(r["kind"]),
                    title=str(r["title"]),
                    raw_text=str(r["raw_text"]),
                    structured=dict(_loads_json(r["structured_json"], {})),
                    created_by=str(r["created_by"]),
                    created_at=str(r["created_at"]),
                )
                for r in rows
            ]

        return await self._run_db(_sync)

    async def save_simulation(self, rec: SimulationSessionRecord) -> SimulationSessionRecord:
        """Persist a Digital Twin simulation session."""

        def _sync() -> SimulationSessionRecord:
            conn = self._conn_or_init()
            conn.execute(
                """
                INSERT OR REPLACE INTO simulation_sessions (
                    session_id, tenant_id, initiative_id, scenario_id, scenario_name,
                    prompt_context, persona_ids_json, transcript_json, feedback_json,
                    realism_json, disclaimer, created_by, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec.session_id,
                    rec.tenant_id,
                    rec.initiative_id,
                    rec.scenario_id,
                    rec.scenario_name,
                    rec.prompt_context,
                    json.dumps(rec.persona_ids),
                    json.dumps(rec.transcript),
                    json.dumps(rec.feedback),
                    json.dumps(rec.realism),
                    rec.disclaimer,
                    rec.created_by,
                    rec.created_at,
                ),
            )
            conn.commit()
            return rec

        return await self._run_db(_sync)

    async def list_simulations(
        self, *, tenant_id: str, initiative_id: str | None = None
    ) -> list[SimulationSessionRecord]:
        """List persisted Digital Twin simulations for a tenant/initiative."""

        def _sync() -> list[SimulationSessionRecord]:
            conn = self._conn_or_init()
            if initiative_id:
                rows = conn.execute(
                    "SELECT * FROM simulation_sessions WHERE tenant_id = ? AND initiative_id = ? "
                    "ORDER BY created_at DESC",
                    (tenant_id, initiative_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM simulation_sessions "
                    "WHERE tenant_id = ? ORDER BY created_at DESC",
                    (tenant_id,),
                ).fetchall()
            return [
                SimulationSessionRecord(
                    session_id=str(r["session_id"]),
                    tenant_id=str(r["tenant_id"]),
                    initiative_id=str(r["initiative_id"]) if r["initiative_id"] else None,
                    scenario_id=str(r["scenario_id"]),
                    scenario_name=str(r["scenario_name"]),
                    prompt_context=str(r["prompt_context"]),
                    persona_ids=list(_loads_json(r["persona_ids_json"], [])),
                    transcript=list(_loads_json(r["transcript_json"], [])),
                    feedback=dict(_loads_json(r["feedback_json"], {})),
                    realism=dict(_loads_json(r["realism_json"], {})),
                    disclaimer=str(r["disclaimer"]),
                    created_by=str(r["created_by"]),
                    created_at=str(r["created_at"]),
                )
                for r in rows
            ]

        return await self._run_db(_sync)

    async def save_experiment(self, rec: ProductExperimentRecord) -> ProductExperimentRecord:
        """Persist an A/B experiment design and statistical power calculation."""

        def _sync() -> ProductExperimentRecord:
            conn = self._conn_or_init()
            conn.execute(
                """
                INSERT OR REPLACE INTO product_experiments (
                    experiment_id, tenant_id, initiative_id, name, hypothesis,
                    design_json, power_result_json, status, created_by, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec.experiment_id,
                    rec.tenant_id,
                    rec.initiative_id,
                    rec.name,
                    rec.hypothesis,
                    json.dumps(rec.design),
                    json.dumps(rec.power_result),
                    rec.status,
                    rec.created_by,
                    rec.created_at,
                ),
            )
            conn.commit()
            return rec

        return await self._run_db(_sync)

    async def list_experiments(
        self, *, tenant_id: str, initiative_id: str | None = None
    ) -> list[ProductExperimentRecord]:
        """List persisted experiment designs for a tenant/initiative."""

        def _sync() -> list[ProductExperimentRecord]:
            conn = self._conn_or_init()
            if initiative_id:
                rows = conn.execute(
                    "SELECT * FROM product_experiments WHERE tenant_id = ? AND initiative_id = ? "
                    "ORDER BY created_at DESC",
                    (tenant_id, initiative_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM product_experiments "
                    "WHERE tenant_id = ? ORDER BY created_at DESC",
                    (tenant_id,),
                ).fetchall()
            return [
                ProductExperimentRecord(
                    experiment_id=str(r["experiment_id"]),
                    tenant_id=str(r["tenant_id"]),
                    initiative_id=str(r["initiative_id"]) if r["initiative_id"] else None,
                    name=str(r["name"]),
                    hypothesis=str(r["hypothesis"]),
                    design=dict(_loads_json(r["design_json"], {})),
                    power_result=dict(_loads_json(r["power_result_json"], {})),
                    status=str(r["status"]),
                    created_by=str(r["created_by"]),
                    created_at=str(r["created_at"]),
                )
                for r in rows
            ]

        return await self._run_db(_sync)

    # ------------------------------------------------------------------
    # Conversational Co-Pilot Sessions & Messages
    # ------------------------------------------------------------------

    async def upsert_copilot_session(self, rec: CopilotSessionRecord) -> CopilotSessionRecord:
        """Create or update a conversational Co-Pilot session."""

        def _sync() -> CopilotSessionRecord:
            conn = self._conn_or_init()
            rec.updated_at = _now_iso()
            conn.execute(
                """
                INSERT INTO copilot_sessions (
                    session_id, tenant_id, initiative_id, active_route,
                    context_pills_json, title, created_by, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    initiative_id = excluded.initiative_id,
                    active_route = excluded.active_route,
                    context_pills_json = excluded.context_pills_json,
                    title = excluded.title,
                    updated_at = excluded.updated_at
                """,
                (
                    rec.session_id,
                    rec.tenant_id,
                    rec.initiative_id,
                    rec.active_route,
                    json.dumps(rec.context_pills),
                    rec.title,
                    rec.created_by,
                    rec.created_at,
                    rec.updated_at,
                ),
            )
            conn.commit()
            return rec

        return await self._run_db(_sync)

    async def get_copilot_session(
        self, session_id: str, *, tenant_id: str
    ) -> CopilotSessionRecord | None:
        """Fetch a single Co-Pilot session scoped to ``tenant_id``."""

        def _sync() -> CopilotSessionRecord | None:
            r = self._conn_or_init().execute(
                "SELECT * FROM copilot_sessions WHERE session_id = ? AND tenant_id = ?",
                (session_id, tenant_id),
            ).fetchone()
            if r is None:
                return None
            return CopilotSessionRecord(
                session_id=str(r["session_id"]),
                tenant_id=str(r["tenant_id"]),
                initiative_id=str(r["initiative_id"]) if r["initiative_id"] else None,
                active_route=str(r["active_route"]),
                context_pills=list(_loads_json(r["context_pills_json"], [])),
                title=str(r["title"]),
                created_by=str(r["created_by"]),
                created_at=str(r["created_at"]),
                updated_at=str(r["updated_at"]),
            )

        return await self._run_db(_sync)

    async def list_copilot_sessions(
        self, *, tenant_id: str, limit: int = 25
    ) -> list[CopilotSessionRecord]:
        """List recent Co-Pilot sessions for ``tenant_id``."""

        def _sync() -> list[CopilotSessionRecord]:
            rows = self._conn_or_init().execute(
                "SELECT * FROM copilot_sessions WHERE tenant_id = ? "
                "ORDER BY updated_at DESC LIMIT ?",
                (tenant_id, max(1, min(100, int(limit)))),
            ).fetchall()
            return [
                CopilotSessionRecord(
                    session_id=str(r["session_id"]),
                    tenant_id=str(r["tenant_id"]),
                    initiative_id=str(r["initiative_id"]) if r["initiative_id"] else None,
                    active_route=str(r["active_route"]),
                    context_pills=list(_loads_json(r["context_pills_json"], [])),
                    title=str(r["title"]),
                    created_by=str(r["created_by"]),
                    created_at=str(r["created_at"]),
                    updated_at=str(r["updated_at"]),
                )
                for r in rows
            ]

        return await self._run_db(_sync)

    async def append_copilot_message(self, msg: CopilotMessageRecord) -> CopilotMessageRecord:
        """Append a message turn to a Co-Pilot session."""

        def _sync() -> CopilotMessageRecord:
            conn = self._conn_or_init()
            conn.execute(
                """
                INSERT INTO copilot_messages (
                    message_id, session_id, tenant_id, role, content,
                    tool_calls_json, genui_cards_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    msg.message_id,
                    msg.session_id,
                    msg.tenant_id,
                    msg.role,
                    msg.content,
                    json.dumps(msg.tool_calls),
                    json.dumps(msg.genui_cards),
                    msg.created_at,
                ),
            )
            conn.execute(
                "UPDATE copilot_sessions SET updated_at = ? WHERE session_id = ? AND tenant_id = ?",
                (_now_iso(), msg.session_id, msg.tenant_id),
            )
            conn.commit()
            return msg

        return await self._run_db(_sync)

    async def list_copilot_messages(
        self, session_id: str, *, tenant_id: str
    ) -> list[CopilotMessageRecord]:
        """List ordered messages for a tenant-scoped Co-Pilot session."""

        def _sync() -> list[CopilotMessageRecord]:
            rows = self._conn_or_init().execute(
                "SELECT * FROM copilot_messages WHERE session_id = ? AND tenant_id = ? "
                "ORDER BY created_at ASC",
                (session_id, tenant_id),
            ).fetchall()
            return [
                CopilotMessageRecord(
                    message_id=str(r["message_id"]),
                    session_id=str(r["session_id"]),
                    tenant_id=str(r["tenant_id"]),
                    role=str(r["role"]),
                    content=str(r["content"]),
                    tool_calls=list(_loads_json(r["tool_calls_json"], [])),
                    genui_cards=list(_loads_json(r["genui_cards_json"], [])),
                    created_at=str(r["created_at"]),
                )
                for r in rows
            ]

        return await self._run_db(_sync)


def new_initiative_id() -> str:
    """Generate a unique initiative identifier."""
    return _new_id("init")


def new_memory_id() -> str:
    """Generate a unique product memory identifier."""
    return _new_id("mem")


def new_artifact_id() -> str:
    """Generate a unique discovery artifact identifier."""
    return _new_id("disc")


def new_simulation_id() -> str:
    """Generate a unique simulation session identifier."""
    return _new_id("sim")


def new_experiment_id() -> str:
    """Generate a unique experiment identifier."""
    return _new_id("exp")


def new_copilot_session_id() -> str:
    """Generate a unique copilot session identifier."""
    return _new_id("cop")


def new_copilot_message_id() -> str:
    """Generate a unique copilot message identifier."""
    return _new_id("msg")


__all__ = [
    "CopilotMessageRecord",
    "CopilotSessionRecord",
    "DiscoveryArtifactRecord",
    "InitiativeRecord",
    "ProductExperimentRecord",
    "ProductMemoryRecord",
    "SQLiteProductPlatformStore",
    "SimulationSessionRecord",
    "VALID_INITIATIVE_STAGES",
    "VALID_MEMORY_SCOPES",
    "VALID_MEMORY_STATUSES",
    "compute_memory_checksum",
    "new_artifact_id",
    "new_copilot_message_id",
    "new_copilot_session_id",
    "new_experiment_id",
    "new_initiative_id",
    "new_memory_id",
    "new_simulation_id",
]
