"""Async PostgreSQL RLS-bound stores for Product Platform & Delivery domains (Wave 13).

Provides multi-pod PostgreSQL parity (binding ``app.current_tenant`` via
``PostgresDatabase.*_for_tenant``) for:
- ``PostgresProductPlatformStore`` (initiatives, memories, discovery, simulations,
  experiments, copilot sessions & messages)
- ``PostgresDeliveryStore`` (executable specs, ADRs, delivery board work items, outcomes)
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from product_value_system.persistence.delivery_store import (
    ProductADRRecord,
    ProductOutcomeRecord,
    ProductSpecRecord,
    WorkItemRecord,
)
from product_value_system.persistence.product_store import (
    CopilotMessageRecord,
    CopilotSessionRecord,
    DiscoveryArtifactRecord,
    InitiativeRecord,
    ProductExperimentRecord,
    ProductMemoryRecord,
    SimulationSessionRecord,
)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _now_dt() -> datetime:
    return datetime.now(UTC)


def _to_iso(val: Any) -> str:
    if isinstance(val, datetime):
        return val.isoformat()
    return str(val or _now_iso())


def _loads_json(raw: Any, default: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


class _PostgresTenantMixin:
    """Shared helper binding ``app.current_tenant`` on every PostgreSQL query."""

    def __init__(self, database: Any) -> None:
        self._db = database

    async def initialize(self) -> None:
        """No-op; schema is managed via Alembic migrations 009–013."""
        return None

    async def close(self) -> None:
        """No-op; shared ``PostgresDatabase`` pool is closed by lifespan."""
        return None

    async def _exec(self, tenant_id: str, sql: str, *args: Any) -> str:
        fn = getattr(self._db, "execute_for_tenant", None)
        if callable(fn):
            return str(await fn(tenant_id, sql, *args))
        return str(await self._db.execute(sql, *args))

    async def _fetch(self, tenant_id: str, sql: str, *args: Any) -> list[dict[str, Any]]:
        fn = getattr(self._db, "fetch_for_tenant", None)
        if callable(fn):
            rows: list[dict[str, Any]] = await fn(tenant_id, sql, *args)
            return rows
        fallback: list[dict[str, Any]] = await self._db.fetch(sql, *args)
        return fallback

    async def _fetchrow(self, tenant_id: str, sql: str, *args: Any) -> dict[str, Any] | None:
        fn = getattr(self._db, "fetchrow_for_tenant", None)
        if callable(fn):
            row: dict[str, Any] | None = await fn(tenant_id, sql, *args)
            return row
        fallback: dict[str, Any] | None = await self._db.fetchrow(sql, *args)
        return fallback


class PostgresProductPlatformStore(_PostgresTenantMixin):
    """Async PostgreSQL + RLS store matching ``SQLiteProductPlatformStore``."""

    @staticmethod
    def _row_to_initiative(row: dict[str, Any]) -> InitiativeRecord:
        return InitiativeRecord(
            initiative_id=str(row["initiative_id"]),
            tenant_id=str(row["tenant_id"]),
            product_name=str(row["product_name"]),
            title=str(row["title"]),
            problem_statement=str(row.get("problem_statement", "")),
            target_outcome=str(row.get("target_outcome", "")),
            stage=str(row.get("stage", "discovery")),
            owner_id=str(row.get("owner_id", "system")),
            repo_ids=_loads_json(row.get("repo_ids_json"), []),
            ost=_loads_json(row.get("ost_json"), {"nodes": [], "edges": []}),
            metadata=_loads_json(row.get("metadata_json"), {}),
            created_at=_to_iso(row.get("created_at")),
            updated_at=_to_iso(row.get("updated_at")),
        )

    @staticmethod
    def _row_to_memory(row: dict[str, Any]) -> ProductMemoryRecord:
        return ProductMemoryRecord(
            memory_id=str(row["memory_id"]),
            tenant_id=str(row["tenant_id"]),
            initiative_id=row.get("initiative_id"),
            scope=str(row.get("scope", "product")),
            category=str(row.get("category", "customer_insight")),
            content=str(row["content"]),
            provenance=str(row.get("provenance", "")),
            status=str(row.get("status", "pending_review")),
            confidence=float(row.get("confidence", 0.85)),
            checksum_sha256=str(row.get("checksum_sha256", "")),
            created_by=str(row.get("created_by", "system")),
            reviewed_by=row.get("reviewed_by"),
            created_at=_to_iso(row.get("created_at")),
            updated_at=_to_iso(row.get("updated_at")),
        )

    async def upsert_initiative(self, rec: InitiativeRecord) -> InitiativeRecord:
        """Insert or update a Product Initiative under PostgreSQL RLS."""
        now = _now_dt()
        rec.updated_at = now.isoformat()
        await self._exec(
            rec.tenant_id,
            """
            INSERT INTO initiatives (
                initiative_id, tenant_id, product_name, title, problem_statement,
                target_outcome, stage, owner_id, repo_ids_json, ost_json,
                metadata_json, created_at, updated_at
            ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9::jsonb,$10::jsonb,$11::jsonb,$12,$13)
            ON CONFLICT (initiative_id) DO UPDATE SET
                product_name=EXCLUDED.product_name, title=EXCLUDED.title,
                problem_statement=EXCLUDED.problem_statement,
                target_outcome=EXCLUDED.target_outcome, stage=EXCLUDED.stage,
                repo_ids_json=EXCLUDED.repo_ids_json, ost_json=EXCLUDED.ost_json,
                metadata_json=EXCLUDED.metadata_json, updated_at=EXCLUDED.updated_at
            """,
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
            now,
            now,
        )
        return rec

    async def get_initiative(
        self, initiative_id: str, *, tenant_id: str
    ) -> InitiativeRecord | None:
        """Fetch an Initiative by ID under PostgreSQL RLS."""
        row = await self._fetchrow(
            tenant_id,
            "SELECT * FROM initiatives WHERE initiative_id = $1 AND tenant_id = $2",
            initiative_id,
            tenant_id,
        )
        return self._row_to_initiative(row) if row else None

    async def list_initiatives(
        self, *, tenant_id: str, stage: str | None = None
    ) -> list[InitiativeRecord]:
        """List Initiatives for a tenant under PostgreSQL RLS."""
        if stage:
            rows = await self._fetch(
                tenant_id,
                "SELECT * FROM initiatives WHERE tenant_id = $1 AND stage = $2 "
                "ORDER BY updated_at DESC",
                tenant_id,
                stage,
            )
        else:
            rows = await self._fetch(
                tenant_id,
                "SELECT * FROM initiatives WHERE tenant_id = $1 ORDER BY updated_at DESC",
                tenant_id,
            )
        return [self._row_to_initiative(r) for r in rows]

    async def upsert_memory(self, rec: ProductMemoryRecord) -> ProductMemoryRecord:
        """Insert or update a SHA-256 checksummed Product Memory under RLS."""
        now = _now_dt()
        rec.updated_at = now.isoformat()
        rec.checksum_sha256 = rec.expected_checksum()
        await self._exec(
            rec.tenant_id,
            """
            INSERT INTO product_memories (
                memory_id, tenant_id, initiative_id, scope, category, content,
                provenance, status, confidence, checksum_sha256, created_by,
                reviewed_by, created_at, updated_at
            ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14)
            ON CONFLICT (memory_id) DO UPDATE SET
                content=EXCLUDED.content, status=EXCLUDED.status,
                confidence=EXCLUDED.confidence, checksum_sha256=EXCLUDED.checksum_sha256,
                reviewed_by=EXCLUDED.reviewed_by, updated_at=EXCLUDED.updated_at
            """,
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
            now,
            now,
        )
        return rec

    async def get_memory(self, memory_id: str, *, tenant_id: str) -> ProductMemoryRecord | None:
        """Fetch a Product Memory by ID under PostgreSQL RLS."""
        row = await self._fetchrow(
            tenant_id,
            "SELECT * FROM product_memories WHERE memory_id = $1 AND tenant_id = $2",
            memory_id,
            tenant_id,
        )
        return self._row_to_memory(row) if row else None

    async def list_memories(
        self,
        *,
        tenant_id: str,
        status: str | None = None,
        scope: str | None = None,
        initiative_id: str | None = None,
    ) -> list[ProductMemoryRecord]:
        """List Product Memories with optional status, scope, and initiative filters."""
        clauses = ["tenant_id = $1"]
        params: list[Any] = [tenant_id]
        if status:
            params.append(status)
            clauses.append(f"status = ${len(params)}")
        if scope:
            params.append(scope)
            clauses.append(f"scope = ${len(params)}")
        if initiative_id:
            params.append(initiative_id)
            clauses.append(f"initiative_id = ${len(params)}")
        sql = (
            f"SELECT * FROM product_memories WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC"
        )
        return [self._row_to_memory(r) for r in await self._fetch(tenant_id, sql, *params)]

    async def delete_memory(self, memory_id: str, *, tenant_id: str) -> bool:
        """Delete a Product Memory under PostgreSQL RLS."""
        res = await self._exec(
            tenant_id,
            "DELETE FROM product_memories WHERE memory_id = $1 AND tenant_id = $2",
            memory_id,
            tenant_id,
        )
        return not res.endswith(" 0")

    async def save_discovery_artifact(
        self, rec: DiscoveryArtifactRecord
    ) -> DiscoveryArtifactRecord:
        """Persist a synthesized Discovery artifact under RLS."""
        now = _now_dt()
        await self._exec(
            rec.tenant_id,
            """
            INSERT INTO discovery_artifacts (
                artifact_id, tenant_id, initiative_id, kind, title,
                raw_text, structured_json, created_by, created_at
            ) VALUES ($1,$2,$3,$4,$5,$6,$7::jsonb,$8,$9)
            ON CONFLICT (artifact_id) DO NOTHING
            """,
            rec.artifact_id,
            rec.tenant_id,
            rec.initiative_id,
            rec.kind,
            rec.title,
            rec.raw_text,
            json.dumps(rec.structured),
            rec.created_by,
            now,
        )
        return rec

    async def list_discovery_artifacts(
        self, *, tenant_id: str, initiative_id: str | None = None
    ) -> list[DiscoveryArtifactRecord]:
        """List Discovery artifacts for a tenant."""
        if initiative_id:
            rows = await self._fetch(
                tenant_id,
                "SELECT * FROM discovery_artifacts WHERE tenant_id = $1 AND initiative_id = $2 "
                "ORDER BY created_at DESC",
                tenant_id,
                initiative_id,
            )
        else:
            rows = await self._fetch(
                tenant_id,
                "SELECT * FROM discovery_artifacts WHERE tenant_id = $1 ORDER BY created_at DESC",
                tenant_id,
            )
        return [
            DiscoveryArtifactRecord(
                artifact_id=str(r["artifact_id"]),
                tenant_id=str(r["tenant_id"]),
                initiative_id=r.get("initiative_id"),
                kind=str(r.get("kind", "interview")),
                title=str(r["title"]),
                raw_text=str(r.get("raw_text", "")),
                structured=_loads_json(r.get("structured_json"), {}),
                created_by=str(r.get("created_by", "system")),
                created_at=_to_iso(r.get("created_at")),
            )
            for r in rows
        ]

    async def save_simulation(self, rec: SimulationSessionRecord) -> SimulationSessionRecord:
        """Persist a Digital Twin simulation session under RLS."""
        now = _now_dt()
        await self._exec(
            rec.tenant_id,
            """
            INSERT INTO simulation_sessions (
                session_id, tenant_id, initiative_id, scenario_id, scenario_name,
                prompt_context, persona_ids_json, transcript_json, feedback_json,
                realism_json, created_by, created_at
            ) VALUES ($1,$2,$3,$4,$5,$6,$7::jsonb,$8::jsonb,$9::jsonb,$10::jsonb,$11,$12)
            ON CONFLICT (session_id) DO NOTHING
            """,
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
            rec.created_by,
            now,
        )
        return rec

    async def list_simulations(
        self, *, tenant_id: str, initiative_id: str | None = None
    ) -> list[SimulationSessionRecord]:
        """List Digital Twin simulations for a tenant."""
        if initiative_id:
            rows = await self._fetch(
                tenant_id,
                "SELECT * FROM simulation_sessions WHERE tenant_id = $1 AND initiative_id = $2 "
                "ORDER BY created_at DESC",
                tenant_id,
                initiative_id,
            )
        else:
            rows = await self._fetch(
                tenant_id,
                "SELECT * FROM simulation_sessions WHERE tenant_id = $1 ORDER BY created_at DESC",
                tenant_id,
            )
        return [
            SimulationSessionRecord(
                session_id=str(r["session_id"]),
                tenant_id=str(r["tenant_id"]),
                initiative_id=r.get("initiative_id"),
                scenario_id=str(r["scenario_id"]),
                scenario_name=str(r["scenario_name"]),
                prompt_context=str(r.get("prompt_context", "")),
                persona_ids=_loads_json(r.get("persona_ids_json"), []),
                transcript=_loads_json(r.get("transcript_json"), []),
                feedback=_loads_json(r.get("feedback_json"), {}),
                realism=_loads_json(r.get("realism_json"), {}),
                created_by=str(r.get("created_by", "system")),
                created_at=_to_iso(r.get("created_at")),
            )
            for r in rows
        ]

    async def save_experiment(self, rec: ProductExperimentRecord) -> ProductExperimentRecord:
        """Persist an A/B Experiment design under RLS."""
        now = _now_dt()
        await self._exec(
            rec.tenant_id,
            """
            INSERT INTO product_experiments (
                experiment_id, tenant_id, initiative_id, name, hypothesis,
                design_json, power_result_json, status, created_by, created_at
            ) VALUES ($1,$2,$3,$4,$5,$6::jsonb,$7::jsonb,$8,$9,$10)
            ON CONFLICT (experiment_id) DO NOTHING
            """,
            rec.experiment_id,
            rec.tenant_id,
            rec.initiative_id,
            rec.name,
            rec.hypothesis,
            json.dumps(rec.design),
            json.dumps(rec.power_result),
            rec.status,
            rec.created_by,
            now,
        )
        return rec

    async def list_experiments(
        self, *, tenant_id: str, initiative_id: str | None = None
    ) -> list[ProductExperimentRecord]:
        """List saved A/B Experiments for a tenant."""
        if initiative_id:
            rows = await self._fetch(
                tenant_id,
                "SELECT * FROM product_experiments WHERE tenant_id = $1 AND initiative_id = $2 "
                "ORDER BY created_at DESC",
                tenant_id,
                initiative_id,
            )
        else:
            rows = await self._fetch(
                tenant_id,
                "SELECT * FROM product_experiments WHERE tenant_id = $1 ORDER BY created_at DESC",
                tenant_id,
            )
        return [
            ProductExperimentRecord(
                experiment_id=str(r["experiment_id"]),
                tenant_id=str(r["tenant_id"]),
                initiative_id=r.get("initiative_id"),
                name=str(r["name"]),
                hypothesis=str(r.get("hypothesis", "")),
                design=_loads_json(r.get("design_json"), {}),
                power_result=_loads_json(r.get("power_result_json"), {}),
                status=str(r.get("status", "draft")),
                created_by=str(r.get("created_by", "system")),
                created_at=_to_iso(r.get("created_at")),
            )
            for r in rows
        ]

    async def upsert_copilot_session(self, rec: CopilotSessionRecord) -> CopilotSessionRecord:
        """Create or update an AG-UI Co-Pilot session under RLS."""
        now = _now_dt()
        rec.updated_at = now.isoformat()
        await self._exec(
            rec.tenant_id,
            """
            INSERT INTO copilot_sessions (
                session_id, tenant_id, initiative_id, active_route, context_pills_json,
                title, created_by, created_at, updated_at
            ) VALUES ($1,$2,$3,$4,$5::jsonb,$6,$7,$8,$9)
            ON CONFLICT (session_id) DO UPDATE SET
                initiative_id=EXCLUDED.initiative_id, active_route=EXCLUDED.active_route,
                context_pills_json=EXCLUDED.context_pills_json, title=EXCLUDED.title,
                updated_at=EXCLUDED.updated_at
            """,
            rec.session_id,
            rec.tenant_id,
            rec.initiative_id,
            rec.active_route,
            json.dumps(rec.context_pills),
            rec.title,
            rec.created_by,
            now,
            now,
        )
        return rec

    async def get_copilot_session(
        self, session_id: str, *, tenant_id: str
    ) -> CopilotSessionRecord | None:
        """Fetch an AG-UI Co-Pilot session by ID."""
        r = await self._fetchrow(
            tenant_id,
            "SELECT * FROM copilot_sessions WHERE session_id = $1 AND tenant_id = $2",
            session_id,
            tenant_id,
        )
        if not r:
            return None
        return CopilotSessionRecord(
            session_id=str(r["session_id"]),
            tenant_id=str(r["tenant_id"]),
            initiative_id=r.get("initiative_id"),
            active_route=str(r.get("active_route", "/studio")),
            context_pills=_loads_json(r.get("context_pills_json"), []),
            title=str(r.get("title", "AI Product Copilot")),
            created_by=str(r.get("created_by", "system")),
            created_at=_to_iso(r.get("created_at")),
            updated_at=_to_iso(r.get("updated_at")),
        )

    async def append_copilot_message(self, rec: CopilotMessageRecord) -> CopilotMessageRecord:
        """Append a Co-Pilot conversation turn under RLS."""
        now = _now_dt()
        await self._exec(
            rec.tenant_id,
            """
            INSERT INTO copilot_messages (
                message_id, session_id, tenant_id, role, content,
                tool_calls_json, genui_cards_json, created_at
            ) VALUES ($1,$2,$3,$4,$5,$6::jsonb,$7::jsonb,$8)
            """,
            rec.message_id,
            rec.session_id,
            rec.tenant_id,
            rec.role,
            rec.content,
            json.dumps(rec.tool_calls),
            json.dumps(rec.genui_cards),
            now,
        )
        return rec

    async def list_copilot_messages(
        self, session_id: str, *, tenant_id: str
    ) -> list[CopilotMessageRecord]:
        """List chronological Co-Pilot messages for a session."""
        rows = await self._fetch(
            tenant_id,
            "SELECT * FROM copilot_messages WHERE session_id = $1 AND tenant_id = $2 "
            "ORDER BY created_at ASC",
            session_id,
            tenant_id,
        )
        return [
            CopilotMessageRecord(
                message_id=str(r["message_id"]),
                session_id=str(r["session_id"]),
                tenant_id=str(r["tenant_id"]),
                role=str(r["role"]),
                content=str(r["content"]),
                tool_calls=_loads_json(r.get("tool_calls_json"), []),
                genui_cards=_loads_json(r.get("genui_cards_json"), []),
                created_at=_to_iso(r.get("created_at")),
            )
            for r in rows
        ]


class PostgresDeliveryStore(_PostgresTenantMixin):
    """Async PostgreSQL + RLS store matching ``SQLiteDeliveryStore``."""

    @staticmethod
    def _row_to_spec(r: dict[str, Any]) -> ProductSpecRecord:
        return ProductSpecRecord(
            spec_id=str(r["spec_id"]),
            tenant_id=str(r["tenant_id"]),
            initiative_id=r.get("initiative_id"),
            title=str(r["title"]),
            problem_statement=str(r.get("problem_statement", "")),
            acceptance_criteria=_loads_json(r.get("acceptance_criteria_json"), []),
            ux_prototype_url=str(r.get("ux_prototype_url", "")),
            ux_states=_loads_json(r.get("ux_states_json"), []),
            completeness_score=float(r.get("completeness_score", 0.0)),
            validation_issues=_loads_json(r.get("validation_issues_json"), []),
            four_agent_review=_loads_json(r.get("four_agent_review_json"), {}),
            status=str(r.get("status", "draft")),
            created_by=str(r.get("created_by", "system")),
            created_at=_to_iso(r.get("created_at")),
            updated_at=_to_iso(r.get("updated_at")),
        )

    @staticmethod
    def _row_to_adr(r: dict[str, Any]) -> ProductADRRecord:
        return ProductADRRecord(
            adr_id=str(r["adr_id"]),
            tenant_id=str(r["tenant_id"]),
            initiative_id=r.get("initiative_id"),
            spec_id=r.get("spec_id"),
            title=str(r["title"]),
            status=str(r.get("status", "proposed")),
            context=str(r.get("context", "")),
            decision=str(r.get("decision", "")),
            consequences=_loads_json(r.get("consequences_json"), []),
            created_by=str(r.get("created_by", "system")),
            created_at=_to_iso(r.get("created_at")),
            updated_at=_to_iso(r.get("updated_at")),
        )

    @staticmethod
    def _row_to_work_item(r: dict[str, Any]) -> WorkItemRecord:
        return WorkItemRecord(
            item_id=str(r["item_id"]),
            tenant_id=str(r["tenant_id"]),
            initiative_id=r.get("initiative_id"),
            title=str(r["title"]),
            description=str(r.get("description", "")),
            column_name=str(r.get("column_name", "queued")),
            assignee_type=str(r.get("assignee_type", "human")),
            assignee_id=str(r.get("assignee_id", "")),
            spec_id=r.get("spec_id"),
            run_id=r.get("run_id"),
            external_ref=str(r.get("external_ref", "")),
            metadata=_loads_json(r.get("metadata_json"), {}),
            created_at=_to_iso(r.get("created_at")),
            updated_at=_to_iso(r.get("updated_at")),
        )

    @staticmethod
    def _row_to_outcome(r: dict[str, Any]) -> ProductOutcomeRecord:
        return ProductOutcomeRecord(
            outcome_id=str(r["outcome_id"]),
            tenant_id=str(r["tenant_id"]),
            initiative_id=r.get("initiative_id"),
            metric_name=str(r["metric_name"]),
            baseline_value=float(r.get("baseline_value", 0.0)),
            twin_predicted_delta_pct=float(r.get("twin_predicted_delta_pct", 0.0)),
            actual_value=float(r.get("actual_value", 0.0)),
            actual_delta_pct=float(r.get("actual_delta_pct", 0.0)),
            causal_lift_pct=float(r.get("causal_lift_pct", 0.0)),
            attribution_method=str(r.get("attribution_method", "did")),
            confidence_interval=_loads_json(r.get("confidence_interval_json"), []),
            ai_cost_usd=float(r.get("ai_cost_usd", 0.0)),
            estimated_value_usd=float(r.get("estimated_value_usd", 0.0)),
            roi_multiple=float(r.get("roi_multiple", 0.0)),
            calibration_note=str(r.get("calibration_note", "")),
            created_by=str(r.get("created_by", "system")),
            created_at=_to_iso(r.get("created_at")),
        )

    async def upsert_spec(self, rec: ProductSpecRecord) -> ProductSpecRecord:
        """Insert or update an Executable Spec under RLS."""
        now = _now_dt()
        rec.updated_at = now.isoformat()
        await self._exec(
            rec.tenant_id,
            """
            INSERT INTO product_specs (
                spec_id, tenant_id, initiative_id, title, problem_statement,
                acceptance_criteria_json, ux_prototype_url, ux_states_json,
                completeness_score, validation_issues_json, four_agent_review_json,
                status, created_by, created_at, updated_at
            ) VALUES (
                $1,$2,$3,$4,$5,$6::jsonb,$7,$8::jsonb,$9,$10::jsonb,
                $11::jsonb,$12,$13,$14,$15
            )
            ON CONFLICT (spec_id) DO UPDATE SET
                title=EXCLUDED.title, problem_statement=EXCLUDED.problem_statement,
                acceptance_criteria_json=EXCLUDED.acceptance_criteria_json,
                ux_prototype_url=EXCLUDED.ux_prototype_url,
                ux_states_json=EXCLUDED.ux_states_json,
                completeness_score=EXCLUDED.completeness_score,
                validation_issues_json=EXCLUDED.validation_issues_json,
                four_agent_review_json=EXCLUDED.four_agent_review_json,
                status=EXCLUDED.status, updated_at=EXCLUDED.updated_at
            """,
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
            now,
            now,
        )
        return rec

    async def get_spec(self, spec_id: str, *, tenant_id: str) -> ProductSpecRecord | None:
        """Fetch an Executable Spec by ID."""
        r = await self._fetchrow(
            tenant_id,
            "SELECT * FROM product_specs WHERE spec_id = $1 AND tenant_id = $2",
            spec_id,
            tenant_id,
        )
        return self._row_to_spec(r) if r else None

    async def list_specs(
        self, *, tenant_id: str, initiative_id: str | None = None
    ) -> list[ProductSpecRecord]:
        """List Executable Specs for a tenant."""
        if initiative_id:
            rows = await self._fetch(
                tenant_id,
                "SELECT * FROM product_specs WHERE tenant_id = $1 AND initiative_id = $2 "
                "ORDER BY updated_at DESC",
                tenant_id,
                initiative_id,
            )
        else:
            rows = await self._fetch(
                tenant_id,
                "SELECT * FROM product_specs WHERE tenant_id = $1 ORDER BY updated_at DESC",
                tenant_id,
            )
        return [self._row_to_spec(r) for r in rows]

    async def upsert_adr(self, rec: ProductADRRecord) -> ProductADRRecord:
        """Insert or update an Architecture Decision Record under RLS."""
        now = _now_dt()
        rec.updated_at = now.isoformat()
        await self._exec(
            rec.tenant_id,
            """
            INSERT INTO product_adrs (
                adr_id, tenant_id, initiative_id, spec_id, title, status,
                context, decision, consequences_json, created_by, created_at, updated_at
            ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9::jsonb,$10,$11,$12)
            ON CONFLICT (adr_id) DO UPDATE SET
                status=EXCLUDED.status, decision=EXCLUDED.decision,
                consequences_json=EXCLUDED.consequences_json, updated_at=EXCLUDED.updated_at
            """,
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
            now,
            now,
        )
        return rec

    async def get_adr(self, adr_id: str, *, tenant_id: str) -> ProductADRRecord | None:
        """Fetch an ADR by ID."""
        r = await self._fetchrow(
            tenant_id,
            "SELECT * FROM product_adrs WHERE adr_id = $1 AND tenant_id = $2",
            adr_id,
            tenant_id,
        )
        return self._row_to_adr(r) if r else None

    async def list_adrs(
        self,
        *,
        tenant_id: str,
        initiative_id: str | None = None,
        spec_id: str | None = None,
    ) -> list[ProductADRRecord]:
        """List ADRs for a tenant."""
        clauses = ["tenant_id = $1"]
        params: list[Any] = [tenant_id]
        if initiative_id:
            params.append(initiative_id)
            clauses.append(f"initiative_id = ${len(params)}")
        if spec_id:
            params.append(spec_id)
            clauses.append(f"spec_id = ${len(params)}")
        sql = f"SELECT * FROM product_adrs WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC"
        return [self._row_to_adr(r) for r in await self._fetch(tenant_id, sql, *params)]

    async def upsert_work_item(self, rec: WorkItemRecord) -> WorkItemRecord:
        """Insert or update a Delivery Board card under RLS."""
        now = _now_dt()
        rec.updated_at = now.isoformat()
        await self._exec(
            rec.tenant_id,
            """
            INSERT INTO work_items (
                item_id, tenant_id, initiative_id, title, description, column_name,
                assignee_type, assignee_id, spec_id, run_id, external_ref,
                metadata_json, created_at, updated_at
            ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12::jsonb,$13,$14)
            ON CONFLICT (item_id) DO UPDATE SET
                title=EXCLUDED.title, description=EXCLUDED.description,
                column_name=EXCLUDED.column_name, assignee_type=EXCLUDED.assignee_type,
                assignee_id=EXCLUDED.assignee_id, run_id=EXCLUDED.run_id,
                external_ref=EXCLUDED.external_ref, metadata_json=EXCLUDED.metadata_json,
                updated_at=EXCLUDED.updated_at
            """,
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
            now,
            now,
        )
        return rec

    async def get_work_item(self, item_id: str, *, tenant_id: str) -> WorkItemRecord | None:
        """Fetch a Delivery Board card by ID."""
        r = await self._fetchrow(
            tenant_id,
            "SELECT * FROM work_items WHERE item_id = $1 AND tenant_id = $2",
            item_id,
            tenant_id,
        )
        return self._row_to_work_item(r) if r else None

    async def list_work_items(
        self,
        *,
        tenant_id: str,
        initiative_id: str | None = None,
        column_name: str | None = None,
    ) -> list[WorkItemRecord]:
        """List Delivery Board cards for a tenant."""
        clauses = ["tenant_id = $1"]
        params: list[Any] = [tenant_id]
        if initiative_id:
            params.append(initiative_id)
            clauses.append(f"initiative_id = ${len(params)}")
        if column_name:
            params.append(column_name)
            clauses.append(f"column_name = ${len(params)}")
        sql = f"SELECT * FROM work_items WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC"
        return [self._row_to_work_item(r) for r in await self._fetch(tenant_id, sql, *params)]

    async def delete_work_item(self, item_id: str, *, tenant_id: str) -> bool:
        """Delete a Delivery Board card under RLS."""
        res = await self._exec(
            tenant_id,
            "DELETE FROM work_items WHERE item_id = $1 AND tenant_id = $2",
            item_id,
            tenant_id,
        )
        return not res.endswith(" 0")

    async def save_outcome(self, rec: ProductOutcomeRecord) -> ProductOutcomeRecord:
        """Persist a Post-Launch Causal Outcome under RLS."""
        now = _now_dt()
        await self._exec(
            rec.tenant_id,
            """
            INSERT INTO product_outcomes (
                outcome_id, tenant_id, initiative_id, metric_name, baseline_value,
                twin_predicted_delta_pct, actual_value, actual_delta_pct, causal_lift_pct,
                attribution_method, confidence_interval_json, ai_cost_usd,
                estimated_value_usd, roi_multiple, calibration_note, created_by, created_at
            ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11::jsonb,$12,$13,$14,$15,$16,$17)
            ON CONFLICT (outcome_id) DO NOTHING
            """,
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
            now,
        )
        return rec

    async def list_outcomes(
        self, *, tenant_id: str, initiative_id: str | None = None
    ) -> list[ProductOutcomeRecord]:
        """List Post-Launch Outcomes for a tenant."""
        if initiative_id:
            rows = await self._fetch(
                tenant_id,
                "SELECT * FROM product_outcomes WHERE tenant_id = $1 AND initiative_id = $2 "
                "ORDER BY created_at DESC",
                tenant_id,
                initiative_id,
            )
        else:
            rows = await self._fetch(
                tenant_id,
                "SELECT * FROM product_outcomes WHERE tenant_id = $1 ORDER BY created_at DESC",
                tenant_id,
            )
        return [self._row_to_outcome(r) for r in rows]


__all__ = ["PostgresDeliveryStore", "PostgresProductPlatformStore"]
