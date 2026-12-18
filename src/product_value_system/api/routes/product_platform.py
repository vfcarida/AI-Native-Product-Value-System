"""Product Platform REST Router for Initiatives & Memory Hub (Wave 11.1 / v5.1.0).

Exposes:
- ``/api/v1/initiatives`` (Product/Initiative CRUD + Opportunity Solution Tree updates)
- ``/api/v1/memory`` (Inspectable/editable Product & Team Memory, Memory Inbox human
  arbitration with OWASP ASI06 SHA-256 integrity verification, and unified Knowledge &
  Context Graph node-link payload for interactive ReactFlow visualization)
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from product_value_system.api.auth import (
    ControlPlaneAuthenticator,
    DistributedRateLimiter,
    TenantContext,
)
from product_value_system.compliance.audit_logger import AuditEvent, AuditEventType, AuditLogger
from product_value_system.context_graph.engine import EngineeringContextGraph
from product_value_system.persistence.product_store import (
    VALID_INITIATIVE_STAGES,
    VALID_MEMORY_SCOPES,
    InitiativeRecord,
    ProductMemoryRecord,
    SQLiteProductPlatformStore,
    new_initiative_id,
    new_memory_id,
)

logger = logging.getLogger(__name__)


class CreateInitiativeRequest(BaseModel):
    """Payload to create a new Product/Initiative workspace."""

    product_name: str = Field(min_length=1, max_length=160)
    title: str = Field(min_length=1, max_length=200)
    problem_statement: str = Field(default="", max_length=4000)
    target_outcome: str = Field(default="", max_length=1000)
    stage: str = Field(default="discovery")
    repo_ids: list[str] = Field(default_factory=list)
    ost: dict[str, Any] | None = None


class UpdateInitiativeRequest(BaseModel):
    """Partial update payload for Initiative metadata, stage, or OST canvas."""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    problem_statement: str | None = Field(default=None, max_length=4000)
    target_outcome: str | None = Field(default=None, max_length=1000)
    stage: str | None = None
    repo_ids: list[str] | None = None
    ost: dict[str, Any] | None = None


class CreateMemoryRequest(BaseModel):
    """Payload to record a Product or Team memory fact (manual or agent-proposed)."""

    content: str = Field(min_length=3, max_length=2000)
    initiative_id: str | None = None
    scope: str = Field(default="product")
    category: str = Field(default="customer_insight", max_length=64)
    provenance: str = Field(default="Manual product entry", max_length=500)
    status: str = Field(default="approved")
    confidence: float = Field(default=0.95, ge=0.0, le=1.0)


class UpdateMemoryRequest(BaseModel):
    """Inline edit payload for an existing memory fact."""

    content: str | None = Field(default=None, min_length=3, max_length=2000)
    scope: str | None = None
    category: str | None = Field(default=None, max_length=64)
    provenance: str | None = Field(default=None, max_length=500)


class ReviewMemoryRequest(BaseModel):
    """Memory Inbox human arbitration request (approve or reject an agent-inferred fact)."""

    decision: str = Field(pattern="^(approve|reject)$")
    edited_content: str | None = Field(default=None, min_length=3, max_length=2000)


def _default_ost(title: str, outcome: str) -> dict[str, Any]:
    """Build an initial Teresa Torres Opportunity Solution Tree scaffold."""
    outcome_label = outcome.strip() or f"Deliver measurable value for {title}"
    return {
        "nodes": [
            {
                "id": "outcome-root",
                "kind": "outcome",
                "label": outcome_label,
                "evidence_count": 0,
            }
        ],
        "edges": [],
    }


async def _audit_platform_action(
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
                event_type=AuditEventType.CONFIG_CHANGED,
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
        logger.warning("Failed to record product-platform audit event '%s': %s", action, exc)


async def _build_unified_knowledge_graph(
    *,
    tenant_id: str,
    product_store: SQLiteProductPlatformStore,
    context_graph: EngineeringContextGraph | None,
    query: str,
) -> dict[str, Any]:
    """Merge Initiatives, Memories, Discovery, Simulations, and Code Context Graph."""
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    initiatives = await product_store.list_initiatives(tenant_id=tenant_id)
    for init in initiatives[:12]:
        nodes.append(
            {
                "id": init.initiative_id,
                "kind": "initiative",
                "label": init.title,
                "subtitle": f"{init.product_name} · {init.stage}",
                "provenance": f"Owner: {init.owner_id}",
            }
        )

    memories = await product_store.list_memories(tenant_id=tenant_id, status="approved")
    for mem in memories[:20]:
        nodes.append(
            {
                "id": mem.memory_id,
                "kind": "memory",
                "label": mem.content[:72],
                "subtitle": f"{mem.scope} · {mem.category}",
                "provenance": mem.provenance,
                "integrity_verified": mem.integrity_verified,
            }
        )
        if mem.initiative_id:
            edges.append(
                {
                    "id": f"e-{mem.initiative_id}-{mem.memory_id}",
                    "source": mem.initiative_id,
                    "target": mem.memory_id,
                    "label": "learned",
                }
            )

    sims = await product_store.list_simulations(tenant_id=tenant_id)
    for sim in sims[:10]:
        nodes.append(
            {
                "id": sim.session_id,
                "kind": "simulation",
                "label": sim.scenario_name or sim.scenario_id,
                "subtitle": f"{len(sim.persona_ids)} digital twins",
                "provenance": f"Simulated by {sim.created_by}",
            }
        )
        if sim.initiative_id:
            edges.append(
                {
                    "id": f"e-{sim.initiative_id}-{sim.session_id}",
                    "source": sim.initiative_id,
                    "target": sim.session_id,
                    "label": "validated_by",
                }
            )

    if context_graph is not None:
        sub = await context_graph.query_context(query, tenant_id=tenant_id, max_tokens=1200)
        for gnode in sub.nodes[:18]:
            nodes.append(
                {
                    "id": gnode.node_id,
                    "kind": f"code:{gnode.node_type.value}",
                    "label": gnode.name,
                    "subtitle": gnode.path or gnode.node_type.value,
                    "provenance": gnode.summary or "Engineering Context Graph",
                }
            )
        for gedge in sub.edges[:30]:
            edges.append(
                {
                    "id": f"cg-{gedge.source_id}-{gedge.target_id}-{gedge.edge_type.value}",
                    "source": gedge.source_id,
                    "target": gedge.target_id,
                    "label": gedge.edge_type.value,
                }
            )

    return {
        "tenant_id": tenant_id,
        "node_count": len(nodes),
        "edge_count": len(edges),
        "nodes": nodes,
        "edges": edges,
    }


def _register_initiative_routes(
    router: APIRouter,
    *,
    product_store: SQLiteProductPlatformStore,
    audit_logger: AuditLogger | None,
    require_fn: Any,
) -> None:
    @router.post("/initiatives", status_code=201)
    async def create_initiative(
        body: CreateInitiativeRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Create a new Product/Initiative workspace with an initial Opportunity Tree."""
        ctx = await require_fn(request, response, "runs:write")
        stage = body.stage.strip().lower()
        if stage not in VALID_INITIATIVE_STAGES:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Invalid stage '{stage}'; expected one of {sorted(VALID_INITIATIVE_STAGES)}"
                ),
            )
        rec = InitiativeRecord(
            initiative_id=new_initiative_id(),
            tenant_id=ctx.tenant_id,
            product_name=body.product_name.strip(),
            title=body.title.strip(),
            problem_statement=body.problem_statement.strip(),
            target_outcome=body.target_outcome.strip(),
            stage=stage,
            owner_id=ctx.user_id,
            repo_ids=list(body.repo_ids),
            ost=body.ost if body.ost is not None else _default_ost(body.title, body.target_outcome),
        )
        saved = await product_store.upsert_initiative(rec)
        await _audit_platform_action(
            audit_logger, ctx, "initiative.create", "initiative", saved.initiative_id
        )
        return saved.to_dict()

    @router.get("/initiatives")
    async def list_initiatives(
        request: Request,
        response: Response,
        stage: str | None = Query(default=None),
    ) -> dict[str, Any]:
        """List Product/Initiative workspaces scoped to the authenticated tenant."""
        ctx = await require_fn(request, response, "agents:read")
        items = await product_store.list_initiatives(tenant_id=ctx.tenant_id, stage=stage)
        return {"count": len(items), "initiatives": [i.to_dict() for i in items]}

    @router.get("/initiatives/{initiative_id}")
    async def get_initiative(
        initiative_id: str,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Fetch an Initiative with counts of linked artifacts, simulations, and memories."""
        ctx = await require_fn(request, response, "agents:read")
        rec = await product_store.get_initiative(initiative_id, tenant_id=ctx.tenant_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Initiative not found")
        artifacts = await product_store.list_discovery_artifacts(
            tenant_id=ctx.tenant_id, initiative_id=initiative_id
        )
        sims = await product_store.list_simulations(
            tenant_id=ctx.tenant_id, initiative_id=initiative_id
        )
        memories = await product_store.list_memories(
            tenant_id=ctx.tenant_id, initiative_id=initiative_id
        )
        return {
            **rec.to_dict(),
            "counts": {
                "discovery_artifacts": len(artifacts),
                "simulations": len(sims),
                "memories": len(memories),
            },
        }

    @router.patch("/initiatives/{initiative_id}")
    async def update_initiative(
        initiative_id: str,
        body: UpdateInitiativeRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Update Initiative fields, lifecycle stage, or Opportunity Solution Tree canvas."""
        ctx = await require_fn(request, response, "runs:write")
        rec = await product_store.get_initiative(initiative_id, tenant_id=ctx.tenant_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Initiative not found")
        if body.stage is not None:
            stage = body.stage.strip().lower()
            if stage not in VALID_INITIATIVE_STAGES:
                raise HTTPException(status_code=400, detail=f"Invalid stage '{stage}'")
            rec.stage = stage
        if body.title is not None:
            rec.title = body.title.strip()
        if body.problem_statement is not None:
            rec.problem_statement = body.problem_statement.strip()
        if body.target_outcome is not None:
            rec.target_outcome = body.target_outcome.strip()
        if body.repo_ids is not None:
            rec.repo_ids = list(body.repo_ids)
        if body.ost is not None:
            rec.ost = dict(body.ost)
        saved = await product_store.upsert_initiative(rec)
        await _audit_platform_action(
            audit_logger, ctx, "initiative.update", "initiative", saved.initiative_id
        )
        return saved.to_dict()


def _register_memory_routes(
    router: APIRouter,
    *,
    product_store: SQLiteProductPlatformStore,
    context_graph: EngineeringContextGraph | None,
    audit_logger: AuditLogger | None,
    require_fn: Any,
) -> None:
    @router.get("/memory")
    async def list_memories(
        request: Request,
        response: Response,
        status: str | None = Query(default=None),
        scope: str | None = Query(default=None),
        initiative_id: str | None = Query(default=None),
    ) -> dict[str, Any]:
        """List Product & Team memories with Inbox counts and ASI06 integrity summary."""
        ctx = await require_fn(request, response, "agents:read")
        items = await product_store.list_memories(
            tenant_id=ctx.tenant_id,
            status=status,
            scope=scope,
            initiative_id=initiative_id,
        )
        all_items = await product_store.list_memories(tenant_id=ctx.tenant_id)
        return {
            "count": len(items),
            "summary": {
                "approved": sum(1 for m in all_items if m.status == "approved"),
                "pending_review": sum(1 for m in all_items if m.status == "pending_review"),
                "rejected": sum(1 for m in all_items if m.status == "rejected"),
                "integrity_failures": sum(1 for m in all_items if not m.integrity_verified),
            },
            "memories": [m.to_dict() for m in items],
        }

    @router.post("/memory", status_code=201)
    async def create_memory(
        body: CreateMemoryRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Create a SHA-256 integrity-signed Product or Team memory fact."""
        ctx = await require_fn(request, response, "runs:write")
        scope = body.scope.strip().lower()
        if scope not in VALID_MEMORY_SCOPES:
            raise HTTPException(status_code=400, detail=f"Invalid memory scope '{scope}'")
        status = body.status.strip().lower()
        if status not in {"approved", "pending_review"}:
            raise HTTPException(status_code=400, detail=f"Invalid initial status '{status}'")
        rec = ProductMemoryRecord(
            memory_id=new_memory_id(),
            tenant_id=ctx.tenant_id,
            initiative_id=body.initiative_id,
            scope=scope,
            category=body.category.strip(),
            content=body.content.strip(),
            provenance=body.provenance.strip(),
            status=status,
            confidence=body.confidence,
            created_by=ctx.user_id,
            reviewed_by=ctx.user_id if status == "approved" else None,
        )
        saved = await product_store.upsert_memory(rec)
        await _audit_platform_action(
            audit_logger, ctx, "memory.create", "product_memory", saved.memory_id
        )
        return saved.to_dict()

    @router.patch("/memory/{memory_id}")
    async def update_memory(
        memory_id: str,
        body: UpdateMemoryRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Inline-edit a Product/Team memory fact and recompute its SHA-256 checksum."""
        ctx = await require_fn(request, response, "runs:write")
        rec = await product_store.get_memory(memory_id, tenant_id=ctx.tenant_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Memory fact not found")
        if body.scope is not None:
            scope = body.scope.strip().lower()
            if scope not in VALID_MEMORY_SCOPES:
                raise HTTPException(status_code=400, detail=f"Invalid memory scope '{scope}'")
            rec.scope = scope
        if body.content is not None:
            rec.content = body.content.strip()
        if body.category is not None:
            rec.category = body.category.strip()
        if body.provenance is not None:
            rec.provenance = body.provenance.strip()
        saved = await product_store.upsert_memory(rec)
        await _audit_platform_action(
            audit_logger, ctx, "memory.update", "product_memory", saved.memory_id
        )
        return saved.to_dict()

    @router.post("/memory/{memory_id}/review")
    async def review_memory(
        memory_id: str,
        body: ReviewMemoryRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Approve or reject a pending agent-inferred fact in the Memory Inbox."""
        ctx = await require_fn(request, response, "runs:write")
        rec = await product_store.get_memory(memory_id, tenant_id=ctx.tenant_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Memory fact not found")
        if body.edited_content:
            rec.content = body.edited_content.strip()
        rec.status = "approved" if body.decision == "approve" else "rejected"
        rec.reviewed_by = ctx.user_id
        saved = await product_store.upsert_memory(rec)
        await _audit_platform_action(
            audit_logger,
            ctx,
            f"memory.{body.decision}",
            "product_memory",
            saved.memory_id,
            {"status": saved.status},
        )
        return saved.to_dict()

    @router.delete("/memory/{memory_id}")
    async def delete_memory(
        memory_id: str,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Remove a memory fact from Product/Team Memory."""
        ctx = await require_fn(request, response, "runs:write")
        deleted = await product_store.delete_memory(memory_id, tenant_id=ctx.tenant_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Memory fact not found")
        await _audit_platform_action(
            audit_logger, ctx, "memory.delete", "product_memory", memory_id
        )
        return {"deleted": True, "memory_id": memory_id}

    @router.get("/memory/graph")
    async def get_unified_memory_graph(
        request: Request,
        response: Response,
        q: str = Query(default=""),
    ) -> dict[str, Any]:
        """Return ReactFlow-ready unified Product Memory + Engineering Context Graph."""
        ctx = await require_fn(request, response, "agents:read")
        return await _build_unified_knowledge_graph(
            tenant_id=ctx.tenant_id,
            product_store=product_store,
            context_graph=context_graph,
            query=q,
        )


def create_product_platform_router(
    *,
    product_store: SQLiteProductPlatformStore,
    authenticator: ControlPlaneAuthenticator,
    rate_limiter: DistributedRateLimiter | None = None,
    audit_logger: AuditLogger | None = None,
    context_graph: EngineeringContextGraph | None = None,
) -> APIRouter:
    """Create authenticated Initiatives & Memory Hub router under ``/api/v1``."""
    limiter = rate_limiter or DistributedRateLimiter()
    router = APIRouter(prefix="/api/v1", tags=["product-platform"])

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

    _register_initiative_routes(
        router,
        product_store=product_store,
        audit_logger=audit_logger,
        require_fn=_require,
    )
    _register_memory_routes(
        router,
        product_store=product_store,
        context_graph=context_graph,
        audit_logger=audit_logger,
        require_fn=_require,
    )
    return router


__all__ = [
    "CreateInitiativeRequest",
    "CreateMemoryRequest",
    "ReviewMemoryRequest",
    "UpdateInitiativeRequest",
    "UpdateMemoryRequest",
    "create_product_platform_router",
]
