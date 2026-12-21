"""Async SQLite persistence store for the Agentic IDP Context Lake & Operations (Wave 12).

Manages Blueprints, Generic Software Catalog Entities, Maturity Scorecards, Time-Bound
Engineering Campaigns, Self-Service Actions & Action Runs, Event-Driven Automations,
Customizable Dashboards, and Ocean-style Integrations with non-blocking ``asyncio.to_thread``.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

from product_value_system.persistence.idp_models import (
    ActionRunRecord,
    AutomationRecord,
    BlueprintRecord,
    CampaignRecord,
    CatalogEntityRecord,
    DashboardRecord,
    IntegrationRecord,
    ScorecardRecord,
    SelfServiceActionRecord,
    now_iso,
)
from product_value_system.persistence.idp_seed import build_default_seed_data

_T = TypeVar("_T")


def _loads(raw: Any, default: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


_SQLITE_IDP_SCHEMA = """
CREATE TABLE IF NOT EXISTS idp_blueprints (
    blueprint_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    title TEXT NOT NULL,
    icon TEXT NOT NULL DEFAULT 'box',
    description TEXT NOT NULL DEFAULT '',
    schema_json TEXT NOT NULL DEFAULT '{}',
    relations_json TEXT NOT NULL DEFAULT '{}',
    mirror_properties_json TEXT NOT NULL DEFAULT '{}',
    calculation_properties_json TEXT NOT NULL DEFAULT '{}',
    aggregation_properties_json TEXT NOT NULL DEFAULT '{}',
    permissions_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (tenant_id, blueprint_id)
);

