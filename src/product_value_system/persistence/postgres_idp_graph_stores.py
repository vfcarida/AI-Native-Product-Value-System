"""Async PostgreSQL RLS-bound stores for Agentic IDP & Engineering Context Graph (Wave 13).

Provides multi-pod PostgreSQL parity (binding ``app.current_tenant`` via
``PostgresDatabase.*_for_tenant``) for:
- ``PostgresIDPStore`` (blueprints, entities, scorecards, campaigns, actions, action runs,
  automations, dashboards, integrations + idempotent default seeding)
- ``PostgresContextGraphStore`` (full ``ContextGraphStore`` protocol over PostgreSQL)
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from product_value_system.context_graph.models import EdgeType, GraphEdge, GraphNode, NodeType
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
)
from product_value_system.persistence.idp_seed import build_default_seed_data
from product_value_system.persistence.postgres_product_delivery_stores import (
    _loads_json,
    _now_dt,
    _PostgresTenantMixin,
    _to_iso,
)

_TOKEN_RE = re.compile(r"[a-z0-9_]+")


class PostgresIDPStore(_PostgresTenantMixin):
    """Async PostgreSQL + RLS store matching ``SQLiteIDPStore``."""

    def __init__(self, database: Any) -> None:
        super().__init__(database)
        self._seeded_tenants: set[str] = set()
        self._seed_locks: dict[str, asyncio.Lock] = {}

    async def ensure_seeded(self, tenant_id: str) -> bool:
        """Idempotently populate default AI Software Factory data if tenant has no blueprints."""
        if tenant_id in self._seeded_tenants:
            return False
        seed_lock = self._seed_locks.setdefault(tenant_id, asyncio.Lock())
        async with seed_lock:
            if tenant_id in self._seeded_tenants:
                return False
            if await self.list_blueprints(tenant_id=tenant_id):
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
        """Insert or update a Software Catalog Blueprint under RLS."""
        now = _now_dt()
        rec.updated_at = now.isoformat()
        await self._exec(
            rec.tenant_id,
            """
            INSERT INTO idp_blueprints (
                blueprint_id, tenant_id, title, icon, description, schema_json,
                relations_json, mirror_properties_json, calculation_properties_json,
                aggregation_properties_json, permissions_json, created_at, updated_at
            ) VALUES (
                $1,$2,$3,$4,$5,$6::jsonb,$7::jsonb,$8::jsonb,$9::jsonb,
                $10::jsonb,$11::jsonb,$12,$13
            )
            ON CONFLICT (blueprint_id) DO UPDATE SET
                title=EXCLUDED.title, icon=EXCLUDED.icon, description=EXCLUDED.description,
                schema_json=EXCLUDED.schema_json, relations_json=EXCLUDED.relations_json,
                mirror_properties_json=EXCLUDED.mirror_properties_json,
                calculation_properties_json=EXCLUDED.calculation_properties_json,
                aggregation_properties_json=EXCLUDED.aggregation_properties_json,
                permissions_json=EXCLUDED.permissions_json, updated_at=EXCLUDED.updated_at
            """,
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
            now,
            now,
        )
        return rec

    @staticmethod
    def _row_to_bp(r: dict[str, Any]) -> BlueprintRecord:
        return BlueprintRecord(
            blueprint_id=str(r["blueprint_id"]),
            tenant_id=str(r["tenant_id"]),
            title=str(r["title"]),
            icon=str(r.get("icon", "box")),
            description=str(r.get("description", "")),
            schema=_loads_json(r.get("schema_json"), {}),
            relations=_loads_json(r.get("relations_json"), {}),
            mirror_properties=_loads_json(r.get("mirror_properties_json"), {}),
            calculation_properties=_loads_json(r.get("calculation_properties_json"), {}),
            aggregation_properties=_loads_json(r.get("aggregation_properties_json"), {}),
            permissions=_loads_json(r.get("permissions_json"), {}),
            created_at=_to_iso(r.get("created_at")),
            updated_at=_to_iso(r.get("updated_at")),
        )

    async def list_blueprints(self, *, tenant_id: str) -> list[BlueprintRecord]:
        """List Blueprints for a tenant."""
        rows = await self._fetch(
            tenant_id,
            "SELECT * FROM idp_blueprints WHERE tenant_id = $1 ORDER BY title ASC",
            tenant_id,
        )
        return [self._row_to_bp(r) for r in rows]

    async def get_blueprint(self, blueprint_id: str, *, tenant_id: str) -> BlueprintRecord | None:
        """Fetch a Blueprint by ID."""
        r = await self._fetchrow(
            tenant_id,
            "SELECT * FROM idp_blueprints WHERE tenant_id = $1 AND blueprint_id = $2",
            tenant_id,
            blueprint_id,
        )
        return self._row_to_bp(r) if r else None

    async def delete_blueprint(self, blueprint_id: str, *, tenant_id: str) -> bool:
        """Delete a Blueprint by ID."""
        res = await self._exec(
            tenant_id,
            "DELETE FROM idp_blueprints WHERE tenant_id = $1 AND blueprint_id = $2",
            tenant_id,
            blueprint_id,
        )
        return not res.endswith(" 0")

    # ---- Entities ----

    @staticmethod
    def _row_to_ent(r: dict[str, Any]) -> CatalogEntityRecord:
        return CatalogEntityRecord(
            entity_id=str(r["entity_id"]),
            tenant_id=str(r["tenant_id"]),
            blueprint_id=str(r["blueprint_id"]),
            identifier=str(r["identifier"]),
            title=str(r["title"]),
            team=str(r.get("team", "")),
            properties=_loads_json(r.get("properties_json"), {}),
            relations=_loads_json(r.get("relations_json"), {}),
            docs_markdown=str(r.get("docs_markdown", "")),
            ttl_expires_at=r.get("ttl_expires_at"),
            created_by=str(r.get("created_by", "system")),
            created_at=_to_iso(r.get("created_at")),
            updated_at=_to_iso(r.get("updated_at")),
        )

    async def upsert_entity(self, rec: CatalogEntityRecord) -> CatalogEntityRecord:
        """Insert or update a Software Catalog Entity under RLS."""
        now = _now_dt()
        rec.updated_at = now.isoformat()
        if not rec.entity_id:
            rec.entity_id = f"{rec.tenant_id}:{rec.blueprint_id}:{rec.identifier}"
        await self._exec(
            rec.tenant_id,
            """
            INSERT INTO idp_entities (
                entity_id, tenant_id, blueprint_id, identifier, title, team,
                properties_json, relations_json, docs_markdown, ttl_expires_at,
                created_by, created_at, updated_at
            ) VALUES ($1,$2,$3,$4,$5,$6,$7::jsonb,$8::jsonb,$9,$10,$11,$12,$13)
            ON CONFLICT (entity_id) DO UPDATE SET
                title=EXCLUDED.title, team=EXCLUDED.team,
                properties_json=EXCLUDED.properties_json,
                relations_json=EXCLUDED.relations_json,
                docs_markdown=EXCLUDED.docs_markdown,
                ttl_expires_at=EXCLUDED.ttl_expires_at,
                updated_at=EXCLUDED.updated_at
            """,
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
            now,
            now,
        )
        return rec

    async def list_entities(
        self,
        *,
        tenant_id: str,
        blueprint_id: str | None = None,
        team: str | None = None,
    ) -> list[CatalogEntityRecord]:
        """List Software Catalog Entities under RLS."""
        clauses = ["tenant_id = $1"]
        params: list[Any] = [tenant_id]
        if blueprint_id:
            params.append(blueprint_id)
            clauses.append(f"blueprint_id = ${len(params)}")
        if team:
            params.append(team)
            clauses.append(f"team = ${len(params)}")
        sql = f"SELECT * FROM idp_entities WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC"
        return [self._row_to_ent(r) for r in await self._fetch(tenant_id, sql, *params)]

    async def get_entity(
        self, blueprint_id: str, identifier: str, *, tenant_id: str
    ) -> CatalogEntityRecord | None:
        """Fetch a single Catalog Entity."""
        r = await self._fetchrow(
            tenant_id,
            "SELECT * FROM idp_entities "
            "WHERE tenant_id = $1 AND blueprint_id = $2 AND identifier = $3",
            tenant_id,
            blueprint_id,
            identifier,
        )
        return self._row_to_ent(r) if r else None

    async def delete_entity(self, blueprint_id: str, identifier: str, *, tenant_id: str) -> bool:
        """Delete a Catalog Entity."""
        res = await self._exec(
            tenant_id,
            "DELETE FROM idp_entities "
            "WHERE tenant_id = $1 AND blueprint_id = $2 AND identifier = $3",
            tenant_id,
            blueprint_id,
            identifier,
        )
        return not res.endswith(" 0")

    # ---- Scorecards & Campaigns ----

    async def upsert_scorecard(self, rec: ScorecardRecord) -> ScorecardRecord:
        """Insert or update a Maturity Scorecard."""
        now = _now_dt()
        rec.updated_at = now.isoformat()
        await self._exec(
            rec.tenant_id,
            """
            INSERT INTO idp_scorecards (
                scorecard_id, tenant_id, blueprint_id, title, description,
                levels_json, rules_json, created_at, updated_at
            ) VALUES ($1,$2,$3,$4,$5,$6::jsonb,$7::jsonb,$8,$9)
            ON CONFLICT (scorecard_id) DO UPDATE SET
                title=EXCLUDED.title, description=EXCLUDED.description,
                levels_json=EXCLUDED.levels_json, rules_json=EXCLUDED.rules_json,
                updated_at=EXCLUDED.updated_at
            """,
            rec.scorecard_id,
            rec.tenant_id,
            rec.blueprint_id,
            rec.title,
            rec.description,
            json.dumps(rec.levels),
            json.dumps(rec.rules),
            now,
            now,
        )
        return rec

    @staticmethod
    def _row_to_sc(r: dict[str, Any]) -> ScorecardRecord:
        return ScorecardRecord(
            scorecard_id=str(r["scorecard_id"]),
            tenant_id=str(r["tenant_id"]),
            blueprint_id=str(r["blueprint_id"]),
            title=str(r["title"]),
            description=str(r.get("description", "")),
            levels=_loads_json(r.get("levels_json"), []),
            rules=_loads_json(r.get("rules_json"), []),
            created_at=_to_iso(r.get("created_at")),
            updated_at=_to_iso(r.get("updated_at")),
        )

    async def list_scorecards(
        self, *, tenant_id: str, blueprint_id: str | None = None
    ) -> list[ScorecardRecord]:
        """List Maturity Scorecards."""
        if blueprint_id:
            rows = await self._fetch(
                tenant_id,
                "SELECT * FROM idp_scorecards WHERE tenant_id = $1 AND blueprint_id = $2",
                tenant_id,
                blueprint_id,
            )
        else:
            rows = await self._fetch(
                tenant_id,
                "SELECT * FROM idp_scorecards WHERE tenant_id = $1 ORDER BY title ASC",
                tenant_id,
            )
        return [self._row_to_sc(r) for r in rows]

    async def get_scorecard(self, scorecard_id: str, *, tenant_id: str) -> ScorecardRecord | None:
        """Fetch a Scorecard by ID."""
        r = await self._fetchrow(
            tenant_id,
            "SELECT * FROM idp_scorecards WHERE tenant_id = $1 AND scorecard_id = $2",
            tenant_id,
            scorecard_id,
        )
        return self._row_to_sc(r) if r else None

    async def delete_scorecard(self, scorecard_id: str, *, tenant_id: str) -> bool:
        """Delete a Scorecard by ID."""
        res = await self._exec(
            tenant_id,
            "DELETE FROM idp_scorecards WHERE tenant_id = $1 AND scorecard_id = $2",
            tenant_id,
            scorecard_id,
        )
        return not res.endswith(" 0")

    async def upsert_campaign(self, rec: CampaignRecord) -> CampaignRecord:
        """Insert or update an Engineering Campaign."""
        now = _now_dt()
        rec.updated_at = now.isoformat()
        await self._exec(
            rec.tenant_id,
            """
            INSERT INTO idp_campaigns (
                campaign_id, tenant_id, title, description, blueprint_id, scorecard_id,
                target_level, due_date, owner_team, status, created_at, updated_at
            ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)
            ON CONFLICT (campaign_id) DO UPDATE SET
                title=EXCLUDED.title, target_level=EXCLUDED.target_level,
                due_date=EXCLUDED.due_date, status=EXCLUDED.status,
                updated_at=EXCLUDED.updated_at
            """,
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
            now,
            now,
        )
        return rec

    async def list_campaigns(self, *, tenant_id: str) -> list[CampaignRecord]:
        """List Engineering Campaigns."""
        rows = await self._fetch(
            tenant_id,
            "SELECT * FROM idp_campaigns WHERE tenant_id = $1 ORDER BY due_date ASC",
            tenant_id,
        )
        return [
            CampaignRecord(
                campaign_id=str(r["campaign_id"]),
                tenant_id=str(r["tenant_id"]),
                title=str(r["title"]),
                description=str(r.get("description", "")),
                blueprint_id=str(r["blueprint_id"]),
                scorecard_id=str(r["scorecard_id"]),
                target_level=str(r.get("target_level", "Gold")),
                due_date=str(r.get("due_date", "")),
                owner_team=str(r.get("owner_team", "platform")),
                status=str(r.get("status", "active")),
                created_at=_to_iso(r.get("created_at")),
                updated_at=_to_iso(r.get("updated_at")),
            )
            for r in rows
        ]

    # ---- Self-Service Actions & Runs ----

    async def upsert_action(self, rec: SelfServiceActionRecord) -> SelfServiceActionRecord:
        """Insert or update a Self-Service Action."""
        now = _now_dt()
        rec.updated_at = now.isoformat()
        await self._exec(
            rec.tenant_id,
            """
            INSERT INTO idp_actions (
                action_id, tenant_id, identifier, title, description, icon, category,
                operation, blueprint_id, cta_label, input_schema_json, execution_backend,
                execution_config_json, require_approval, approver_roles_json,
                allowed_roles_json, ttl_hours, created_at, updated_at
            ) VALUES (
                $1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11::jsonb,$12,$13::jsonb,$14,$15::jsonb,
                $16::jsonb,$17,$18,$19
            )
            ON CONFLICT (action_id) DO UPDATE SET
                title=EXCLUDED.title, description=EXCLUDED.description,
                input_schema_json=EXCLUDED.input_schema_json,
                execution_config_json=EXCLUDED.execution_config_json,
                require_approval=EXCLUDED.require_approval, updated_at=EXCLUDED.updated_at
            """,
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
            bool(rec.require_approval),
            json.dumps(rec.approver_roles),
            json.dumps(rec.allowed_roles),
            rec.ttl_hours,
            now,
            now,
        )
        return rec

    @staticmethod
    def _row_to_action(r: dict[str, Any]) -> SelfServiceActionRecord:
        return SelfServiceActionRecord(
            action_id=str(r["action_id"]),
            tenant_id=str(r["tenant_id"]),
            identifier=str(r["identifier"]),
            title=str(r["title"]),
            description=str(r.get("description", "")),
            icon=str(r.get("icon", "zap")),
            category=str(r.get("category", "Feature Release")),
            operation=str(r.get("operation", "create")),
            blueprint_id=r.get("blueprint_id"),
            cta_label=str(r.get("cta_label", "Execute")),
            input_schema=_loads_json(r.get("input_schema_json"), {}),
            execution_backend=str(r.get("execution_backend", "catalog_upsert")),
            execution_config=_loads_json(r.get("execution_config_json"), {}),
            require_approval=bool(r.get("require_approval", False)),
            approver_roles=_loads_json(r.get("approver_roles_json"), []),
            allowed_roles=_loads_json(r.get("allowed_roles_json"), []),
            ttl_hours=r.get("ttl_hours"),
            created_at=_to_iso(r.get("created_at")),
            updated_at=_to_iso(r.get("updated_at")),
        )

    async def list_actions(
        self, *, tenant_id: str, blueprint_id: str | None = None
    ) -> list[SelfServiceActionRecord]:
        """List Self-Service Actions."""
        if blueprint_id:
            rows = await self._fetch(
                tenant_id,
                "SELECT * FROM idp_actions WHERE tenant_id = $1 "
                "AND (blueprint_id = $2 OR blueprint_id IS NULL) ORDER BY category ASC",
                tenant_id,
                blueprint_id,
            )
        else:
            rows = await self._fetch(
                tenant_id,
                "SELECT * FROM idp_actions WHERE tenant_id = $1 ORDER BY category ASC",
                tenant_id,
            )
        return [self._row_to_action(r) for r in rows]

    async def get_action(self, action_id: str, *, tenant_id: str) -> SelfServiceActionRecord | None:
        """Fetch a Self-Service Action by ID or identifier."""
        r = await self._fetchrow(
            tenant_id,
            "SELECT * FROM idp_actions WHERE tenant_id = $1 "
            "AND (action_id = $2 OR identifier = $2)",
            tenant_id,
            action_id,
        )
        return self._row_to_action(r) if r else None

    async def delete_action(self, action_id: str, *, tenant_id: str) -> bool:
        """Delete a Self-Service Action by ID or identifier."""
        res = await self._exec(
            tenant_id,
            "DELETE FROM idp_actions WHERE tenant_id = $1 AND (action_id = $2 OR identifier = $2)",
            tenant_id,
            action_id,
        )
        return not res.endswith(" 0")

    async def save_action_run(self, rec: ActionRunRecord) -> ActionRunRecord:
        """Insert or update a Self-Service Action Run."""
        now = _now_dt()
        rec.updated_at = now.isoformat()
        await self._exec(
            rec.tenant_id,
            """
            INSERT INTO idp_action_runs (
                action_run_id, tenant_id, action_id, action_title, entity_identifier,
                status, inputs_json, outputs_json, logs_json, triggered_by,
                approved_by, linked_run_id, created_at, updated_at
            ) VALUES ($1,$2,$3,$4,$5,$6,$7::jsonb,$8::jsonb,$9::jsonb,$10,$11,$12,$13,$14)
            ON CONFLICT (action_run_id) DO UPDATE SET
                status=EXCLUDED.status, outputs_json=EXCLUDED.outputs_json,
                logs_json=EXCLUDED.logs_json, approved_by=EXCLUDED.approved_by,
                linked_run_id=EXCLUDED.linked_run_id, updated_at=EXCLUDED.updated_at
            """,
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
            now,
            now,
        )
        return rec

    @staticmethod
    def _row_to_arun(r: dict[str, Any]) -> ActionRunRecord:
        return ActionRunRecord(
            action_run_id=str(r["action_run_id"]),
            tenant_id=str(r["tenant_id"]),
            action_id=str(r["action_id"]),
            action_title=str(r.get("action_title", "")),
            entity_identifier=r.get("entity_identifier"),
            status=str(r.get("status", "succeeded")),
            inputs=_loads_json(r.get("inputs_json"), {}),
            outputs=_loads_json(r.get("outputs_json"), {}),
            logs=_loads_json(r.get("logs_json"), []),
            triggered_by=str(r.get("triggered_by", "system")),
            approved_by=r.get("approved_by"),
            linked_run_id=r.get("linked_run_id"),
            created_at=_to_iso(r.get("created_at")),
            updated_at=_to_iso(r.get("updated_at")),
        )

    async def list_action_runs(
        self, *, tenant_id: str, status: str | None = None, limit: int = 50
    ) -> list[ActionRunRecord]:
        """List Self-Service Action Runs."""
        if status:
            rows = await self._fetch(
                tenant_id,
                "SELECT * FROM idp_action_runs WHERE tenant_id = $1 AND status = $2 "
                "ORDER BY created_at DESC LIMIT $3",
                tenant_id,
                status,
                limit,
            )
        else:
            rows = await self._fetch(
                tenant_id,
                "SELECT * FROM idp_action_runs WHERE tenant_id = $1 "
                "ORDER BY created_at DESC LIMIT $2",
                tenant_id,
                limit,
            )
        return [self._row_to_arun(r) for r in rows]

    async def get_action_run(self, action_run_id: str, *, tenant_id: str) -> ActionRunRecord | None:
        """Fetch an Action Run by ID."""
        r = await self._fetchrow(
            tenant_id,
            "SELECT * FROM idp_action_runs WHERE tenant_id = $1 AND action_run_id = $2",
            tenant_id,
            action_run_id,
        )
        return self._row_to_arun(r) if r else None

    # ---- Automations, Dashboards & Integrations ----

    async def upsert_automation(self, rec: AutomationRecord) -> AutomationRecord:
        """Insert or update an event-driven Automation."""
        now = _now_dt()
        rec.updated_at = now.isoformat()
        await self._exec(
            rec.tenant_id,
            """
            INSERT INTO idp_automations (
                automation_id, tenant_id, title, description, enabled, trigger_type,
                trigger_blueprint_id, condition_json, dag_nodes_json, dag_edges_json,
                action_config_json, run_count, last_triggered_at, created_at, updated_at
            ) VALUES (
                $1,$2,$3,$4,$5,$6,$7,$8::jsonb,$9::jsonb,$10::jsonb,$11::jsonb,$12,$13,$14,$15
            )
            ON CONFLICT (automation_id) DO UPDATE SET
                title=EXCLUDED.title, enabled=EXCLUDED.enabled,
                dag_nodes_json=EXCLUDED.dag_nodes_json, dag_edges_json=EXCLUDED.dag_edges_json,
                run_count=EXCLUDED.run_count, last_triggered_at=EXCLUDED.last_triggered_at,
                updated_at=EXCLUDED.updated_at
            """,
            rec.automation_id,
            rec.tenant_id,
            rec.title,
            rec.description,
            bool(rec.enabled),
            rec.trigger_type,
            rec.trigger_blueprint_id,
            json.dumps(rec.condition),
            json.dumps(rec.dag_nodes),
            json.dumps(rec.dag_edges),
            json.dumps(rec.action_config),
            int(rec.run_count),
            rec.last_triggered_at,
            now,
            now,
        )
        return rec

    @staticmethod
    def _row_to_auto(r: dict[str, Any]) -> AutomationRecord:
        return AutomationRecord(
            automation_id=str(r["automation_id"]),
            tenant_id=str(r["tenant_id"]),
            title=str(r["title"]),
            description=str(r.get("description", "")),
            enabled=bool(r.get("enabled", True)),
            trigger_type=str(r.get("trigger_type", "entity_updated")),
            trigger_blueprint_id=r.get("trigger_blueprint_id"),
            condition=_loads_json(r.get("condition_json"), {}),
            dag_nodes=_loads_json(r.get("dag_nodes_json"), []),
            dag_edges=_loads_json(r.get("dag_edges_json"), []),
            action_config=_loads_json(r.get("action_config_json"), {}),
            run_count=int(r.get("run_count", 0)),
            last_triggered_at=r.get("last_triggered_at"),
            created_at=_to_iso(r.get("created_at")),
            updated_at=_to_iso(r.get("updated_at")),
        )

    async def list_automations(self, *, tenant_id: str) -> list[AutomationRecord]:
        """List Automations."""
        rows = await self._fetch(
            tenant_id,
            "SELECT * FROM idp_automations WHERE tenant_id = $1 ORDER BY title ASC",
            tenant_id,
        )
        return [self._row_to_auto(r) for r in rows]

    async def get_automation(
        self, automation_id: str, *, tenant_id: str
    ) -> AutomationRecord | None:
        """Fetch an Automation by ID."""
        r = await self._fetchrow(
            tenant_id,
            "SELECT * FROM idp_automations WHERE tenant_id = $1 AND automation_id = $2",
            tenant_id,
            automation_id,
        )
        return self._row_to_auto(r) if r else None

    async def delete_automation(self, automation_id: str, *, tenant_id: str) -> bool:
        """Delete an Automation by ID."""
        res = await self._exec(
            tenant_id,
            "DELETE FROM idp_automations WHERE tenant_id = $1 AND automation_id = $2",
            tenant_id,
            automation_id,
        )
        return not res.endswith(" 0")

    async def upsert_dashboard(self, rec: DashboardRecord) -> DashboardRecord:
        """Insert or update a Customizable Dashboard."""
        now = _now_dt()
        rec.updated_at = now.isoformat()
        await self._exec(
            rec.tenant_id,
            """
            INSERT INTO idp_dashboards (
                dashboard_id, tenant_id, slug, title, persona, description,
                widgets_json, is_private, created_by, created_at, updated_at
            ) VALUES ($1,$2,$3,$4,$5,$6,$7::jsonb,$8,$9,$10,$11)
            ON CONFLICT (dashboard_id) DO UPDATE SET
                title=EXCLUDED.title, persona=EXCLUDED.persona,
                widgets_json=EXCLUDED.widgets_json, updated_at=EXCLUDED.updated_at
            """,
            rec.dashboard_id,
            rec.tenant_id,
            rec.slug,
            rec.title,
            rec.persona,
            rec.description,
            json.dumps(rec.widgets),
            bool(rec.is_private),
            rec.created_by,
            now,
            now,
        )
        return rec

    @staticmethod
    def _row_to_dash(r: dict[str, Any]) -> DashboardRecord:
        return DashboardRecord(
            dashboard_id=str(r["dashboard_id"]),
            tenant_id=str(r["tenant_id"]),
            slug=str(r["slug"]),
            title=str(r["title"]),
            persona=str(r.get("persona", "all")),
            description=str(r.get("description", "")),
            widgets=_loads_json(r.get("widgets_json"), []),
            is_private=bool(r.get("is_private", False)),
            created_by=str(r.get("created_by", "system")),
            created_at=_to_iso(r.get("created_at")),
            updated_at=_to_iso(r.get("updated_at")),
        )

    async def list_dashboards(self, *, tenant_id: str) -> list[DashboardRecord]:
        """List Dashboards."""
        rows = await self._fetch(
            tenant_id,
            "SELECT * FROM idp_dashboards WHERE tenant_id = $1 ORDER BY title ASC",
            tenant_id,
        )
        return [self._row_to_dash(r) for r in rows]

    async def get_dashboard(self, dashboard_id: str, *, tenant_id: str) -> DashboardRecord | None:
        """Fetch a Dashboard by ID or slug."""
        r = await self._fetchrow(
            tenant_id,
            "SELECT * FROM idp_dashboards WHERE tenant_id = $1 "
            "AND (dashboard_id = $2 OR slug = $2)",
            tenant_id,
            dashboard_id,
        )
        return self._row_to_dash(r) if r else None

    async def delete_dashboard(self, dashboard_id: str, *, tenant_id: str) -> bool:
        """Delete a Dashboard by ID."""
        res = await self._exec(
            tenant_id,
            "DELETE FROM idp_dashboards WHERE tenant_id = $1 AND dashboard_id = $2",
            tenant_id,
            dashboard_id,
        )
        return not res.endswith(" 0")

    async def upsert_integration(self, rec: IntegrationRecord) -> IntegrationRecord:
        """Insert or update an Ocean Integration."""
        now = _now_dt()
        rec.updated_at = now.isoformat()
        await self._exec(
            rec.tenant_id,
            """
            INSERT INTO idp_integrations (
                integration_id, tenant_id, kind, title, status, target_blueprint_id,
                mapping_yaml, sample_payload_json, entities_synced, last_sync_at,
                last_error, event_log_json, created_at, updated_at
            ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8::jsonb,$9,$10,$11,$12::jsonb,$13,$14)
            ON CONFLICT (integration_id) DO UPDATE SET
                status=EXCLUDED.status, mapping_yaml=EXCLUDED.mapping_yaml,
                sample_payload_json=EXCLUDED.sample_payload_json,
                entities_synced=EXCLUDED.entities_synced, last_sync_at=EXCLUDED.last_sync_at,
                last_error=EXCLUDED.last_error, event_log_json=EXCLUDED.event_log_json,
                updated_at=EXCLUDED.updated_at
            """,
            rec.integration_id,
            rec.tenant_id,
            rec.kind,
            rec.title,
            rec.status,
            rec.target_blueprint_id,
            rec.mapping_yaml,
            json.dumps(rec.sample_payload),
            int(rec.entities_synced),
            rec.last_sync_at,
            rec.last_error,
            json.dumps(rec.event_log[-30:]),
            now,
            now,
        )
        return rec

    @staticmethod
    def _row_to_int(r: dict[str, Any]) -> IntegrationRecord:
        return IntegrationRecord(
            integration_id=str(r["integration_id"]),
            tenant_id=str(r["tenant_id"]),
            kind=str(r["kind"]),
            title=str(r["title"]),
            status=str(r.get("status", "connected")),
            target_blueprint_id=str(r.get("target_blueprint_id", "service")),
            mapping_yaml=str(r.get("mapping_yaml", "")),
            sample_payload=_loads_json(r.get("sample_payload_json"), {}),
            entities_synced=int(r.get("entities_synced", 0)),
            last_sync_at=r.get("last_sync_at"),
            last_error=str(r.get("last_error", "")),
            event_log=_loads_json(r.get("event_log_json"), []),
            created_at=_to_iso(r.get("created_at")),
            updated_at=_to_iso(r.get("updated_at")),
        )

    async def list_integrations(self, *, tenant_id: str) -> list[IntegrationRecord]:
        """List Integrations."""
        rows = await self._fetch(
            tenant_id,
            "SELECT * FROM idp_integrations WHERE tenant_id = $1 ORDER BY title ASC",
            tenant_id,
        )
        return [self._row_to_int(r) for r in rows]

    async def get_integration(
        self, integration_id: str, *, tenant_id: str
    ) -> IntegrationRecord | None:
        """Fetch an Integration by ID."""
        r = await self._fetchrow(
            tenant_id,
            "SELECT * FROM idp_integrations WHERE tenant_id = $1 AND integration_id = $2",
            tenant_id,
            integration_id,
        )
        return self._row_to_int(r) if r else None

    async def list_tenant_ids(self) -> list[str]:
        """Return tenants initialized in this worker pod for RLS-safe background sweeps."""
        return sorted(self._seeded_tenants) if self._seeded_tenants else ["default"]


class PostgresContextGraphStore(_PostgresTenantMixin):
    """PostgreSQL + RLS implementation of ``ContextGraphStore`` protocol."""

    @staticmethod
    def _row_to_node(r: dict[str, Any]) -> GraphNode:
        raw_dt = r.get("updated_at")
        dt = (
            raw_dt
            if isinstance(raw_dt, datetime)
            else datetime.fromisoformat(str(raw_dt or _now_dt().isoformat()))
        )
        return GraphNode(
            node_id=str(r["node_id"]),
            tenant_id=str(r["tenant_id"]),
            node_type=NodeType(str(r["node_type"])),
            name=str(r["name"]),
            path=str(r.get("path", "")),
            summary=str(r.get("summary", "")),
            content_hash=str(r.get("content_hash", "")),
            metadata=_loads_json(r.get("metadata_json") or r.get("metadata"), {}),
            updated_at=dt if dt.tzinfo else dt.replace(tzinfo=UTC),
        )

    @staticmethod
    def _row_to_edge(r: dict[str, Any]) -> GraphEdge:
        return GraphEdge(
            edge_id=str(r["edge_id"]),
            tenant_id=str(r["tenant_id"]),
            source_id=str(r["source_id"]),
            target_id=str(r["target_id"]),
            edge_type=EdgeType(str(r["edge_type"])),
            weight=float(r.get("weight", 1.0)),
            metadata=_loads_json(r.get("metadata_json") or r.get("metadata"), {}),
        )

    async def upsert_nodes(self, nodes: Sequence[GraphNode]) -> int:
        """Upsert a batch of graph nodes under PostgreSQL RLS."""
        for n in nodes:
            await self._exec(
                n.tenant_id,
                """
                INSERT INTO context_graph_nodes (
                    node_id, tenant_id, node_type, name, path, summary,
                    content_hash, metadata_json, updated_at
                ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8::jsonb,$9)
                ON CONFLICT (node_id) DO UPDATE SET
                    name=EXCLUDED.name, path=EXCLUDED.path, summary=EXCLUDED.summary,
                    content_hash=EXCLUDED.content_hash, metadata_json=EXCLUDED.metadata_json,
                    updated_at=EXCLUDED.updated_at
                """,
                n.node_id,
                n.tenant_id,
                n.node_type.value,
                n.name,
                n.path,
                n.summary,
                n.content_hash,
                json.dumps(n.metadata),
                n.updated_at,
            )
        return len(nodes)

    async def upsert_edges(self, edges: Sequence[GraphEdge]) -> int:
        """Upsert a batch of graph edges under PostgreSQL RLS."""
        for e in edges:
            await self._exec(
                e.tenant_id,
                """
                INSERT INTO context_graph_edges (
                    edge_id, tenant_id, source_id, target_id, edge_type,
                    weight, metadata_json
                ) VALUES ($1,$2,$3,$4,$5,$6,$7::jsonb)
                ON CONFLICT (edge_id) DO UPDATE SET
                    weight=EXCLUDED.weight, metadata_json=EXCLUDED.metadata_json
                """,
                e.edge_id,
                e.tenant_id,
                e.source_id,
                e.target_id,
                e.edge_type.value,
                float(e.weight),
                json.dumps(e.metadata),
            )
        return len(edges)

    async def delete_nodes_by_path(self, tenant_id: str, path: str) -> int:
        """Delete all nodes bound to a given repository path."""
        res = await self._exec(
            tenant_id,
            "DELETE FROM context_graph_nodes WHERE tenant_id = $1 AND path = $2",
            tenant_id,
            path,
        )
        parts = res.split()
        return int(parts[-1]) if parts and parts[-1].isdigit() else 0

    async def find_nodes_by_path(self, tenant_id: str, path: str) -> list[GraphNode]:
        """Return all graph nodes associated with ``path``."""
        rows = await self._fetch(
            tenant_id,
            "SELECT * FROM context_graph_nodes WHERE tenant_id = $1 AND path = $2",
            tenant_id,
            path,
        )
        return [self._row_to_node(r) for r in rows]

    async def search_nodes(
        self,
        tenant_id: str,
        *,
        query: str = "",
        node_types: Sequence[NodeType] = (),
        paths: Sequence[str] = (),
        limit: int = 20,
    ) -> list[GraphNode]:
        """Rank and retrieve graph nodes matching query, types, or paths."""
        rows = await self._fetch(
            tenant_id,
            "SELECT * FROM context_graph_nodes WHERE tenant_id = $1 ORDER BY updated_at DESC",
            tenant_id,
        )
        nodes = [self._row_to_node(r) for r in rows]
        if node_types:
            allowed = set(node_types)
            nodes = [n for n in nodes if n.node_type in allowed]
        if paths:
            p_set = set(paths)
            nodes = [n for n in nodes if n.path in p_set]
        tokens = set(_TOKEN_RE.findall(query.lower()))
        if tokens:
            scored = [
                (len(tokens & set(_TOKEN_RE.findall(f"{n.name} {n.path} {n.summary}".lower()))), n)
                for n in nodes
            ]
            scored = [pair for pair in scored if pair[0] > 0]
            scored.sort(key=lambda pair: -pair[0])
            nodes = [pair[1] for pair in scored]
        return nodes[:limit]

    async def get_edges_for_nodes(self, tenant_id: str, node_ids: Sequence[str]) -> list[GraphEdge]:
        """Fetch outgoing and incoming edges attached to ``node_ids``."""
        if not node_ids:
            return []
        ids = list(node_ids)
        rows = await self._fetch(
            tenant_id,
            "SELECT * FROM context_graph_edges WHERE tenant_id = $1 "
            "AND (source_id = ANY($2::text[]) OR target_id = ANY($2::text[]))",
            tenant_id,
            ids,
        )
        return [self._row_to_edge(r) for r in rows]

    async def get_reverse_dependents(
        self, tenant_id: str, target_ids: Sequence[str]
    ) -> list[GraphNode]:
        """Return nodes pointing into any of ``target_ids``."""
        if not target_ids:
            return []
        rows = await self._fetch(
            tenant_id,
            "SELECT n.* FROM context_graph_nodes n "
            "JOIN context_graph_edges e ON e.source_id = n.node_id "
            "WHERE n.tenant_id = $1 AND e.target_id = ANY($2::text[])",
            tenant_id,
            list(target_ids),
        )
        return [self._row_to_node(r) for r in rows]

    async def stats(self, tenant_id: str) -> dict[str, Any]:
        """Return node and edge counts for observability."""
        nodes = await self._fetch(
            tenant_id,
            "SELECT node_type, COUNT(*) AS cnt FROM context_graph_nodes "
            "WHERE tenant_id = $1 GROUP BY node_type",
            tenant_id,
        )
        edges = await self._fetch(
            tenant_id,
            "SELECT edge_type, COUNT(*) AS cnt FROM context_graph_edges "
            "WHERE tenant_id = $1 GROUP BY edge_type",
            tenant_id,
        )
        return {
            "total_nodes": sum(int(r["cnt"]) for r in nodes),
            "total_edges": sum(int(r["cnt"]) for r in edges),
            "nodes_by_type": {str(r["node_type"]): int(r["cnt"]) for r in nodes},
            "edges_by_type": {str(r["edge_type"]): int(r["cnt"]) for r in edges},
        }


__all__ = ["PostgresContextGraphStore", "PostgresIDPStore"]
