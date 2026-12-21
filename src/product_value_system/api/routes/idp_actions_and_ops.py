"""Agentic IDP Self-Service Actions, Automations, Dashboards & Integrations Router (Wave 12).

Exposes:
- ``/api/v1/idp/actions/*`` & ``/api/v1/idp/action-runs/*``: Dynamic JSON-Schema Self-Service
  Actions (Create / Day-2 / Delete) with RBAC, TTL ephemeral expiration, approvals & PVS Run link.
- ``/api/v1/idp/automations/*``: Event-driven Automations & Visual DAG Workflows + live trigger.
- ``/api/v1/idp/dashboards/*``: Customizable Dashboards + AI Natural-Language Widget Builder.
- ``/api/v1/idp/integrations/*``: Ocean-style Exporters with live JQ/path mapping tester & sync.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from product_value_system.api.auth import (
    ControlPlaneAuthenticator,
    DistributedRateLimiter,
    TenantContext,
)
from product_value_system.compliance.audit_logger import AuditEvent, AuditEventType, AuditLogger
from product_value_system.idp.evaluator import (
    apply_integration_mapping,
    build_default_automation_dag,
    generate_ai_dashboard_widget,
)
from product_value_system.persistence.idp_models import (
    ActionRunRecord,
    AutomationRecord,
    CatalogEntityRecord,
    DashboardRecord,
    SelfServiceActionRecord,
    new_idp_id,
    now_iso,
)
from product_value_system.persistence.idp_store import SQLiteIDPStore
from product_value_system.persistence.run_store import (
    DurableRunRecord,
    DurableRunStore,
    new_run_id,
)

logger = logging.getLogger(__name__)


class CreateActionRequest(BaseModel):
    """Payload to define a new Self-Service Action."""

    action_id: str = Field(default="", max_length=64)
    identifier: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9_-]+$")
    title: str = Field(min_length=2, max_length=160)
    description: str = Field(default="", max_length=1000)
    icon: str = Field(default="zap", max_length=40)
    category: str = Field(default="1. Feature Release Line", max_length=80)
    operation: str = Field(default="create", pattern="^(create|day-2|delete)$")
    blueprint_id: str | None = None
    cta_label: str = Field(default="Execute", max_length=40)
    input_schema: dict[str, Any] = Field(default_factory=dict)
    execution_backend: str = Field(default="catalog_upsert", max_length=40)
    execution_config: dict[str, Any] = Field(default_factory=dict)
    require_approval: bool = False
    approver_roles: list[str] = Field(default_factory=list)
    allowed_roles: list[str] = Field(default_factory=list)
    ttl_hours: int | None = None


class PatchActionRequest(BaseModel):
    """Partial update payload for the visual Self-Service Action Form Builder."""

    title: str | None = Field(default=None, min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=1000)
    category: str | None = Field(default=None, max_length=80)
    cta_label: str | None = Field(default=None, max_length=40)
    input_schema: dict[str, Any] | None = None
    execution_backend: str | None = Field(default=None, max_length=40)
    execution_config: dict[str, Any] | None = None
    require_approval: bool | None = None
    ttl_hours: int | None = None


class ExecuteActionRequest(BaseModel):
    """Payload to execute a Self-Service Action with dynamic form inputs."""

    inputs: dict[str, Any] = Field(default_factory=dict)
    entity_identifier: str | None = None


class ActionDecisionRequest(BaseModel):
    """Payload to approve or reject a pending Self-Service Action Run."""

    comment: str = Field(default="", max_length=500)


class UpsertAutomationRequest(BaseModel):
    """Payload to create or update an event-driven Automation / Visual DAG."""

    automation_id: str = Field(default="", max_length=64)
    title: str = Field(min_length=3, max_length=160)
    description: str = Field(default="", max_length=1000)
    enabled: bool = True
    trigger_type: str = Field(default="entity_updated", max_length=40)
    trigger_blueprint_id: str | None = None
    condition: dict[str, Any] = Field(default_factory=dict)
    dag_nodes: list[dict[str, Any]] = Field(default_factory=list)
    dag_edges: list[dict[str, Any]] = Field(default_factory=list)
    action_config: dict[str, Any] = Field(default_factory=dict)


class PatchAutomationRequest(BaseModel):
    """Partial update payload to toggle or update an Automation."""

    enabled: bool | None = None
    title: str | None = None
    dag_nodes: list[dict[str, Any]] | None = None
    dag_edges: list[dict[str, Any]] | None = None


class UpsertDashboardRequest(BaseModel):
    """Payload to create or update a Customizable Dashboard."""

    dashboard_id: str = Field(default="", max_length=64)
    slug: str = Field(default="", max_length=80)
    title: str = Field(min_length=2, max_length=160)
    persona: str = Field(default="all", max_length=40)
    description: str = Field(default="", max_length=500)
    widgets: list[dict[str, Any]] = Field(default_factory=list)
    is_private: bool = False


class GenerateAIWidgetRequest(BaseModel):
    """Natural-language prompt for generating a Dashboard Widget."""

    prompt: str = Field(min_length=3, max_length=400)
    dashboard_id: str | None = None


class UpdateIntegrationRequest(BaseModel):
    """Update Ocean-style exporter mapping YAML, sample payload, or status."""

    mapping_yaml: str | None = None
    sample_payload: dict[str, Any] | None = None
    status: str | None = None


class TestMappingRequest(BaseModel):
    """Test JQ/path mapping rules against an optional override payload."""

    mapping_yaml: str | None = None
    sample_payload: dict[str, Any] | None = None


async def _audit_idp(
    audit_logger: AuditLogger | None,
    ctx: TenantContext,
    action: str,
    resource_type: str,
    resource_id: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    if audit_logger is None:
        return
    try:
        await audit_logger.log(
            AuditEvent(
                event_type=AuditEventType.AGENT_COMPLETED,
                timestamp=datetime.now(UTC),
                user_id=ctx.user_id,
                subject_id=ctx.user_id,
                action=action,
                resource_type=resource_type,
                resource_id=resource_id,
                result="success",
                metadata={"tenant_id": ctx.tenant_id, **dict(metadata or {})},
            )
        )
    except Exception as exc:
        logger.warning("Failed to record IDP audit event '%s': %s", action, exc)


async def _backend_catalog_upsert(
    action: SelfServiceActionRecord,
    run_rec: ActionRunRecord,
    ctx: TenantContext,
    idp_store: SQLiteIDPStore,
    target_bp: str,
    logs: list[dict[str, Any]],
    outputs: dict[str, Any],
) -> None:
    inputs = run_rec.inputs
    ident = str(inputs.get("identifier") or new_idp_id(target_bp)).strip()
    title = str(inputs.get("title") or ident).strip()
    team = str(inputs.get("team") or ctx.tenant_id).strip()
    ttl_hours = inputs.get("ttl_hours") or action.ttl_hours
    ttl_iso = (
        (datetime.now(UTC) + timedelta(hours=float(ttl_hours))).isoformat() if ttl_hours else None
    )
    reserved = {"identifier", "title", "team", "ttl_hours", "environment", "cluster"}
    props = {k: v for k, v in inputs.items() if k not in reserved}
    if target_bp == "environment":
        props.setdefault("stage", "ephemeral")
        props.setdefault("is_ephemeral", True)
    elif target_bp == "ai_agent":
        props.setdefault("has_cedar_policy", True)
        props.setdefault("has_budget_cap", True)
    rels = {k: inputs[k] for k in ("environment", "cluster") if inputs.get(k)}
    saved = await idp_store.upsert_entity(
        CatalogEntityRecord(
            entity_id=f"{ctx.tenant_id}:{target_bp}:{ident}",
            tenant_id=ctx.tenant_id,
            blueprint_id=target_bp,
            identifier=ident,
            title=title,
            team=team,
            properties=props,
            relations=rels,
            ttl_expires_at=ttl_iso,
            created_by=ctx.user_id,
        )
    )
    run_rec.entity_identifier = saved.identifier
    outputs["entity"] = saved.to_dict()
    logs.append({"ts": now_iso(), "msg": f"Upserted {target_bp}/{saved.identifier} in Catalog."})


async def _backend_catalog_patch(
    action: SelfServiceActionRecord,
    run_rec: ActionRunRecord,
    ctx: TenantContext,
    idp_store: SQLiteIDPStore,
    target_bp: str,
    logs: list[dict[str, Any]],
    outputs: dict[str, Any],
) -> bool:
    inputs = run_rec.inputs
    ident = str(run_rec.entity_identifier or inputs.get("entity_identifier") or "").strip()
    ent = await idp_store.get_entity(target_bp, ident, tenant_id=ctx.tenant_id)
    if ent is None:
        logs.append({"ts": now_iso(), "msg": f"Target entity {target_bp}/{ident} not found."})
        return False
    patch_fields = action.execution_config.get("patch_fields") or list(inputs.keys())
    for fld in patch_fields:
        if fld in inputs and fld != "entity_identifier":
            ent.properties[fld] = inputs[fld]
    saved = await idp_store.upsert_entity(ent)
    run_rec.entity_identifier = saved.identifier
    outputs["entity"] = saved.to_dict()
    logs.append({"ts": now_iso(), "msg": f"Updated Day-2 properties on {target_bp}/{ident}."})
    return True


async def _backend_launch_pvs_run(
    action: SelfServiceActionRecord,
    run_rec: ActionRunRecord,
    ctx: TenantContext,
    run_store: DurableRunStore,
    workflow_engine: Any | None,
    logs: list[dict[str, Any]],
    outputs: dict[str, Any],
) -> None:
    pvs_run_id = new_run_id()
    now = datetime.now(UTC)
    durable = DurableRunRecord(
        run_id=pvs_run_id,
        tenant_id=ctx.tenant_id,
        problem_id=run_rec.entity_identifier or action.identifier,
        problem_payload={
            "title": f"[Self-Service] {action.title}",
            "action_id": action.action_id,
            "inputs": run_rec.inputs,
        },
        status="pending",
        current_stage="queued",
        created_by=ctx.user_id,
        created_at=now,
        updated_at=now,
        stages={"queued": {"status": "pending", "source": "self_service_action"}},
    )
    await run_store.create_run(durable)
    if workflow_engine is not None:
        await workflow_engine.start_run(durable, require_human_approval=False)
    run_rec.linked_run_id = pvs_run_id
    outputs["linked_run_id"] = pvs_run_id
    logs.append({"ts": now_iso(), "msg": f"Launched governed Value Stream Run {pvs_run_id}."})


async def _execute_action_backend(
    *,
    action: SelfServiceActionRecord,
    run_rec: ActionRunRecord,
    ctx: TenantContext,
    idp_store: SQLiteIDPStore,
    run_store: DurableRunStore | None,
    workflow_engine: Any | None,
) -> ActionRunRecord:
    """Execute the Self-Service Action side effect against the Catalog or Value Stream engine."""
    target_bp = str(action.execution_config.get("target_blueprint") or action.blueprint_id or "")
    logs = list(run_rec.logs)
    outputs: dict[str, Any] = {}

    if action.execution_backend == "catalog_upsert" and target_bp:
        await _backend_catalog_upsert(action, run_rec, ctx, idp_store, target_bp, logs, outputs)
    elif action.execution_backend == "catalog_patch" and target_bp:
        ok = await _backend_catalog_patch(action, run_rec, ctx, idp_store, target_bp, logs, outputs)
        if not ok:
            run_rec.status = "failed"
            run_rec.logs = logs
            return await idp_store.save_action_run(run_rec)
    elif action.execution_backend == "catalog_delete" and target_bp:
        ident = str(
            run_rec.entity_identifier or run_rec.inputs.get("entity_identifier") or ""
        ).strip()
        deleted = await idp_store.delete_entity(target_bp, ident, tenant_id=ctx.tenant_id)
        outputs["deleted"] = deleted
        logs.append({"ts": now_iso(), "msg": f"Decommissioned {target_bp}/{ident} (ok={deleted})."})

    wants_run = action.execution_backend == "pvs_run" or bool(
        action.execution_config.get("launch_pvs_run")
    )
    if wants_run and run_store is not None:
        await _backend_launch_pvs_run(
            action, run_rec, ctx, run_store, workflow_engine, logs, outputs
        )

    run_rec.status = "succeeded"
    run_rec.outputs = outputs
    run_rec.logs = logs
    return await idp_store.save_action_run(run_rec)


def _register_action_routes(
    router: APIRouter,
    *,
    idp_store: SQLiteIDPStore,
    run_store: DurableRunStore | None,
    workflow_engine: Any | None,
    audit_logger: AuditLogger | None,
    require_fn: Any,
) -> None:
    @router.get("/actions")
    async def list_actions(
        request: Request,
        response: Response,
        blueprint_id: str | None = Query(default=None),
    ) -> dict[str, Any]:
        """List Self-Service Actions grouped by Factory Line category."""
        ctx = await require_fn(request, response, "agents:read")
        await idp_store.ensure_seeded(ctx.tenant_id)
        items = await idp_store.list_actions(tenant_id=ctx.tenant_id, blueprint_id=blueprint_id)
        return {"count": len(items), "actions": [a.to_dict() for a in items]}

    @router.post("/actions", status_code=201)
    async def create_action(
        body: CreateActionRequest, request: Request, response: Response
    ) -> dict[str, Any]:
        """Create or update a Self-Service Action with dynamic JSON-Schema inputs."""
        ctx = await require_fn(request, response, "runs:write")
        rec = await idp_store.upsert_action(
            SelfServiceActionRecord(
                action_id=body.action_id.strip() or new_idp_id("act"),
                tenant_id=ctx.tenant_id,
                identifier=body.identifier.strip(),
                title=body.title.strip(),
                description=body.description.strip(),
                icon=body.icon.strip(),
                category=body.category.strip(),
                operation=body.operation,
                blueprint_id=body.blueprint_id,
                cta_label=body.cta_label.strip(),
                input_schema=body.input_schema,
                execution_backend=body.execution_backend,
                execution_config=body.execution_config,
                require_approval=body.require_approval,
                approver_roles=body.approver_roles,
                allowed_roles=body.allowed_roles,
                ttl_hours=body.ttl_hours,
            )
        )
        return dict(rec.to_dict())

    @router.patch("/actions/{action_id}")
    async def patch_action(
        action_id: str,
        body: PatchActionRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Update a Self-Service Action schema, metadata, HITL gate, or TTL."""
        ctx = await require_fn(request, response, "runs:write")
        await idp_store.ensure_seeded(ctx.tenant_id)
        act = await idp_store.get_action(action_id, tenant_id=ctx.tenant_id)
        if act is None:
            raise HTTPException(status_code=404, detail="Self-Service Action not found")
        if body.title is not None:
            act.title = body.title.strip()
        if body.description is not None:
            act.description = body.description.strip()
        if body.category is not None:
            act.category = body.category.strip()
        if body.cta_label is not None:
            act.cta_label = body.cta_label.strip()
        if body.input_schema is not None:
            act.input_schema = body.input_schema
        if body.execution_backend is not None:
            act.execution_backend = body.execution_backend
        if body.execution_config is not None:
            act.execution_config = body.execution_config
        if body.require_approval is not None:
            act.require_approval = body.require_approval
        if body.ttl_hours is not None:
            act.ttl_hours = body.ttl_hours
        saved = await idp_store.upsert_action(act)
        return dict(saved.to_dict())

    @router.delete("/actions/{action_id}")
    async def delete_action(action_id: str, request: Request, response: Response) -> dict[str, Any]:
        """Delete a Self-Service Action."""
        ctx = await require_fn(request, response, "runs:write")
        deleted = await idp_store.delete_action(action_id, tenant_id=ctx.tenant_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Self-Service Action not found")
        return {"deleted": True, "action_id": action_id}

    @router.post("/actions/{action_id}/execute", status_code=201)
    async def execute_action(
        action_id: str,
        body: ExecuteActionRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Execute a Self-Service Action, enforcing RBAC and optional HITL approval gate."""
        ctx = await require_fn(request, response, "runs:write")
        await idp_store.ensure_seeded(ctx.tenant_id)
        action = await idp_store.get_action(action_id, tenant_id=ctx.tenant_id)
        if action is None:
            raise HTTPException(status_code=404, detail="Self-Service Action not found")
        if action.allowed_roles and ctx.role not in action.allowed_roles:
            raise HTTPException(
                status_code=403, detail=f"Role '{ctx.role}' cannot execute '{action.identifier}'"
            )

        ttl_threshold = action.execution_config.get("approval_ttl_threshold_hours")
        req_ttl = body.inputs.get("ttl_hours")
        needs_approval = action.require_approval or (
            ttl_threshold is not None
            and req_ttl is not None
            and float(req_ttl) > float(ttl_threshold)
        )
        entity_ident = body.entity_identifier or (
            str(body.inputs.get("entity_identifier"))
            if body.inputs.get("entity_identifier")
            else None
        )
        run_rec = ActionRunRecord(
            action_run_id=new_idp_id("arun"),
            tenant_id=ctx.tenant_id,
            action_id=action.action_id,
            action_title=action.title,
            entity_identifier=entity_ident,
            status="pending_approval" if needs_approval else "running",
            inputs=body.inputs,
            logs=[
                {
                    "ts": now_iso(),
                    "msg": f"Triggered '{action.title}' by {ctx.user_id} ({ctx.role}).",
                }
            ],
            triggered_by=ctx.user_id,
        )
        await idp_store.save_action_run(run_rec)
        if not needs_approval:
            run_rec = await _execute_action_backend(
                action=action,
                run_rec=run_rec,
                ctx=ctx,
                idp_store=idp_store,
                run_store=run_store,
                workflow_engine=workflow_engine,
            )
        else:
            run_rec.logs.append(
                {
                    "ts": now_iso(),
                    "msg": "Paused awaiting human approval (HITL guardrail enforced).",
                }
            )
            await idp_store.save_action_run(run_rec)

        await _audit_idp(
            audit_logger,
            ctx,
            "idp.action.execute",
            "self_service_action",
            run_rec.action_run_id,
            {"action_id": action.action_id, "status": run_rec.status},
        )
        return run_rec.to_dict()

    @router.get("/action-runs")
    async def list_action_runs(
        request: Request,
        response: Response,
        status: str | None = Query(default=None),
    ) -> dict[str, Any]:
        """List Self-Service Action execution history & approval queue."""
        ctx = await require_fn(request, response, "agents:read")
        runs = await idp_store.list_action_runs(tenant_id=ctx.tenant_id, status=status)
        return {"count": len(runs), "runs": [r.to_dict() for r in runs]}

    @router.post("/action-runs/{action_run_id}/approve")
    async def approve_action_run(
        action_run_id: str,
        body: ActionDecisionRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Approve a pending Self-Service Action Run and execute its backend."""
        ctx = await require_fn(request, response, "runs:write")
        run_rec = await idp_store.get_action_run(action_run_id, tenant_id=ctx.tenant_id)
        if run_rec is None:
            raise HTTPException(status_code=404, detail="Action run not found")
        if run_rec.status != "pending_approval":
            raise HTTPException(status_code=400, detail="Action run is not awaiting approval")
        action = await idp_store.get_action(run_rec.action_id, tenant_id=ctx.tenant_id)
        if action is None:
            raise HTTPException(status_code=404, detail="Parent action not found")

        run_rec.approved_by = ctx.user_id
        run_rec.logs.append(
            {
                "ts": now_iso(),
                "msg": f"Approved by {ctx.user_id}: {body.comment or 'ok'}",
            }
        )
        completed = await _execute_action_backend(
            action=action,
            run_rec=run_rec,
            ctx=ctx,
            idp_store=idp_store,
            run_store=run_store,
            workflow_engine=workflow_engine,
        )
        return completed.to_dict()

    @router.post("/action-runs/{action_run_id}/reject")
    async def reject_action_run(
        action_run_id: str,
        body: ActionDecisionRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Reject a pending Self-Service Action Run."""
        ctx = await require_fn(request, response, "runs:write")
        run_rec = await idp_store.get_action_run(action_run_id, tenant_id=ctx.tenant_id)
        if run_rec is None:
            raise HTTPException(status_code=404, detail="Action run not found")
        run_rec.status = "rejected"
        run_rec.approved_by = ctx.user_id
        run_rec.logs.append(
            {"ts": now_iso(), "msg": f"Rejected by {ctx.user_id}: {body.comment or 'denied'}"}
        )
        saved = await idp_store.save_action_run(run_rec)
        return saved.to_dict()


_VALID_WIDGET_TYPES = frozenset(
    {"scorecard_donut", "scorecard_bar", "entity_table", "number_alert", "markdown"}
)


async def _build_widget_with_live_llm(
    live_assist: Any | None, prompt: str, ctx: TenantContext
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Generate a Dashboard Widget using live ``ModelGateway`` with deterministic fallback."""
    widget = generate_ai_dashboard_widget(prompt)
    if live_assist is None or not live_assist.is_live_available():
        return widget, None
    parsed, meta = await live_assist.complete_json(
        system_prompt=(
            "You generate Internal Developer Portal dashboard widget specs. "
            "Return JSON with keys: type (one of scorecard_donut, scorecard_bar, "
            "entity_table, number_alert, markdown), title (string), and optional "
            "blueprint_id, scorecard_id, metric, content."
        ),
        user_prompt=f"Widget request: {prompt}",
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        task_type="idp_ai_widget",
    )
    if not parsed or not meta:
        return widget, None
    cand_type = str(parsed.get("type", "")).strip()
    if cand_type in _VALID_WIDGET_TYPES:
        widget["type"] = cand_type
    if parsed.get("title"):
        widget["title"] = str(parsed["title"]).strip()[:80]
    for opt_key in ("blueprint_id", "scorecard_id", "metric", "content"):
        if parsed.get(opt_key):
            widget[opt_key] = str(parsed[opt_key]).strip()
    return widget, meta


def _register_automations_dashboards_integrations(
    router: APIRouter,
    *,
    idp_store: Any,
    live_assist: Any | None,
    require_fn: Any,
) -> None:
    @router.get("/automations")
    async def list_automations(request: Request, response: Response) -> dict[str, Any]:
        """List event-driven Automations and Visual Workflow DAGs."""
        ctx = await require_fn(request, response, "agents:read")
        await idp_store.ensure_seeded(ctx.tenant_id)
        items = await idp_store.list_automations(tenant_id=ctx.tenant_id)
        return {"count": len(items), "automations": [a.to_dict() for a in items]}

    @router.post("/automations", status_code=201)
    async def upsert_automation(
        body: UpsertAutomationRequest, request: Request, response: Response
    ) -> dict[str, Any]:
        """Create or update an event-driven Automation, auto-synthesizing DAG nodes when empty."""
        ctx = await require_fn(request, response, "runs:write")
        dag_nodes, dag_edges = body.dag_nodes, body.dag_edges
        if not dag_nodes:
            dag_nodes, dag_edges = build_default_automation_dag(
                title=body.title.strip(),
                trigger_type=body.trigger_type,
                trigger_blueprint_id=body.trigger_blueprint_id,
                condition=body.condition,
                action_config=body.action_config,
            )
        rec = await idp_store.upsert_automation(
            AutomationRecord(
                automation_id=body.automation_id.strip() or new_idp_id("auto"),
                tenant_id=ctx.tenant_id,
                title=body.title.strip(),
                description=body.description.strip(),
                enabled=body.enabled,
                trigger_type=body.trigger_type,
                trigger_blueprint_id=body.trigger_blueprint_id,
                condition=body.condition,
                dag_nodes=dag_nodes,
                dag_edges=dag_edges,
                action_config=body.action_config,
            )
        )
        return dict(rec.to_dict())

    @router.delete("/automations/{automation_id}")
    async def delete_automation(
        automation_id: str, request: Request, response: Response
    ) -> dict[str, Any]:
        """Delete an event-driven Automation."""
        ctx = await require_fn(request, response, "runs:write")
        deleted = await idp_store.delete_automation(automation_id, tenant_id=ctx.tenant_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Automation not found")
        return {"deleted": True, "automation_id": automation_id}

    @router.patch("/automations/{automation_id}")
    async def patch_automation(
        automation_id: str,
        body: PatchAutomationRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Toggle or update an Automation workflow DAG."""
        ctx = await require_fn(request, response, "runs:write")
        rec = await idp_store.get_automation(automation_id, tenant_id=ctx.tenant_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Automation not found")
        if body.enabled is not None:
            rec.enabled = body.enabled
        if body.title is not None:
            rec.title = body.title.strip()
        if body.dag_nodes is not None:
            rec.dag_nodes = body.dag_nodes
        if body.dag_edges is not None:
            rec.dag_edges = body.dag_edges
        saved = await idp_store.upsert_automation(rec)
        return dict(saved.to_dict())

    @router.post("/automations/{automation_id}/trigger")
    async def trigger_automation(
        automation_id: str, request: Request, response: Response
    ) -> dict[str, Any]:
        """Execute an Automation immediately (including expired ephemeral TTL sweep)."""
        ctx = await require_fn(request, response, "runs:write")
        rec = await idp_store.get_automation(automation_id, tenant_id=ctx.tenant_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Automation not found")
        affected: list[str] = []
        if rec.action_config.get("operation") == "cleanup_expired_ttl":
            now = datetime.now(UTC)
            for ent in await idp_store.list_entities(
                tenant_id=ctx.tenant_id, blueprint_id=rec.trigger_blueprint_id
            ):
                if ent.ttl_expires_at:
                    try:
                        if datetime.fromisoformat(ent.ttl_expires_at.replace("Z", "+00:00")) < now:
                            await idp_store.delete_entity(
                                ent.blueprint_id, ent.identifier, tenant_id=ctx.tenant_id
                            )
                            affected.append(ent.identifier)
                    except ValueError:
                        pass
        rec.run_count += 1
        rec.last_triggered_at = now_iso()
        saved = await idp_store.upsert_automation(rec)
        return {
            "triggered": True,
            "automation": saved.to_dict(),
            "affected_entities": affected,
        }

    @router.get("/dashboards")
    async def list_dashboards(request: Request, response: Response) -> dict[str, Any]:
        """List customizable persona Dashboards."""
        ctx = await require_fn(request, response, "agents:read")
        await idp_store.ensure_seeded(ctx.tenant_id)
        items = await idp_store.list_dashboards(tenant_id=ctx.tenant_id)
        return {"count": len(items), "dashboards": [d.to_dict() for d in items]}

    @router.post("/dashboards", status_code=201)
    async def upsert_dashboard(
        body: UpsertDashboardRequest, request: Request, response: Response
    ) -> dict[str, Any]:
        """Create or update a Customizable Dashboard."""
        ctx = await require_fn(request, response, "runs:write")
        did = body.dashboard_id.strip() or new_idp_id("dash")
        slug = body.slug.strip() or did
        rec = await idp_store.upsert_dashboard(
            DashboardRecord(
                dashboard_id=did,
                tenant_id=ctx.tenant_id,
                slug=slug,
                title=body.title.strip(),
                persona=body.persona,
                description=body.description.strip(),
                widgets=body.widgets,
                is_private=body.is_private,
                created_by=ctx.user_id,
            )
        )
        return dict(rec.to_dict())

    @router.post("/dashboards/ai-widget")
    async def create_ai_widget(
        body: GenerateAIWidgetRequest, request: Request, response: Response
    ) -> dict[str, Any]:
        """Generate a Dashboard Widget from natural language and optionally attach it."""
        ctx = await require_fn(request, response, "runs:write")
        widget, llm_meta = await _build_widget_with_live_llm(live_assist, body.prompt, ctx)
        attached_dashboard: dict[str, Any] | None = None
        if body.dashboard_id:
            dash = await idp_store.get_dashboard(body.dashboard_id, tenant_id=ctx.tenant_id)
            if dash is not None:
                dash.widgets = [*dash.widgets, widget]
                saved = await idp_store.upsert_dashboard(dash)
                attached_dashboard = saved.to_dict()
        payload: dict[str, Any] = {"widget": widget, "dashboard": attached_dashboard}
        if llm_meta:
            payload["llm_meta"] = llm_meta
        return payload

    @router.get("/integrations")
    async def list_integrations(request: Request, response: Response) -> dict[str, Any]:
        """List Ocean-style Exporters and Data Ingestion Connectors."""
        ctx = await require_fn(request, response, "agents:read")
        await idp_store.ensure_seeded(ctx.tenant_id)
        items = await idp_store.list_integrations(tenant_id=ctx.tenant_id)
        return {"count": len(items), "integrations": [i.to_dict() for i in items]}

    @router.patch("/integrations/{integration_id}")
    async def update_integration(
        integration_id: str,
        body: UpdateIntegrationRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Update an exporter's JQ/path mapping YAML or sample payload."""
        ctx = await require_fn(request, response, "runs:write")
        rec = await idp_store.get_integration(integration_id, tenant_id=ctx.tenant_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Integration not found")
        if body.mapping_yaml is not None:
            rec.mapping_yaml = body.mapping_yaml
        if body.sample_payload is not None:
            rec.sample_payload = body.sample_payload
        if body.status is not None:
            rec.status = body.status
        saved = await idp_store.upsert_integration(rec)
        return dict(saved.to_dict())

    @router.post("/integrations/{integration_id}/test-mapping")
    async def test_integration_mapping(
        integration_id: str,
        body: TestMappingRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Validate JQ/path mapping YAML against sample payload and preview entities."""
        ctx = await require_fn(request, response, "agents:read")
        await idp_store.ensure_seeded(ctx.tenant_id)
        rec = await idp_store.get_integration(integration_id, tenant_id=ctx.tenant_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Integration not found")
        return apply_integration_mapping(
            body.mapping_yaml if body.mapping_yaml is not None else rec.mapping_yaml,
            body.sample_payload if body.sample_payload is not None else rec.sample_payload,
            target_blueprint_id=rec.target_blueprint_id,
        )

    @router.post("/integrations/{integration_id}/sync")
    async def sync_integration(
        integration_id: str, request: Request, response: Response
    ) -> dict[str, Any]:
        """Run Ocean-style exporter mapping and upsert resulting entities into the Catalog."""
        ctx = await require_fn(request, response, "runs:write")
        await idp_store.ensure_seeded(ctx.tenant_id)
        rec = await idp_store.get_integration(integration_id, tenant_id=ctx.tenant_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Integration not found")
        result = apply_integration_mapping(
            rec.mapping_yaml, rec.sample_payload, target_blueprint_id=rec.target_blueprint_id
        )
        if not result["valid"]:
            rec.last_error = str(result["errors"][0]["message"])
            rec.event_log.append({"ts": now_iso(), "level": "error", "message": rec.last_error})
            await idp_store.upsert_integration(rec)
            raise HTTPException(status_code=400, detail=result["errors"])

        synced_ids: list[str] = []
        for item in result["entities"]:
            existing = await idp_store.get_entity(
                item["blueprint_id"], item["identifier"], tenant_id=ctx.tenant_id
            )
            merged_props = (
                {**existing.properties, **item["properties"]}
                if existing is not None
                else item["properties"]
            )
            saved_ent = await idp_store.upsert_entity(
                CatalogEntityRecord(
                    entity_id=f"{ctx.tenant_id}:{item['blueprint_id']}:{item['identifier']}",
                    tenant_id=ctx.tenant_id,
                    blueprint_id=item["blueprint_id"],
                    identifier=item["identifier"],
                    title=item["title"],
                    team=item["team"] or (existing.team if existing else ""),
                    properties=merged_props,
                    relations=existing.relations if existing else {},
                    docs_markdown=existing.docs_markdown if existing else "",
                    ttl_expires_at=existing.ttl_expires_at if existing else None,
                    created_by=f"integration:{rec.kind}",
                )
            )
            synced_ids.append(saved_ent.identifier)

        rec.entities_synced = len(synced_ids)
        rec.last_sync_at = now_iso()
        rec.last_error = ""
        rec.event_log.append(
            {
                "ts": rec.last_sync_at,
                "level": "info",
                "message": f"Synced {len(synced_ids)} entity(ies): {', '.join(synced_ids)}",
            }
        )
        saved_int = await idp_store.upsert_integration(rec)
        return {
            "synced": True,
            "synced_identifiers": synced_ids,
            "integration": saved_int.to_dict(),
        }


def create_idp_actions_and_ops_router(
    *,
    idp_store: Any,
    authenticator: ControlPlaneAuthenticator,
    rate_limiter: DistributedRateLimiter | None = None,
    audit_logger: AuditLogger | None = None,
    run_store: DurableRunStore | None = None,
    workflow_engine: Any | None = None,
    live_assist: Any | None = None,
) -> APIRouter:
    """Create authenticated Self-Service Actions, Automations, Dashboards & Integrations router."""
    limiter = rate_limiter or DistributedRateLimiter()
    router = APIRouter(prefix="/api/v1/idp", tags=["idp-actions-and-ops"])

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

    _register_action_routes(
        router,
        idp_store=idp_store,
        run_store=run_store,
        workflow_engine=workflow_engine,
        audit_logger=audit_logger,
        require_fn=_require,
    )
    _register_automations_dashboards_integrations(
        router, idp_store=idp_store, live_assist=live_assist, require_fn=_require
    )
    return router


__all__ = [
    "ActionDecisionRequest",
    "CreateActionRequest",
    "ExecuteActionRequest",
    "GenerateAIWidgetRequest",
    "PatchAutomationRequest",
    "TestMappingRequest",
    "UpdateIntegrationRequest",
    "UpsertAutomationRequest",
    "UpsertDashboardRequest",
    "create_idp_actions_and_ops_router",
]