CREATE TABLE IF NOT EXISTS idp_entities (
    entity_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    blueprint_id TEXT NOT NULL,
    identifier TEXT NOT NULL,
    title TEXT NOT NULL,
    team TEXT NOT NULL DEFAULT '',
    properties_json TEXT NOT NULL DEFAULT '{}',
    relations_json TEXT NOT NULL DEFAULT '{}',
    docs_markdown TEXT NOT NULL DEFAULT '',
    ttl_expires_at TEXT,
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_idp_entities_lookup
    ON idp_entities(tenant_id, blueprint_id, identifier);

CREATE TABLE IF NOT EXISTS idp_scorecards (
    scorecard_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    blueprint_id TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    levels_json TEXT NOT NULL DEFAULT '[]',
    rules_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (tenant_id, scorecard_id)
);

CREATE TABLE IF NOT EXISTS idp_campaigns (
    campaign_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    blueprint_id TEXT NOT NULL,
    scorecard_id TEXT NOT NULL,
    target_level TEXT NOT NULL DEFAULT 'Gold',
    due_date TEXT NOT NULL DEFAULT '',
    owner_team TEXT NOT NULL DEFAULT 'platform',
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (tenant_id, campaign_id)
);

CREATE TABLE IF NOT EXISTS idp_actions (
    action_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    identifier TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    icon TEXT NOT NULL DEFAULT 'zap',
    category TEXT NOT NULL DEFAULT 'Feature Release',
    operation TEXT NOT NULL DEFAULT 'create',
    blueprint_id TEXT,
    cta_label TEXT NOT NULL DEFAULT 'Execute',
    input_schema_json TEXT NOT NULL DEFAULT '{}',
    execution_backend TEXT NOT NULL DEFAULT 'catalog_upsert',
    execution_config_json TEXT NOT NULL DEFAULT '{}',
    require_approval INTEGER NOT NULL DEFAULT 0,
    approver_roles_json TEXT NOT NULL DEFAULT '[]',
    allowed_roles_json TEXT NOT NULL DEFAULT '[]',
    ttl_hours INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (tenant_id, action_id)
);

CREATE TABLE IF NOT EXISTS idp_action_runs (
    action_run_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    action_id TEXT NOT NULL,
    action_title TEXT NOT NULL DEFAULT '',
    entity_identifier TEXT,
    status TEXT NOT NULL DEFAULT 'succeeded',
    inputs_json TEXT NOT NULL DEFAULT '{}',
    outputs_json TEXT NOT NULL DEFAULT '{}',
    logs_json TEXT NOT NULL DEFAULT '[]',
    triggered_by TEXT NOT NULL DEFAULT 'system',
    approved_by TEXT,
    linked_run_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS idp_automations (
    automation_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    trigger_type TEXT NOT NULL DEFAULT 'entity_updated',
    trigger_blueprint_id TEXT,
    condition_json TEXT NOT NULL DEFAULT '{}',
    dag_nodes_json TEXT NOT NULL DEFAULT '[]',
    dag_edges_json TEXT NOT NULL DEFAULT '[]',
    action_config_json TEXT NOT NULL DEFAULT '{}',
    run_count INTEGER NOT NULL DEFAULT 0,
    last_triggered_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (tenant_id, automation_id)
);

CREATE TABLE IF NOT EXISTS idp_dashboards (
    dashboard_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    slug TEXT NOT NULL,
    title TEXT NOT NULL,
    persona TEXT NOT NULL DEFAULT 'all',
    description TEXT NOT NULL DEFAULT '',
    widgets_json TEXT NOT NULL DEFAULT '[]',
    is_private INTEGER NOT NULL DEFAULT 0,
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (tenant_id, dashboard_id)
);

CREATE TABLE IF NOT EXISTS idp_integrations (
    integration_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'connected',
    target_blueprint_id TEXT NOT NULL DEFAULT 'service',
    mapping_yaml TEXT NOT NULL DEFAULT '',
    sample_payload_json TEXT NOT NULL DEFAULT '{}',
    entities_synced INTEGER NOT NULL DEFAULT 0,
    last_sync_at TEXT,
    last_error TEXT NOT NULL DEFAULT '',
    event_log_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (tenant_id, integration_id)
);
"""


def _row_to_blueprint(row: sqlite3.Row) -> BlueprintRecord:
    return BlueprintRecord(
        blueprint_id=row["blueprint_id"],
        tenant_id=row["tenant_id"],
        title=row["title"],
        icon=row["icon"],
        description=row["description"],
        schema=_loads(row["schema_json"], {}),
        relations=_loads(row["relations_json"], {}),
        mirror_properties=_loads(row["mirror_properties_json"], {}),
        calculation_properties=_loads(row["calculation_properties_json"], {}),
        aggregation_properties=_loads(row["aggregation_properties_json"], {}),
        permissions=_loads(row["permissions_json"], {}),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_entity(row: sqlite3.Row) -> CatalogEntityRecord:
    return CatalogEntityRecord(
        entity_id=row["entity_id"],
        tenant_id=row["tenant_id"],
        blueprint_id=row["blueprint_id"],
        identifier=row["identifier"],
        title=row["title"],
        team=row["team"],
        properties=_loads(row["properties_json"], {}),
        relations=_loads(row["relations_json"], {}),
        docs_markdown=row["docs_markdown"],
        ttl_expires_at=row["ttl_expires_at"],
        created_by=row["created_by"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_scorecard(row: sqlite3.Row) -> ScorecardRecord:
    return ScorecardRecord(
        scorecard_id=row["scorecard_id"],
        tenant_id=row["tenant_id"],
        blueprint_id=row["blueprint_id"],
        title=row["title"],
        description=row["description"],
        levels=_loads(row["levels_json"], []),
        rules=_loads(row["rules_json"], []),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_campaign(row: sqlite3.Row) -> CampaignRecord:
    return CampaignRecord(
        campaign_id=row["campaign_id"],
        tenant_id=row["tenant_id"],
        title=row["title"],
        description=row["description"],
        blueprint_id=row["blueprint_id"],
        scorecard_id=row["scorecard_id"],
        target_level=row["target_level"],
        due_date=row["due_date"],
        owner_team=row["owner_team"],
        status=row["status"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_action(row: sqlite3.Row) -> SelfServiceActionRecord:
    return SelfServiceActionRecord(
        action_id=row["action_id"],
        tenant_id=row["tenant_id"],
        identifier=row["identifier"],
        title=row["title"],
        description=row["description"],
        icon=row["icon"],
        category=row["category"],
        operation=row["operation"],
        blueprint_id=row["blueprint_id"],
        cta_label=row["cta_label"],
        input_schema=_loads(row["input_schema_json"], {}),
        execution_backend=row["execution_backend"],
        execution_config=_loads(row["execution_config_json"], {}),
        require_approval=bool(row["require_approval"]),
        approver_roles=_loads(row["approver_roles_json"], []),
        allowed_roles=_loads(row["allowed_roles_json"], []),
        ttl_hours=row["ttl_hours"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_action_run(row: sqlite3.Row) -> ActionRunRecord:
    return ActionRunRecord(
        action_run_id=row["action_run_id"],
        tenant_id=row["tenant_id"],
        action_id=row["action_id"],
        action_title=row["action_title"],
        entity_identifier=row["entity_identifier"],
        status=row["status"],
        inputs=_loads(row["inputs_json"], {}),
        outputs=_loads(row["outputs_json"], {}),
        logs=_loads(row["logs_json"], []),
        triggered_by=row["triggered_by"],
        approved_by=row["approved_by"],
        linked_run_id=row["linked_run_id"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_automation(row: sqlite3.Row) -> AutomationRecord:
    return AutomationRecord(
        automation_id=row["automation_id"],
        tenant_id=row["tenant_id"],
        title=row["title"],
        description=row["description"],
        enabled=bool(row["enabled"]),
        trigger_type=row["trigger_type"],
        trigger_blueprint_id=row["trigger_blueprint_id"],
        condition=_loads(row["condition_json"], {}),
        dag_nodes=_loads(row["dag_nodes_json"], []),
        dag_edges=_loads(row["dag_edges_json"], []),
        action_config=_loads(row["action_config_json"], {}),
        run_count=int(row["run_count"]),
        last_triggered_at=row["last_triggered_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_dashboard(row: sqlite3.Row) -> DashboardRecord:
    return DashboardRecord(
        dashboard_id=row["dashboard_id"],
        tenant_id=row["tenant_id"],
        slug=row["slug"],
        title=row["title"],
        persona=row["persona"],
        description=row["description"],
        widgets=_loads(row["widgets_json"], []),
        is_private=bool(row["is_private"]),
        created_by=row["created_by"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_integration(row: sqlite3.Row) -> IntegrationRecord:
    return IntegrationRecord(
        integration_id=row["integration_id"],
        tenant_id=row["tenant_id"],
        kind=row["kind"],
        title=row["title"],
        status=row["status"],
        target_blueprint_id=row["target_blueprint_id"],
        mapping_yaml=row["mapping_yaml"],
        sample_payload=_loads(row["sample_payload_json"], {}),
        entities_synced=int(row["entities_synced"]),
        last_sync_at=row["last_sync_at"],
        last_error=row["last_error"],
        event_log=_loads(row["event_log_json"], []),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class SQLiteIDPStore:
    """Thread-safe async SQLite store for Agentic IDP Context Lake and Operations."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self._db_path = str(db_path)
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None
        self._seeded_tenants: set[str] = set()
        self._seed_locks: dict[str, asyncio.Lock] = {}

    def _connect(self) -> sqlite3.Connection:
        if self._conn is None:
            if self._db_path != ":memory:":
                Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(self._db_path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.executescript(_SQLITE_IDP_SCHEMA)
            conn.commit()
            self._conn = conn
        return self._conn

    async def _run(self, fn: Callable[[sqlite3.Connection], _T]) -> _T:
        def _locked() -> _T:
            with self._lock:
                conn = self._connect()
                return fn(conn)

        return await asyncio.to_thread(_locked)

    async def initialize(self) -> None:
        """Initialize the SQLite schema."""
        await self._run(lambda conn: conn.commit())

    async def close(self) -> None:
        """Close the active SQLite connection cleanly."""

        def _close() -> None:
            with self._lock:
                if self._conn is not None:
                    self._conn.close()
                    self._conn = None

        await asyncio.to_thread(_close)

    async def ensure_seeded(self, tenant_id: str) -> bool:
        """Idempotently seed default AI Software Factory data if tenant has no blueprints."""
        if tenant_id in self._seeded_tenants:
            return False
        seed_lock = self._seed_locks.setdefault(tenant_id, asyncio.Lock())
        async with seed_lock:
            if tenant_id in self._seeded_tenants:
                return False
            existing = await self.list_blueprints(tenant_id=tenant_id)
            if existing:
                self._seeded_tenants.add(tenant_id)
                return False

            seed = build_default_seed_data(tenant_id)
            for bp in seed["blueprints"]:
                await self.upsert_blueprint(bp)
            for ent in seed["entities"]:
                await self.upsert_entity(ent)
            for sc in seed["scorecards"]:
                await self.upsert_scorecard(sc)
            for camp in seed["campaigns"]:
                await self.upsert_campaign(camp)
            for act in seed["actions"]:
                await self.upsert_action(act)
            for auto in seed["automations"]:
                await self.upsert_automation(auto)
            for dash in seed["dashboards"]:
                await self.upsert_dashboard(dash)
            for integ in seed["integrations"]:
                await self.upsert_integration(integ)
            self._seeded_tenants.add(tenant_id)
            return True

    # ---- Blueprints ----

    async def upsert_blueprint(self, rec: BlueprintRecord) -> BlueprintRecord:
        """Insert or update a Blueprint schema."""
        rec.updated_at = now_iso()

        def _op(conn: sqlite3.Connection) -> BlueprintRecord:
            conn.execute(
                """
                INSERT INTO idp_blueprints (
                    blueprint_id, tenant_id, title, icon, description, schema_json,
                    relations_json, mirror_properties_json, calculation_properties_json,
                    aggregation_properties_json, permissions_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(tenant_id, blueprint_id) DO UPDATE SET
                    title=excluded.title, icon=excluded.icon, description=excluded.description,
                    schema_json=excluded.schema_json, relations_json=excluded.relations_json,
                    mirror_properties_json=excluded.mirror_properties_json,
                    calculation_properties_json=excluded.calculation_properties_json,
                    aggregation_properties_json=excluded.aggregation_properties_json,
                    permissions_json=excluded.permissions_json, updated_at=excluded.updated_at
                """,
                (
                    rec.blueprint_id,
                    rec.tenant_id,
                    rec.title,
                    rec.icon,
                    rec.description,
                    json.dumps(rec.schema),
                    json.dumps(rec.relations),
                    json.dumps(rec.mirror_properties),
                    json.dumps(rec.calculation_properties),
                    json.dumps(rec.aggregation_properties),
                    json.dumps(rec.permissions),
                    rec.created_at,
                    rec.updated_at,
                ),
            )
            conn.commit()
            return rec

        return await self._run(_op)

    async def list_blueprints(self, *, tenant_id: str) -> list[BlueprintRecord]:
        """List all Blueprints belonging to a tenant."""

        def _op(conn: sqlite3.Connection) -> list[BlueprintRecord]:
            rows = conn.execute(
                "SELECT * FROM idp_blueprints WHERE tenant_id = ? ORDER BY title ASC",
                (tenant_id,),
            ).fetchall()
            return [_row_to_blueprint(r) for r in rows]

        return await self._run(_op)

    async def get_blueprint(self, blueprint_id: str, *, tenant_id: str) -> BlueprintRecord | None:
        """Fetch a single Blueprint by ID."""

        def _op(conn: sqlite3.Connection) -> BlueprintRecord | None:
            row = conn.execute(
                "SELECT * FROM idp_blueprints WHERE tenant_id = ? AND blueprint_id = ?",
                (tenant_id, blueprint_id),
            ).fetchone()
            return _row_to_blueprint(row) if row else None

        return await self._run(_op)

    async def delete_blueprint(self, blueprint_id: str, *, tenant_id: str) -> bool:
        """Delete a Blueprint by ID."""

        def _op(conn: sqlite3.Connection) -> bool:
            cur = conn.execute(
                "DELETE FROM idp_blueprints WHERE tenant_id = ? AND blueprint_id = ?",
                (tenant_id, blueprint_id),
            )
            conn.commit()
            return cur.rowcount > 0

        return await self._run(_op)

    # ---- Catalog Entities ----

    async def upsert_entity(self, rec: CatalogEntityRecord) -> CatalogEntityRecord:
        """Insert or update a Software Catalog Entity."""
        rec.updated_at = now_iso()
        if not rec.entity_id:
            rec.entity_id = f"{rec.tenant_id}:{rec.blueprint_id}:{rec.identifier}"

        def _op(conn: sqlite3.Connection) -> CatalogEntityRecord:
            conn.execute(
                """
                INSERT INTO idp_entities (
                    entity_id, tenant_id, blueprint_id, identifier, title, team,
                    properties_json, relations_json, docs_markdown, ttl_expires_at,
                    created_by, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(entity_id) DO UPDATE SET
                    title=excluded.title, team=excluded.team,
                    properties_json=excluded.properties_json,
                    relations_json=excluded.relations_json,
                    docs_markdown=excluded.docs_markdown,
                    ttl_expires_at=excluded.ttl_expires_at,
                    updated_at=excluded.updated_at
                """,
                (
                    rec.entity_id,
                    rec.tenant_id,
                    rec.blueprint_id,
                    rec.identifier,
                    rec.title,
                    rec.team,
                    json.dumps(rec.properties),
                    json.dumps(rec.relations),
                    rec.docs_markdown,
                    rec.ttl_expires_at,
                    rec.created_by,
                    rec.created_at,
                    rec.updated_at,
                ),
            )
            conn.commit()
            return rec

        return await self._run(_op)

    async def list_entities(
        self,
        *,
        tenant_id: str,
        blueprint_id: str | None = None,
        team: str | None = None,
    ) -> list[CatalogEntityRecord]:
        """List Software Catalog Entities filtered by blueprint or team."""

        def _op(conn: sqlite3.Connection) -> list[CatalogEntityRecord]:
            clauses = ["tenant_id = ?"]
            params: list[Any] = [tenant_id]
            if blueprint_id:
                clauses.append("blueprint_id = ?")
                params.append(blueprint_id)
            if team:
                clauses.append("team = ?")
                params.append(team)
            sql = (
                f"SELECT * FROM idp_entities WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC"
            )
            return [_row_to_entity(r) for r in conn.execute(sql, params).fetchall()]

        return await self._run(_op)

    async def get_entity(
        self, blueprint_id: str, identifier: str, *, tenant_id: str
    ) -> CatalogEntityRecord | None:
        """Fetch a single Software Catalog Entity."""

        def _op(conn: sqlite3.Connection) -> CatalogEntityRecord | None:
            row = conn.execute(
                """
                SELECT * FROM idp_entities
                WHERE tenant_id = ? AND blueprint_id = ? AND identifier = ?
                """,
                (tenant_id, blueprint_id, identifier),
            ).fetchone()
            return _row_to_entity(row) if row else None

        return await self._run(_op)

    async def delete_entity(self, blueprint_id: str, identifier: str, *, tenant_id: str) -> bool:
        """Delete a Software Catalog Entity."""

        def _op(conn: sqlite3.Connection) -> bool:
            cur = conn.execute(
                """
                DELETE FROM idp_entities
                WHERE tenant_id = ? AND blueprint_id = ? AND identifier = ?
                """,
                (tenant_id, blueprint_id, identifier),
            )
            conn.commit()
            return cur.rowcount > 0

        return await self._run(_op)

    # ---- Scorecards & Campaigns ----

    async def upsert_scorecard(self, rec: ScorecardRecord) -> ScorecardRecord:
        """Insert or update a Maturity Scorecard."""
        rec.updated_at = now_iso()

        def _op(conn: sqlite3.Connection) -> ScorecardRecord:
            conn.execute(
                """
                INSERT INTO idp_scorecards (
                    scorecard_id, tenant_id, blueprint_id, title, description,
                    levels_json, rules_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(tenant_id, scorecard_id) DO UPDATE SET
                    blueprint_id=excluded.blueprint_id, title=excluded.title,
                    description=excluded.description, levels_json=excluded.levels_json,
                    rules_json=excluded.rules_json, updated_at=excluded.updated_at
                """,
                (
                    rec.scorecard_id,
                    rec.tenant_id,
                    rec.blueprint_id,
                    rec.title,
                    rec.description,
                    json.dumps(rec.levels),
                    json.dumps(rec.rules),
                    rec.created_at,
                    rec.updated_at,
                ),
            )
            conn.commit()
            return rec

        return await self._run(_op)

    async def list_scorecards(
        self, *, tenant_id: str, blueprint_id: str | None = None
    ) -> list[ScorecardRecord]:
        """List Scorecards for a tenant, optionally scoped to a Blueprint."""

        def _op(conn: sqlite3.Connection) -> list[ScorecardRecord]:
            if blueprint_id:
                rows = conn.execute(
                    "SELECT * FROM idp_scorecards WHERE tenant_id = ? AND blueprint_id = ?",
                    (tenant_id, blueprint_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM idp_scorecards WHERE tenant_id = ? ORDER BY title ASC",
                    (tenant_id,),
                ).fetchall()
            return [_row_to_scorecard(r) for r in rows]

        return await self._run(_op)

    async def get_scorecard(self, scorecard_id: str, *, tenant_id: str) -> ScorecardRecord | None:
        """Fetch a Scorecard by ID."""

        def _op(conn: sqlite3.Connection) -> ScorecardRecord | None:
            row = conn.execute(
                "SELECT * FROM idp_scorecards WHERE tenant_id = ? AND scorecard_id = ?",
                (tenant_id, scorecard_id),
            ).fetchone()
            return _row_to_scorecard(row) if row else None

        return await self._run(_op)

    async def delete_scorecard(self, scorecard_id: str, *, tenant_id: str) -> bool:
        """Delete a Scorecard by ID."""

        def _op(conn: sqlite3.Connection) -> bool:
            cur = conn.execute(
                "DELETE FROM idp_scorecards WHERE tenant_id = ? AND scorecard_id = ?",
                (tenant_id, scorecard_id),
            )
            conn.commit()
            return cur.rowcount > 0

        return await self._run(_op)

    async def upsert_campaign(self, rec: CampaignRecord) -> CampaignRecord:
        """Insert or update a time-bound Engineering Standards Campaign."""
        rec.updated_at = now_iso()

        def _op(conn: sqlite3.Connection) -> CampaignRecord:
            conn.execute(
                """
                INSERT INTO idp_campaigns (
                    campaign_id, tenant_id, title, description, blueprint_id, scorecard_id,
                    target_level, due_date, owner_team, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(tenant_id, campaign_id) DO UPDATE SET
                    title=excluded.title, description=excluded.description,
                    target_level=excluded.target_level, due_date=excluded.due_date,
                    owner_team=excluded.owner_team, status=excluded.status,
                    updated_at=excluded.updated_at
                """,
                (
                    rec.campaign_id,
                    rec.tenant_id,
                    rec.title,
                    rec.description,
                    rec.blueprint_id,
                    rec.scorecard_id,
                    rec.target_level,
                    rec.due_date,
                    rec.owner_team,
                    rec.status,
                    rec.created_at,
                    rec.updated_at,
                ),
            )
            conn.commit()
            return rec

        return await self._run(_op)

    async def list_campaigns(self, *, tenant_id: str) -> list[CampaignRecord]:
        """List Engineering Standards Campaigns for a tenant."""

        def _op(conn: sqlite3.Connection) -> list[CampaignRecord]:
            rows = conn.execute(
                "SELECT * FROM idp_campaigns WHERE tenant_id = ? ORDER BY due_date ASC",
                (tenant_id,),
            ).fetchall()
            return [_row_to_campaign(r) for r in rows]

        return await self._run(_op)

    async def get_campaign(self, campaign_id: str, *, tenant_id: str) -> CampaignRecord | None:
        """Fetch an Engineering Standards Campaign by ID."""

        def _op(conn: sqlite3.Connection) -> CampaignRecord | None:
            row = conn.execute(
                "SELECT * FROM idp_campaigns WHERE tenant_id = ? AND campaign_id = ?",
                (tenant_id, campaign_id),
            ).fetchone()
            return _row_to_campaign(row) if row else None

        return await self._run(_op)

    # ---- Self-Service Actions & Action Runs ----

    async def upsert_action(self, rec: SelfServiceActionRecord) -> SelfServiceActionRecord:
        """Insert or update a Self-Service Action."""
        rec.updated_at = now_iso()

        def _op(conn: sqlite3.Connection) -> SelfServiceActionRecord:
            conn.execute(
                """
                INSERT INTO idp_actions (
                    action_id, tenant_id, identifier, title, description, icon, category,
                    operation, blueprint_id, cta_label, input_schema_json, execution_backend,
                    execution_config_json, require_approval, approver_roles_json,
                    allowed_roles_json, ttl_hours, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(tenant_id, action_id) DO UPDATE SET
                    title=excluded.title, description=excluded.description, icon=excluded.icon,
                    category=excluded.category, operation=excluded.operation,
                    blueprint_id=excluded.blueprint_id, cta_label=excluded.cta_label,
                    input_schema_json=excluded.input_schema_json,
                    execution_backend=excluded.execution_backend,
                    execution_config_json=excluded.execution_config_json,
                    require_approval=excluded.require_approval,
                    approver_roles_json=excluded.approver_roles_json,
                    allowed_roles_json=excluded.allowed_roles_json,
                    ttl_hours=excluded.ttl_hours, updated_at=excluded.updated_at
                """,
                (
                    rec.action_id,
                    rec.tenant_id,
                    rec.identifier,
                    rec.title,
                    rec.description,
                    rec.icon,
                    rec.category,
                    rec.operation,
                    rec.blueprint_id,
                    rec.cta_label,
                    json.dumps(rec.input_schema),
                    rec.execution_backend,
                    json.dumps(rec.execution_config),
                    int(rec.require_approval),
                    json.dumps(rec.approver_roles),
                    json.dumps(rec.allowed_roles),
                    rec.ttl_hours,
                    rec.created_at,
                    rec.updated_at,
                ),
            )
            conn.commit()
            return rec

        return await self._run(_op)

    async def list_actions(
        self, *, tenant_id: str, blueprint_id: str | None = None
    ) -> list[SelfServiceActionRecord]:
        """List Self-Service Actions for a tenant."""

        def _op(conn: sqlite3.Connection) -> list[SelfServiceActionRecord]:
            if blueprint_id:
                rows = conn.execute(
                    """
                    SELECT * FROM idp_actions
                    WHERE tenant_id = ? AND (blueprint_id = ? OR blueprint_id IS NULL)
                    ORDER BY category ASC, title ASC
                    """,
                    (tenant_id, blueprint_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM idp_actions WHERE tenant_id = ? "
                    "ORDER BY category ASC, title ASC",
                    (tenant_id,),
                ).fetchall()
            return [_row_to_action(r) for r in rows]

        return await self._run(_op)

    async def get_action(self, action_id: str, *, tenant_id: str) -> SelfServiceActionRecord | None:
        """Fetch a Self-Service Action by ID or identifier."""

        def _op(conn: sqlite3.Connection) -> SelfServiceActionRecord | None:
            row = conn.execute(
                """
                SELECT * FROM idp_actions
                WHERE tenant_id = ? AND (action_id = ? OR identifier = ?)
                """,
                (tenant_id, action_id, action_id),
            ).fetchone()
            return _row_to_action(row) if row else None

        return await self._run(_op)

    async def delete_action(self, action_id: str, *, tenant_id: str) -> bool:
        """Delete a Self-Service Action by ID or identifier."""

        def _op(conn: sqlite3.Connection) -> bool:
            cur = conn.execute(
                "DELETE FROM idp_actions WHERE tenant_id = ? AND (action_id = ? OR identifier = ?)",
                (tenant_id, action_id, action_id),
            )
            conn.commit()
            return cur.rowcount > 0

        return await self._run(_op)

    async def save_action_run(self, rec: ActionRunRecord) -> ActionRunRecord:
        """Insert or update a Self-Service Action execution run."""
        rec.updated_at = now_iso()

        def _op(conn: sqlite3.Connection) -> ActionRunRecord:
            conn.execute(
                """
                INSERT INTO idp_action_runs (
                    action_run_id, tenant_id, action_id, action_title, entity_identifier,
                    status, inputs_json, outputs_json, logs_json, triggered_by, approved_by,
                    linked_run_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(action_run_id) DO UPDATE SET
                    status=excluded.status, outputs_json=excluded.outputs_json,
                    logs_json=excluded.logs_json, approved_by=excluded.approved_by,
                    linked_run_id=excluded.linked_run_id, updated_at=excluded.updated_at
                """,
                (
                    rec.action_run_id,
                    rec.tenant_id,
                    rec.action_id,
                    rec.action_title,
                    rec.entity_identifier,
                    rec.status,
                    json.dumps(rec.inputs),
                    json.dumps(rec.outputs),
                    json.dumps(rec.logs),
                    rec.triggered_by,
                    rec.approved_by,
                    rec.linked_run_id,
                    rec.created_at,
                    rec.updated_at,
                ),
            )
            conn.commit()
            return rec

        return await self._run(_op)

    async def list_action_runs(
        self, *, tenant_id: str, status: str | None = None, limit: int = 50
    ) -> list[ActionRunRecord]:
        """List Self-Service Action runs newest-first."""

        def _op(conn: sqlite3.Connection) -> list[ActionRunRecord]:
            if status:
                rows = conn.execute(
                    """
                    SELECT * FROM idp_action_runs
                    WHERE tenant_id = ? AND status = ?
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (tenant_id, status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM idp_action_runs WHERE tenant_id = ? "
                    "ORDER BY created_at DESC LIMIT ?",
                    (tenant_id, limit),
                ).fetchall()
            return [_row_to_action_run(r) for r in rows]

        return await self._run(_op)

    async def get_action_run(self, action_run_id: str, *, tenant_id: str) -> ActionRunRecord | None:
        """Fetch a Self-Service Action run by ID."""

        def _op(conn: sqlite3.Connection) -> ActionRunRecord | None:
            row = conn.execute(
                "SELECT * FROM idp_action_runs WHERE tenant_id = ? AND action_run_id = ?",
                (tenant_id, action_run_id),
            ).fetchone()
            return _row_to_action_run(row) if row else None

        return await self._run(_op)

    # ---- Automations, Dashboards & Integrations ----

    async def upsert_automation(self, rec: AutomationRecord) -> AutomationRecord:
        """Insert or update an event-driven Automation / Visual Workflow DAG."""
        rec.updated_at = now_iso()

        def _op(conn: sqlite3.Connection) -> AutomationRecord:
            conn.execute(
                """
                INSERT INTO idp_automations (
                    automation_id, tenant_id, title, description, enabled, trigger_type,
                    trigger_blueprint_id, condition_json, dag_nodes_json, dag_edges_json,
                    action_config_json, run_count, last_triggered_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(tenant_id, automation_id) DO UPDATE SET
                    title=excluded.title, description=excluded.description,
                    enabled=excluded.enabled, trigger_type=excluded.trigger_type,
                    trigger_blueprint_id=excluded.trigger_blueprint_id,
                    condition_json=excluded.condition_json,
                    dag_nodes_json=excluded.dag_nodes_json,
                    dag_edges_json=excluded.dag_edges_json,
                    action_config_json=excluded.action_config_json,
                    run_count=excluded.run_count,
                    last_triggered_at=excluded.last_triggered_at,
                    updated_at=excluded.updated_at
                """,
                (
                    rec.automation_id,
                    rec.tenant_id,
                    rec.title,
                    rec.description,
                    int(rec.enabled),
                    rec.trigger_type,
                    rec.trigger_blueprint_id,
                    json.dumps(rec.condition),
                    json.dumps(rec.dag_nodes),
                    json.dumps(rec.dag_edges),
                    json.dumps(rec.action_config),
                    rec.run_count,
                    rec.last_triggered_at,
                    rec.created_at,
                    rec.updated_at,
                ),
            )
            conn.commit()
            return rec

        return await self._run(_op)

    async def list_automations(self, *, tenant_id: str) -> list[AutomationRecord]:
        """List Automations for a tenant."""

        def _op(conn: sqlite3.Connection) -> list[AutomationRecord]:
            rows = conn.execute(
                "SELECT * FROM idp_automations WHERE tenant_id = ? ORDER BY title ASC",
                (tenant_id,),
            ).fetchall()
            return [_row_to_automation(r) for r in rows]

        return await self._run(_op)

    async def get_automation(
        self, automation_id: str, *, tenant_id: str
    ) -> AutomationRecord | None:
        """Fetch an Automation by ID."""

        def _op(conn: sqlite3.Connection) -> AutomationRecord | None:
            row = conn.execute(
                "SELECT * FROM idp_automations WHERE tenant_id = ? AND automation_id = ?",
                (tenant_id, automation_id),
            ).fetchone()
            return _row_to_automation(row) if row else None

        return await self._run(_op)

    async def delete_automation(self, automation_id: str, *, tenant_id: str) -> bool:
        """Delete an Automation by ID."""

        def _op(conn: sqlite3.Connection) -> bool:
            cur = conn.execute(
                "DELETE FROM idp_automations WHERE tenant_id = ? AND automation_id = ?",
                (tenant_id, automation_id),
            )
            conn.commit()
            return cur.rowcount > 0

        return await self._run(_op)

    async def upsert_dashboard(self, rec: DashboardRecord) -> DashboardRecord:
        """Insert or update a Customizable Dashboard."""
        rec.updated_at = now_iso()

        def _op(conn: sqlite3.Connection) -> DashboardRecord:
            conn.execute(
                """
                INSERT INTO idp_dashboards (
                    dashboard_id, tenant_id, slug, title, persona, description,
                    widgets_json, is_private, created_by, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(tenant_id, dashboard_id) DO UPDATE SET
                    title=excluded.title, persona=excluded.persona,
                    description=excluded.description, widgets_json=excluded.widgets_json,
                    is_private=excluded.is_private, updated_at=excluded.updated_at
                """,
                (
                    rec.dashboard_id,
                    rec.tenant_id,
                    rec.slug,
                    rec.title,
                    rec.persona,
                    rec.description,
                    json.dumps(rec.widgets),
                    int(rec.is_private),
                    rec.created_by,
                    rec.created_at,
                    rec.updated_at,
                ),
            )
            conn.commit()
            return rec

        return await self._run(_op)

    async def list_dashboards(self, *, tenant_id: str) -> list[DashboardRecord]:
        """List Dashboards for a tenant."""

        def _op(conn: sqlite3.Connection) -> list[DashboardRecord]:
            rows = conn.execute(
                "SELECT * FROM idp_dashboards WHERE tenant_id = ? ORDER BY title ASC",
                (tenant_id,),
            ).fetchall()
            return [_row_to_dashboard(r) for r in rows]

        return await self._run(_op)

    async def get_dashboard(self, dashboard_id: str, *, tenant_id: str) -> DashboardRecord | None:
        """Fetch a Dashboard by ID or slug."""

        def _op(conn: sqlite3.Connection) -> DashboardRecord | None:
            row = conn.execute(
                """
                SELECT * FROM idp_dashboards
                WHERE tenant_id = ? AND (dashboard_id = ? OR slug = ?)
                """,
                (tenant_id, dashboard_id, dashboard_id),
            ).fetchone()
            return _row_to_dashboard(row) if row else None

        return await self._run(_op)

    async def delete_dashboard(self, dashboard_id: str, *, tenant_id: str) -> bool:
        """Delete a Dashboard by ID."""

        def _op(conn: sqlite3.Connection) -> bool:
            cur = conn.execute(
                "DELETE FROM idp_dashboards WHERE tenant_id = ? AND dashboard_id = ?",
                (tenant_id, dashboard_id),
            )
            conn.commit()
            return cur.rowcount > 0

        return await self._run(_op)

    async def upsert_integration(self, rec: IntegrationRecord) -> IntegrationRecord:
        """Insert or update an Ocean-style Integration / Data Exporter."""
        rec.updated_at = now_iso()

        def _op(conn: sqlite3.Connection) -> IntegrationRecord:
            conn.execute(
                """
                INSERT INTO idp_integrations (
                    integration_id, tenant_id, kind, title, status, target_blueprint_id,
                    mapping_yaml, sample_payload_json, entities_synced, last_sync_at,
                    last_error, event_log_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(tenant_id, integration_id) DO UPDATE SET
                    title=excluded.title, status=excluded.status,
                    target_blueprint_id=excluded.target_blueprint_id,
                    mapping_yaml=excluded.mapping_yaml,
                    sample_payload_json=excluded.sample_payload_json,
                    entities_synced=excluded.entities_synced,
                    last_sync_at=excluded.last_sync_at, last_error=excluded.last_error,
                    event_log_json=excluded.event_log_json, updated_at=excluded.updated_at
                """,
                (
                    rec.integration_id,
                    rec.tenant_id,
                    rec.kind,
                    rec.title,
                    rec.status,
                    rec.target_blueprint_id,
                    rec.mapping_yaml,
                    json.dumps(rec.sample_payload),
                    rec.entities_synced,
                    rec.last_sync_at,
                    rec.last_error,
                    json.dumps(rec.event_log[-30:]),
                    rec.created_at,
                    rec.updated_at,
                ),
            )
            conn.commit()
            return rec

        return await self._run(_op)

    async def list_integrations(self, *, tenant_id: str) -> list[IntegrationRecord]:
        """List Integrations / Data Sources for a tenant."""

        def _op(conn: sqlite3.Connection) -> list[IntegrationRecord]:
            rows = conn.execute(
                "SELECT * FROM idp_integrations WHERE tenant_id = ? ORDER BY title ASC",
                (tenant_id,),
            ).fetchall()
            return [_row_to_integration(r) for r in rows]

        return await self._run(_op)

    async def get_integration(
        self, integration_id: str, *, tenant_id: str
    ) -> IntegrationRecord | None:
        """Fetch an Integration by ID."""

        def _op(conn: sqlite3.Connection) -> IntegrationRecord | None:
            row = conn.execute(
                "SELECT * FROM idp_integrations WHERE tenant_id = ? AND integration_id = ?",
                (tenant_id, integration_id),
            ).fetchone()
            return _row_to_integration(row) if row else None

        return await self._run(_op)

    async def list_tenant_ids(self) -> list[str]:
        """Return distinct tenant identifiers with seeded or active IDP records."""

        def _op(conn: sqlite3.Connection) -> list[str]:
            rows = conn.execute(
                """
                SELECT DISTINCT tenant_id FROM idp_entities
                UNION
                SELECT DISTINCT tenant_id FROM idp_campaigns
                UNION
                SELECT DISTINCT tenant_id FROM idp_blueprints
                ORDER BY tenant_id ASC
                """
            ).fetchall()
            return [str(r["tenant_id"]) for r in rows if r["tenant_id"]]

        return await self._run(_op)


__all__ = ["SQLiteIDPStore"]
