"""Agentic IDP Software Catalog, Blueprints, Scorecards, Campaigns & My Work Router (Wave 12).

Exposes:
- ``/api/v1/idp/seed``: Idempotent AI Software Factory workspace bootstrapper
- ``/api/v1/idp/spotlight``: Global categorized Spotlight Command Palette search
- ``/api/v1/idp/my-work``: Port-style Human-in-the-Loop "My Work" inbox & SLA alerts
- ``/api/v1/idp/blueprints/*``: Extensible Blueprint CRUD & Field-Level Permissions Simulator
- ``/api/v1/idp/entities/*``: Generic Catalog Entity CRUD, Mirror/Calc/Agg props & Relation Graph
- ``/api/v1/idp/scorecards/*``: Maturity Scorecards (Basic/Bronze/Silver/Gold) & Team Matrix
- ``/api/v1/idp/campaigns/*``: Time-bound Engineering Initiatives & Squad Leaderboards
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from product_value_system.api.auth import (
    ControlPlaneAuthenticator,
    DistributedRateLimiter,
    TenantContext,
)
from product_value_system.idp.evaluator import (
    enrich_entity,
    evaluate_campaign,
    evaluate_scorecard,
    matches_automation_condition,
    preview_scorecard_rules,
    simulate_blueprint_permissions,
)
from product_value_system.persistence.delivery_store import (
    WorkItemRecord,
    new_work_item_id,
)
from product_value_system.persistence.idp_models import (
    BlueprintRecord,
    CampaignRecord,
    CatalogEntityRecord,
    ScorecardRecord,
    new_idp_id,
    now_iso,
)
from product_value_system.persistence.run_store import DurableRunStore


class UpsertBlueprintRequest(BaseModel):
    """Payload to create or update an extensible Software Catalog Blueprint."""

    blueprint_id: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9_-]+$")
    title: str = Field(min_length=2, max_length=120)
    icon: str = Field(default="box", max_length=40)
    description: str = Field(default="", max_length=1000)
    schema_def: dict[str, Any] = Field(default_factory=dict, alias="schema")
    relations: dict[str, Any] = Field(default_factory=dict)
    mirror_properties: dict[str, Any] = Field(default_factory=dict)
    calculation_properties: dict[str, Any] = Field(default_factory=dict)
    aggregation_properties: dict[str, Any] = Field(default_factory=dict)
    permissions: dict[str, Any] = Field(default_factory=dict)

    model_config = {"populate_by_name": True}


class PatchBlueprintRequest(BaseModel):
    """Partial update payload for the visual Blueprint Schema & Computed Props Builder."""

    title: str | None = Field(default=None, min_length=2, max_length=120)
    icon: str | None = Field(default=None, max_length=40)
    description: str | None = Field(default=None, max_length=1000)
    schema_def: dict[str, Any] | None = Field(default=None, alias="schema")
    relations: dict[str, Any] | None = None
    mirror_properties: dict[str, Any] | None = None
    calculation_properties: dict[str, Any] | None = None
    aggregation_properties: dict[str, Any] | None = None
    permissions: dict[str, Any] | None = None

    model_config = {"populate_by_name": True}


class SimulateBlueprintPermRequest(BaseModel):
    """Payload for Blueprint RBAC & field-level sensitive property masking simulator."""

    role: str = Field(default="developer", min_length=2, max_length=64)
    operation: str = Field(default="read", pattern="^(read|write|delete)$")


class UpsertEntityRequest(BaseModel):
    """Payload to create or update a generic Software Catalog Entity."""

    blueprint_id: str = Field(min_length=2, max_length=64)
    identifier: str = Field(min_length=2, max_length=128, pattern=r"^[a-zA-Z0-9._-]+$")
    title: str = Field(min_length=2, max_length=200)
    team: str = Field(default="", max_length=128)
    properties: dict[str, Any] = Field(default_factory=dict)
    relations: dict[str, Any] = Field(default_factory=dict)
    docs_markdown: str = Field(default="", max_length=20000)
    ttl_expires_at: str | None = None


class PatchEntityRequest(BaseModel):
    """Partial update payload for a Software Catalog Entity."""

    title: str | None = None
    team: str | None = None
    properties: dict[str, Any] | None = None
    relations: dict[str, Any] | None = None
    docs_markdown: str | None = None
    ttl_expires_at: str | None = None


class CreateScorecardRequest(BaseModel):
    """Payload to define a Maturity Scorecard attached to a Blueprint."""

    scorecard_id: str = Field(default="", max_length=64)
    blueprint_id: str = Field(min_length=2, max_length=64)
    title: str = Field(min_length=2, max_length=160)
    description: str = Field(default="", max_length=1000)
    levels: list[dict[str, Any]] = Field(default_factory=list)
    rules: list[dict[str, Any]] = Field(default_factory=list)


class ScorecardPreviewRequest(BaseModel):
    """Dry-run payload for live Scorecard Rules Studio evaluation before persisting."""

    scorecard_id: str | None = None
    blueprint_id: str = Field(min_length=2, max_length=64)
    title: str = Field(default="Draft Scorecard Preview", max_length=160)
    levels: list[dict[str, Any]] = Field(default_factory=list)
    rules: list[dict[str, Any]] = Field(default_factory=list)


class PatchScorecardRequest(BaseModel):
    """Partial update payload to add, edit, reorder, or remove Scorecard rules."""

    title: str | None = Field(default=None, min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=1000)
    levels: list[dict[str, Any]] | None = None
    rules: list[dict[str, Any]] | None = None


class CreateCampaignRequest(BaseModel):
    """Payload to create a time-bound Engineering Standards Campaign."""

    campaign_id: str = Field(default="", max_length=64)
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(default="", max_length=1000)
    blueprint_id: str = Field(min_length=2, max_length=64)
    scorecard_id: str = Field(min_length=2, max_length=64)
    target_level: str = Field(default="Gold", max_length=64)
    due_date: str = Field(default="", max_length=32)
    owner_team: str = Field(default="platform", max_length=128)


def _mask_sensitive_props(
    entity_dict: dict[str, Any], blueprint: BlueprintRecord | None, role: str
) -> dict[str, Any]:
    if blueprint is None:
        return entity_dict
    hidden_map = blueprint.permissions.get("hidden_properties_by_role", {})
    hidden = hidden_map.get(role, []) if isinstance(hidden_map, dict) else []
    if not hidden:
        return entity_dict
    masked = dict(entity_dict.get("properties", {}))
    for prop in hidden:
        if prop in masked:
            masked[prop] = "•••••••• (redacted by blueprint RBAC)"
    entity_dict["properties"] = masked
    return entity_dict


def _build_entity_relation_graph(
    entity: CatalogEntityRecord,
    blueprint: BlueprintRecord | None,
    all_entities: list[CatalogEntityRecord],
) -> dict[str, Any]:
    nodes: dict[str, dict[str, Any]] = {
        entity.entity_id: {
            "id": entity.entity_id,
            "blueprint_id": entity.blueprint_id,
            "identifier": entity.identifier,
            "title": entity.title,
            "team": entity.team,
            "is_root": True,
        }
    }
    edges: list[dict[str, Any]] = []
    by_bp_id = {(e.blueprint_id, e.identifier): e for e in all_entities}

    # Outbound relations
    rel_defs = blueprint.relations if blueprint else {}
    for rel_name, target_val in entity.relations.items():
        target_bp = str(rel_defs.get(rel_name, {}).get("target", ""))
        refs = target_val if isinstance(target_val, list) else ([target_val] if target_val else [])
        for ref in refs:
            target_ent = by_bp_id.get((target_bp, str(ref)))
            if target_ent is None:
                continue
            nodes[target_ent.entity_id] = {
                "id": target_ent.entity_id,
                "blueprint_id": target_ent.blueprint_id,
                "identifier": target_ent.identifier,
                "title": target_ent.title,
                "team": target_ent.team,
                "is_root": False,
            }
            edges.append(
                {
                    "id": f"{entity.entity_id}->{rel_name}->{target_ent.entity_id}",
                    "source": entity.entity_id,
                    "target": target_ent.entity_id,
                    "label": rel_name,
                }
            )

    # Inbound relations (other entities pointing to this entity)
    for other in all_entities:
        if other.entity_id == entity.entity_id:
            continue
        for rel_name, target_val in other.relations.items():
            refs = target_val if isinstance(target_val, list) else [target_val]
            if entity.identifier in refs:
                nodes[other.entity_id] = {
                    "id": other.entity_id,
                    "blueprint_id": other.blueprint_id,
                    "identifier": other.identifier,
                    "title": other.title,
                    "team": other.team,
                    "is_root": False,
                }
                edges.append(
                    {
                        "id": f"{other.entity_id}->{rel_name}->{entity.entity_id}",
                        "source": other.entity_id,
                        "target": entity.entity_id,
                        "label": rel_name,
                    }
                )

    return {"nodes": list(nodes.values()), "edges": edges}


def _register_spotlight_and_my_work(
    router: APIRouter,
    *,
    idp_store: Any,
    run_store: DurableRunStore | None,
    product_store: Any | None,
    delivery_store: Any | None,
    require_fn: Any,
) -> None:
    @router.post("/seed")
    async def seed_idp_workspace(request: Request, response: Response) -> dict[str, Any]:
        """Idempotently populate default Blueprints, Entities, Scorecards & Actions."""
        ctx = await require_fn(request, response, "runs:write")
        seeded = await idp_store.ensure_seeded(ctx.tenant_id)
        bps = await idp_store.list_blueprints(tenant_id=ctx.tenant_id)
        ents = await idp_store.list_entities(tenant_id=ctx.tenant_id)
        return {"seeded": seeded, "blueprints": len(bps), "entities": len(ents)}

    @router.get("/spotlight")
    async def spotlight_search(
        request: Request,
        response: Response,
        q: str = Query(default="", max_length=120),
    ) -> dict[str, Any]:
        """Global categorized Spotlight Search across Catalog, Actions, Scorecards & Docs."""
        ctx = await require_fn(request, response, "agents:read")
        await idp_store.ensure_seeded(ctx.tenant_id)
        needle = q.strip().lower()

        def _match(*fields: str) -> bool:
            if not needle:
                return True
            return any(needle in (f or "").lower() for f in fields)

        entities = [
            {
                "id": e.entity_id,
                "title": e.title,
                "subtitle": f"{e.blueprint_id} · {e.team or 'unassigned'}",
                "route": f"/software-catalog/{e.blueprint_id}/{e.identifier}",
                "category": "Entities",
            }
            for e in await idp_store.list_entities(tenant_id=ctx.tenant_id)
            if _match(e.title, e.identifier, e.blueprint_id, e.team)
        ][:12]
        blueprints = [
            {
                "id": b.blueprint_id,
                "title": b.title,
                "subtitle": b.description[:70],
                "route": "/blueprints",
                "category": "Blueprints",
            }
            for b in await idp_store.list_blueprints(tenant_id=ctx.tenant_id)
            if _match(b.title, b.blueprint_id, b.description)
        ][:8]
        actions = [
            {
                "id": a.action_id,
                "title": a.title,
                "subtitle": f"{a.category} ({a.operation})",
                "route": "/self-service",
                "category": "Self-Service Actions",
            }
            for a in await idp_store.list_actions(tenant_id=ctx.tenant_id)
            if _match(a.title, a.identifier, a.category, a.description)
        ][:8]
        scorecards = [
            {
                "id": s.scorecard_id,
                "title": s.title,
                "subtitle": f"Blueprint: {s.blueprint_id}",
                "route": "/scorecards",
                "category": "Scorecards",
            }
            for s in await idp_store.list_scorecards(tenant_id=ctx.tenant_id)
            if _match(s.title, s.scorecard_id, s.blueprint_id)
        ][:6]

        extra: list[dict[str, Any]] = []
        if product_store is not None:
            for init in await product_store.list_initiatives(tenant_id=ctx.tenant_id):
                if _match(init.title, init.product_name):
                    extra.append(
                        {
                            "id": init.initiative_id,
                            "title": init.title,
                            "subtitle": f"Product Initiative · {init.stage}",
                            "route": "/studio",
                            "category": "Product & Specs",
                        }
                    )
        if delivery_store is not None:
            for sp in await delivery_store.list_specs(tenant_id=ctx.tenant_id):
                if _match(sp.title, sp.spec_id):
                    extra.append(
                        {
                            "id": sp.spec_id,
                            "title": sp.title,
                            "subtitle": f"Spec ({sp.completeness_score}/100)",
                            "route": "/specs",
                            "category": "Product & Specs",
                        }
                    )

        groups = {
            "Entities": entities,
            "Self-Service Actions": actions,
            "Blueprints": blueprints,
            "Scorecards": scorecards,
            "Product & Specs": extra[:8],
        }
        total = sum(len(v) for v in groups.values())
        return {"query": q, "total": total, "groups": groups}

    @router.get("/my-work")
    async def get_my_work_inbox(request: Request, response: Response) -> dict[str, Any]:
        """Return Port-style 'My Work' inbox: waiting on human, shipped autonomously, SLA alerts."""
        ctx = await require_fn(request, response, "agents:read")
        await idp_store.ensure_seeded(ctx.tenant_id)

        waiting_for_me: list[dict[str, Any]] = []
        shipped_without_me: list[dict[str, Any]] = []
        sla_alerts: list[dict[str, Any]] = []

        # 1. Pending Self-Service Action approvals
        action_runs = await idp_store.list_action_runs(tenant_id=ctx.tenant_id, limit=30)
        for ar in action_runs:
            if ar.status == "pending_approval":
                waiting_for_me.append(
                    {
                        "id": ar.action_run_id,
                        "kind": "action_approval",
                        "title": ar.action_title or ar.action_id,
                        "why_needs_human": (
                            f"Self-service action triggered by {ar.triggered_by} requires "
                            "explicit approval before execution."
                        ),
                        "route": "/self-service",
                        "created_at": ar.created_at,
                    }
                )
            elif ar.status == "succeeded":
                shipped_without_me.append(
                    {
                        "id": ar.action_run_id,
                        "kind": "self_service_action",
                        "title": ar.action_title or ar.action_id,
                        "summary": (
                            f"Completed automatically for {ar.entity_identifier or 'catalog'}"
                        ),
                        "route": "/self-service",
                        "timestamp": ar.updated_at,
                    }
                )

        # 2. Pending Value Stream HITL runs & recently completed runs
        if run_store is not None:
            runs = await run_store.list_runs(tenant_id=ctx.tenant_id, limit=25)
            for run in runs:
                if run.status == "waiting_approval":
                    waiting_for_me.append(
                        {
                            "id": run.run_id,
                            "kind": "hitl_run_approval",
                            "title": str(run.problem_payload.get("title") or run.problem_id),
                            "why_needs_human": (
                                "Tiered HITL Quorum required before creating Draft PR or merging."
                            ),
                            "route": f"/runs/{run.run_id}",
                            "created_at": run.created_at.isoformat(),
                        }
                    )
                elif run.status == "completed":
                    shipped_without_me.append(
                        {
                            "id": run.run_id,
                            "kind": "autonomous_run",
                            "title": str(run.problem_payload.get("title") or run.problem_id),
                            "summary": "Value Stream run completed autonomously",
                            "route": f"/runs/{run.run_id}",
                            "timestamp": run.updated_at.isoformat(),
                        }
                    )

        # 3. Expired ephemeral TTLs & failing Gold rules
        entities = await idp_store.list_entities(tenant_id=ctx.tenant_id)
        now = datetime.now(UTC)
        expired_ttls = 0
        for ent in entities:
            if ent.ttl_expires_at:
                try:
                    if datetime.fromisoformat(ent.ttl_expires_at.replace("Z", "+00:00")) < now:
                        expired_ttls += 1
                        sla_alerts.append(
                            {
                                "id": ent.entity_id,
                                "severity": "high",
                                "title": f"Expired Ephemeral TTL: {ent.title}",
                                "detail": (
                                    f"Environment '{ent.identifier}' exceeded TTL "
                                    f"({ent.ttl_expires_at[:16]}). Trigger cleanup automation."
                                ),
                                "route": f"/software-catalog/{ent.blueprint_id}/{ent.identifier}",
                            }
                        )
                except ValueError:
                    pass

        campaigns = await idp_store.list_campaigns(tenant_id=ctx.tenant_id)
        integrations = await idp_store.list_integrations(tenant_id=ctx.tenant_id)
        return {
            "counts": {
                "waiting_for_me": len(waiting_for_me),
                "shipped_without_me": len(shipped_without_me),
                "expired_ttls": expired_ttls,
                "catalog_services": sum(1 for e in entities if e.blueprint_id == "service"),
                "pending_approvals": len(waiting_for_me),
                "active_campaigns": sum(1 for c in campaigns if c.status == "active"),
                "connected_integrations": sum(1 for i in integrations if i.status == "connected"),
            },
            "waiting_for_me": waiting_for_me[:15],
            "shipped_without_me": shipped_without_me[:12],
            "sla_alerts": sla_alerts[:10],
        }


async def _dispatch_entity_automations(
    *,
    idp_store: Any,
    delivery_store: Any | None,
    entity: CatalogEntityRecord,
    trigger_type: str,
    tenant_id: str,
) -> list[dict[str, Any]]:
    """Evaluate enabled reactive automations on entity mutation and run matching actions."""
    automations = await idp_store.list_automations(tenant_id=tenant_id)
    triggered: list[dict[str, Any]] = []
    for auto in automations:
        if not auto.enabled or auto.trigger_type != trigger_type:
            continue
        if auto.trigger_blueprint_id and auto.trigger_blueprint_id != entity.blueprint_id:
            continue
        if not matches_automation_condition(entity, auto.condition):
            continue
        created_item_id: str | None = None
        if (
            auto.action_config.get("operation") == "create_board_item"
            and delivery_store is not None
        ):
            col = str(auto.action_config.get("column_name", "queued"))
            card = await delivery_store.upsert_work_item(
                WorkItemRecord(
                    item_id=new_work_item_id(),
                    tenant_id=tenant_id,
                    title=f"[Automation] {auto.title}: {entity.title}",
                    description=(
                        f"Triggered automatically by '{auto.automation_id}' on "
                        f"{entity.blueprint_id}/{entity.identifier}."
                    ),
                    column_name=col,
                    assignee_type="human",
                    assignee_id=entity.team,
                    metadata={
                        "source": "idp_automation",
                        "automation_id": auto.automation_id,
                        "entity_identifier": entity.identifier,
                    },
                )
            )
            created_item_id = card.item_id
        auto.run_count += 1
        auto.last_triggered_at = now_iso()
        await idp_store.upsert_automation(auto)
        triggered.append(
            {
                "automation_id": auto.automation_id,
                "title": auto.title,
                "operation": str(auto.action_config.get("operation", "notify_event")),
                "created_board_item_id": created_item_id,
            }
        )
    return triggered


def _register_blueprints_and_entities(
    router: APIRouter,
    *,
    idp_store: Any,
    delivery_store: Any | None,
    idp_event_bus: Any | None,
    require_fn: Any,
) -> None:
    @router.get("/blueprints")
    async def list_blueprints(request: Request, response: Response) -> dict[str, Any]:
        """List all Software Catalog Blueprints with live entity counts."""
        ctx = await require_fn(request, response, "agents:read")
        await idp_store.ensure_seeded(ctx.tenant_id)
        bps = await idp_store.list_blueprints(tenant_id=ctx.tenant_id)
        ents = await idp_store.list_entities(tenant_id=ctx.tenant_id)
        counts: dict[str, int] = {}
        for e in ents:
            counts[e.blueprint_id] = counts.get(e.blueprint_id, 0) + 1
        return {
            "count": len(bps),
            "blueprints": [
                {**b.to_dict(), "entity_count": counts.get(b.blueprint_id, 0)} for b in bps
            ],
        }

    @router.post("/blueprints", status_code=201)
    async def upsert_blueprint(
        body: UpsertBlueprintRequest, request: Request, response: Response
    ) -> dict[str, Any]:
        """Create or update an extensible Software Catalog Blueprint."""
        ctx = await require_fn(request, response, "runs:write")
        rec = await idp_store.upsert_blueprint(
            BlueprintRecord(
                blueprint_id=body.blueprint_id.strip().lower(),
                tenant_id=ctx.tenant_id,
                title=body.title.strip(),
                icon=body.icon.strip() or "box",
                description=body.description.strip(),
                schema=body.schema_def,
                relations=body.relations,
                mirror_properties=body.mirror_properties,
                calculation_properties=body.calculation_properties,
                aggregation_properties=body.aggregation_properties,
                permissions=body.permissions,
            )
        )
        return dict(rec.to_dict())

    @router.patch("/blueprints/{blueprint_id}")
    async def patch_blueprint(
        blueprint_id: str,
        body: PatchBlueprintRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Update Blueprint properties, relations, computed props, or RBAC rules."""
        ctx = await require_fn(request, response, "runs:write")
        await idp_store.ensure_seeded(ctx.tenant_id)
        bp = await idp_store.get_blueprint(blueprint_id, tenant_id=ctx.tenant_id)
        if bp is None:
            raise HTTPException(status_code=404, detail="Blueprint not found")
        if body.title is not None:
            bp.title = body.title.strip()
        if body.icon is not None:
            bp.icon = body.icon.strip() or bp.icon
        if body.description is not None:
            bp.description = body.description.strip()
        if body.schema_def is not None:
            bp.schema = body.schema_def
        if body.relations is not None:
            bp.relations = body.relations
        if body.mirror_properties is not None:
            bp.mirror_properties = body.mirror_properties
        if body.calculation_properties is not None:
            bp.calculation_properties = body.calculation_properties
        if body.aggregation_properties is not None:
            bp.aggregation_properties = body.aggregation_properties
        if body.permissions is not None:
            bp.permissions = body.permissions
        saved = await idp_store.upsert_blueprint(bp)
        return dict(saved.to_dict())

    @router.delete("/blueprints/{blueprint_id}")
    async def delete_blueprint(
        blueprint_id: str, request: Request, response: Response
    ) -> dict[str, Any]:
        """Delete a custom Blueprint from the tenant catalog."""
        ctx = await require_fn(request, response, "runs:write")
        deleted = await idp_store.delete_blueprint(blueprint_id, tenant_id=ctx.tenant_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Blueprint not found")
        return {"deleted": True, "blueprint_id": blueprint_id}

    @router.post("/blueprints/{blueprint_id}/simulate-permissions")
    async def simulate_permissions(
        blueprint_id: str,
        body: SimulateBlueprintPermRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Simulate Blueprint RBAC & field-level sensitive property visibility for a role."""
        ctx = await require_fn(request, response, "agents:read")
        await idp_store.ensure_seeded(ctx.tenant_id)
        bp = await idp_store.get_blueprint(blueprint_id, tenant_id=ctx.tenant_id)
        if bp is None:
            raise HTTPException(status_code=404, detail="Blueprint not found")
        return simulate_blueprint_permissions(bp, role=body.role, operation=body.operation)

    @router.get("/entities")
    async def list_entities(
        request: Request,
        response: Response,
        blueprint_id: str | None = Query(default=None),
        team: str | None = Query(default=None),
        q: str | None = Query(default=None),
    ) -> dict[str, Any]:
        """List Software Catalog Entities enriched with Mirror, Calculation & Aggregation props."""
        ctx = await require_fn(request, response, "agents:read")
        await idp_store.ensure_seeded(ctx.tenant_id)
        all_ents = await idp_store.list_entities(tenant_id=ctx.tenant_id)
        bps = {b.blueprint_id: b for b in await idp_store.list_blueprints(tenant_id=ctx.tenant_id)}
        filtered = [
            e
            for e in all_ents
            if (not blueprint_id or e.blueprint_id == blueprint_id)
            and (not team or e.team == team)
            and (
                not q
                or q.lower() in e.title.lower()
                or q.lower() in e.identifier.lower()
                or q.lower() in e.team.lower()
            )
        ]
        enriched = [
            _mask_sensitive_props(
                enrich_entity(e, bps.get(e.blueprint_id), all_ents),
                bps.get(e.blueprint_id),
                ctx.role,
            )
            for e in filtered
        ]
        return {"count": len(enriched), "entities": enriched}

    @router.post("/entities", status_code=201)
    async def upsert_entity(
        body: UpsertEntityRequest, request: Request, response: Response
    ) -> dict[str, Any]:
        """Create or update a Software Catalog Entity."""
        ctx = await require_fn(request, response, "runs:write")
        await idp_store.ensure_seeded(ctx.tenant_id)
        bp = await idp_store.get_blueprint(body.blueprint_id, tenant_id=ctx.tenant_id)
        if bp is None:
            raise HTTPException(
                status_code=404, detail=f"Blueprint '{body.blueprint_id}' not found"
            )
        existing = await idp_store.get_entity(
            body.blueprint_id, body.identifier.strip(), tenant_id=ctx.tenant_id
        )
        rec = await idp_store.upsert_entity(
            CatalogEntityRecord(
                entity_id=f"{ctx.tenant_id}:{body.blueprint_id}:{body.identifier}",
                tenant_id=ctx.tenant_id,
                blueprint_id=body.blueprint_id,
                identifier=body.identifier.strip(),
                title=body.title.strip(),
                team=body.team.strip(),
                properties=body.properties,
                relations=body.relations,
                docs_markdown=body.docs_markdown,
                ttl_expires_at=body.ttl_expires_at,
                created_by=ctx.user_id,
            )
        )
        fired = await _dispatch_entity_automations(
            idp_store=idp_store,
            delivery_store=delivery_store,
            entity=rec,
            trigger_type="entity_updated" if existing is not None else "entity_created",
            tenant_id=ctx.tenant_id,
        )
        if idp_event_bus is not None:
            idp_event_bus.publish(
                ctx.tenant_id,
                "entity.upserted",
                {
                    "blueprint_id": rec.blueprint_id,
                    "identifier": rec.identifier,
                    "title": rec.title,
                    "triggered_automations": len(fired),
                },
            )
        all_ents = await idp_store.list_entities(tenant_id=ctx.tenant_id)
        enriched = enrich_entity(rec, bp, all_ents)
        if fired:
            enriched["triggered_automations"] = fired
        return enriched

    @router.get("/entities/{blueprint_id}/{identifier}")
    async def get_entity_detail(
        blueprint_id: str, identifier: str, request: Request, response: Response
    ) -> dict[str, Any]:
        """Fetch full Entity Detail view: computed props, Relation Graph, Scorecards & Actions."""
        ctx = await require_fn(request, response, "agents:read")
        await idp_store.ensure_seeded(ctx.tenant_id)
        ent = await idp_store.get_entity(blueprint_id, identifier, tenant_id=ctx.tenant_id)
        if ent is None:
            raise HTTPException(status_code=404, detail="Entity not found")
        bp = await idp_store.get_blueprint(blueprint_id, tenant_id=ctx.tenant_id)
        all_ents = await idp_store.list_entities(tenant_id=ctx.tenant_id)
        enriched = _mask_sensitive_props(enrich_entity(ent, bp, all_ents), bp, ctx.role)
        graph = _build_entity_relation_graph(ent, bp, all_ents)

        scorecards = await idp_store.list_scorecards(
            tenant_id=ctx.tenant_id, blueprint_id=blueprint_id
        )
        sc_results = []
        for sc in scorecards:
            ev = evaluate_scorecard(sc, [ent])
            sc_results.append(
                {
                    "scorecard_id": sc.scorecard_id,
                    "title": sc.title,
                    "result": ev["entities"][0] if ev["entities"] else None,
                }
            )
        actions = [
            a.to_dict()
            for a in await idp_store.list_actions(
                tenant_id=ctx.tenant_id, blueprint_id=blueprint_id
            )
        ]
        runs = [
            r.to_dict()
            for r in await idp_store.list_action_runs(tenant_id=ctx.tenant_id, limit=25)
            if r.entity_identifier == identifier
        ]
        return {
            "entity": enriched,
            "blueprint": bp.to_dict() if bp else None,
            "relation_graph": graph,
            "scorecards": sc_results,
            "actions": actions,
            "action_runs": runs,
        }

    @router.patch("/entities/{blueprint_id}/{identifier}")
    async def patch_entity(
        blueprint_id: str,
        identifier: str,
        body: PatchEntityRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Partially update an existing Catalog Entity (properties, relations, Markdown docs)."""
        ctx = await require_fn(request, response, "runs:write")
        await idp_store.ensure_seeded(ctx.tenant_id)
        ent = await idp_store.get_entity(blueprint_id, identifier, tenant_id=ctx.tenant_id)
        if ent is None:
            raise HTTPException(status_code=404, detail="Entity not found")
        if body.title is not None:
            ent.title = body.title.strip()
        if body.team is not None:
            ent.team = body.team.strip()
        if body.properties is not None:
            ent.properties = {**ent.properties, **body.properties}
        if body.relations is not None:
            ent.relations = {**ent.relations, **body.relations}
        if body.docs_markdown is not None:
            ent.docs_markdown = body.docs_markdown
        if body.ttl_expires_at is not None:
            ent.ttl_expires_at = body.ttl_expires_at
        saved = await idp_store.upsert_entity(ent)
        fired = await _dispatch_entity_automations(
            idp_store=idp_store,
            delivery_store=delivery_store,
            entity=saved,
            trigger_type="entity_updated",
            tenant_id=ctx.tenant_id,
        )
        if idp_event_bus is not None:
            idp_event_bus.publish(
                ctx.tenant_id,
                "entity.upserted",
                {
                    "blueprint_id": saved.blueprint_id,
                    "identifier": saved.identifier,
                    "title": saved.title,
                    "triggered_automations": len(fired),
                },
            )
        bp = await idp_store.get_blueprint(blueprint_id, tenant_id=ctx.tenant_id)
        all_ents = await idp_store.list_entities(tenant_id=ctx.tenant_id)
        enriched = enrich_entity(saved, bp, all_ents)
        if fired:
            enriched["triggered_automations"] = fired
        return enriched

    @router.delete("/entities/{blueprint_id}/{identifier}")
    async def delete_entity(
        blueprint_id: str, identifier: str, request: Request, response: Response
    ) -> dict[str, Any]:
        """Delete a Software Catalog Entity."""
        ctx = await require_fn(request, response, "runs:write")
        deleted = await idp_store.delete_entity(blueprint_id, identifier, tenant_id=ctx.tenant_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Entity not found")
        if idp_event_bus is not None:
            idp_event_bus.publish(
                ctx.tenant_id,
                "entity.deleted",
                {"blueprint_id": blueprint_id, "identifier": identifier},
            )
        return {"deleted": True, "blueprint_id": blueprint_id, "identifier": identifier}


def _register_scorecards_and_campaigns(
    router: APIRouter,
    *,
    idp_store: Any,
    require_fn: Any,
) -> None:
    @router.get("/scorecards")
    async def list_scorecards(
        request: Request,
        response: Response,
        blueprint_id: str | None = Query(default=None),
    ) -> dict[str, Any]:
        """List all Maturity Scorecards with live summary evaluation metrics."""
        ctx = await require_fn(request, response, "agents:read")
        await idp_store.ensure_seeded(ctx.tenant_id)
        scs = await idp_store.list_scorecards(tenant_id=ctx.tenant_id, blueprint_id=blueprint_id)
        ents = await idp_store.list_entities(tenant_id=ctx.tenant_id)
        evaluated = [evaluate_scorecard(sc, ents) for sc in scs]
        return {"count": len(evaluated), "scorecards": evaluated}

    @router.post("/scorecards", status_code=201)
    async def create_scorecard(
        body: CreateScorecardRequest, request: Request, response: Response
    ) -> dict[str, Any]:
        """Create or update a Maturity Scorecard with ordered levels and rules."""
        ctx = await require_fn(request, response, "runs:write")
        sc_id = body.scorecard_id.strip() or new_idp_id("sc")
        levels = body.levels or [
            {"name": "Basic", "color": "slate"},
            {"name": "Bronze", "color": "amber"},
            {"name": "Silver", "color": "sky"},
            {"name": "Gold", "color": "emerald"},
        ]
        rec = await idp_store.upsert_scorecard(
            ScorecardRecord(
                scorecard_id=sc_id,
                tenant_id=ctx.tenant_id,
                blueprint_id=body.blueprint_id.strip(),
                title=body.title.strip(),
                description=body.description.strip(),
                levels=levels,
                rules=body.rules,
            )
        )
        ents = await idp_store.list_entities(tenant_id=ctx.tenant_id)
        return evaluate_scorecard(rec, ents)

    @router.post("/scorecards/preview")
    async def preview_scorecard(
        body: ScorecardPreviewRequest, request: Request, response: Response
    ) -> dict[str, Any]:
        """Dry-run draft Scorecard rules against live entities without mutating storage."""
        ctx = await require_fn(request, response, "agents:read")
        await idp_store.ensure_seeded(ctx.tenant_id)
        existing = (
            await idp_store.get_scorecard(body.scorecard_id, tenant_id=ctx.tenant_id)
            if body.scorecard_id
            else None
        )
        ents = await idp_store.list_entities(tenant_id=ctx.tenant_id)
        return preview_scorecard_rules(
            blueprint_id=body.blueprint_id.strip(),
            title=body.title.strip(),
            levels=body.levels,
            rules=body.rules,
            entities=ents,
            existing_scorecard=existing,
        )

    @router.patch("/scorecards/{scorecard_id}")
    async def patch_scorecard(
        scorecard_id: str,
        body: PatchScorecardRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Update Scorecard title, description, maturity levels, or rule definitions."""
        ctx = await require_fn(request, response, "runs:write")
        await idp_store.ensure_seeded(ctx.tenant_id)
        sc = await idp_store.get_scorecard(scorecard_id, tenant_id=ctx.tenant_id)
        if sc is None:
            raise HTTPException(status_code=404, detail="Scorecard not found")
        if body.title is not None:
            sc.title = body.title.strip()
        if body.description is not None:
            sc.description = body.description.strip()
        if body.levels is not None:
            sc.levels = body.levels
        if body.rules is not None:
            sc.rules = body.rules
        saved = await idp_store.upsert_scorecard(sc)
        ents = await idp_store.list_entities(tenant_id=ctx.tenant_id)
        return evaluate_scorecard(saved, ents)

    @router.delete("/scorecards/{scorecard_id}")
    async def delete_scorecard(
        scorecard_id: str, request: Request, response: Response
    ) -> dict[str, Any]:
        """Delete a Maturity Scorecard."""
        ctx = await require_fn(request, response, "runs:write")
        deleted = await idp_store.delete_scorecard(scorecard_id, tenant_id=ctx.tenant_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Scorecard not found")
        return {"deleted": True, "scorecard_id": scorecard_id}

    @router.get("/scorecards/{scorecard_id}/evaluate")
    async def evaluate_scorecard_route(
        scorecard_id: str, request: Request, response: Response
    ) -> dict[str, Any]:
        """Evaluate a specific Scorecard across all matching Catalog entities."""
        ctx = await require_fn(request, response, "agents:read")
        await idp_store.ensure_seeded(ctx.tenant_id)
        sc = await idp_store.get_scorecard(scorecard_id, tenant_id=ctx.tenant_id)
        if sc is None:
            raise HTTPException(status_code=404, detail="Scorecard not found")
        ents = await idp_store.list_entities(tenant_id=ctx.tenant_id)
        return evaluate_scorecard(sc, ents)

    @router.get("/campaigns")
    async def list_campaigns(request: Request, response: Response) -> dict[str, Any]:
        """List time-bound Engineering Campaigns with live compliance & Team Leaderboards."""
        ctx = await require_fn(request, response, "agents:read")
        await idp_store.ensure_seeded(ctx.tenant_id)
        camps = await idp_store.list_campaigns(tenant_id=ctx.tenant_id)
        scs = {s.scorecard_id: s for s in await idp_store.list_scorecards(tenant_id=ctx.tenant_id)}
        ents = await idp_store.list_entities(tenant_id=ctx.tenant_id)
        evaluated = [evaluate_campaign(c, scs.get(c.scorecard_id), ents) for c in camps]
        return {"count": len(evaluated), "campaigns": evaluated}

    @router.post("/campaigns", status_code=201)
    async def create_campaign(
        body: CreateCampaignRequest, request: Request, response: Response
    ) -> dict[str, Any]:
        """Create a time-bound Engineering Standards Campaign."""
        ctx = await require_fn(request, response, "runs:write")
        rec = await idp_store.upsert_campaign(
            CampaignRecord(
                campaign_id=body.campaign_id.strip() or new_idp_id("camp"),
                tenant_id=ctx.tenant_id,
                title=body.title.strip(),
                description=body.description.strip(),
                blueprint_id=body.blueprint_id.strip(),
                scorecard_id=body.scorecard_id.strip(),
                target_level=body.target_level.strip(),
                due_date=body.due_date.strip(),
                owner_team=body.owner_team.strip(),
            )
        )
        sc = await idp_store.get_scorecard(rec.scorecard_id, tenant_id=ctx.tenant_id)
        ents = await idp_store.list_entities(tenant_id=ctx.tenant_id)
        return evaluate_campaign(rec, sc, ents)


def create_idp_catalog_router(
    *,
    idp_store: Any,
    authenticator: ControlPlaneAuthenticator,
    rate_limiter: DistributedRateLimiter | None = None,
    run_store: DurableRunStore | None = None,
    product_store: Any | None = None,
    delivery_store: Any | None = None,
    idp_event_bus: Any | None = None,
) -> APIRouter:
    """Create authenticated Agentic IDP Catalog, Scorecards, Campaigns & My Work router."""
    limiter = rate_limiter or DistributedRateLimiter()
    router = APIRouter(prefix="/api/v1/idp", tags=["idp-catalog"])

    async def _require(request: Request, response: Response, permission: str) -> TenantContext:
        ctx = authenticator.authenticate(request)
        allowed, retry_after = await limiter.check_and_record(f"{ctx.tenant_id}:{ctx.user_id}")
        response.headers["X-RateLimit-Limit"] = str(limiter.max_requests)
        if not allowed:
            response.headers["Retry-After"] = str(retry_after)
            raise HTTPException(status_code=429, detail="Rate limit exceeded")
        if not ctx.has_permission(permission):
            raise HTTPException(status_code=403, detail=f"Missing permission '{permission}'")
        return ctx

    _register_spotlight_and_my_work(
        router,
        idp_store=idp_store,
        run_store=run_store,
        product_store=product_store,
        delivery_store=delivery_store,
        require_fn=_require,
    )
    _register_blueprints_and_entities(
        router,
        idp_store=idp_store,
        delivery_store=delivery_store,
        idp_event_bus=idp_event_bus,
        require_fn=_require,
    )
    _register_scorecards_and_campaigns(router, idp_store=idp_store, require_fn=_require)
    return router


__all__ = [
    "CreateCampaignRequest",
    "CreateScorecardRequest",
    "PatchBlueprintRequest",
    "PatchEntityRequest",
    "PatchScorecardRequest",
    "ScorecardPreviewRequest",
    "SimulateBlueprintPermRequest",
    "UpsertBlueprintRequest",
    "UpsertEntityRequest",
    "create_idp_catalog_router",
]
