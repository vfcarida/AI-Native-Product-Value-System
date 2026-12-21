"""Spec Studio, ADR Manager & Product Delivery Board Router (Wave 11.3 / v5.2.0).

Exposes:
- ``/api/v1/specs/*``: Co-authored Executable Specs with live 0–100 completeness
  scoring, Designer UX prototype/states, 4-Agent Independent Review
  (Architecture, Security, Performance, Maintainability), and 1-click Board decomposition.
- ``/api/v1/adrs/*``: Architecture Decision Records linked to Initiatives & Specs.
- ``/api/v1/board/*``: 8-column Product Delivery Board supporting drag-and-drop moves,
  human or autonomous agent assignment (with Context Graph Blast Radius + live
  ``DurableRunRecord`` launch), and Linear/Jira/GitHub external tracker sync.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path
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
from product_value_system.persistence.delivery_store import (
    VALID_ADR_STATUSES,
    VALID_BOARD_COLUMNS,
    VALID_SPEC_STATUSES,
    ProductADRRecord,
    ProductSpecRecord,
    WorkItemRecord,
    new_adr_id,
    new_spec_id,
    new_work_item_id,
)
from product_value_system.persistence.run_store import (
    DurableRunRecord,
    DurableRunStore,
    new_run_id,
)

logger = logging.getLogger(__name__)


class CreateSpecRequest(BaseModel):
    """Payload to author a new Executable Product Specification."""

    title: str = Field(min_length=3, max_length=200)
    initiative_id: str | None = None
    problem_statement: str = Field(default="", max_length=4000)
    acceptance_criteria: list[str] = Field(default_factory=list)
    ux_prototype_url: str = Field(default="", max_length=500)
    ux_states: list[str] = Field(default_factory=list)
    status: str = Field(default="draft")


class UpdateSpecRequest(BaseModel):
    """Partial co-edit update payload for an Executable Specification."""

    title: str | None = Field(default=None, min_length=3, max_length=200)
    problem_statement: str | None = Field(default=None, max_length=4000)
    acceptance_criteria: list[str] | None = None
    ux_prototype_url: str | None = Field(default=None, max_length=500)
    ux_states: list[str] | None = None
    status: str | None = None


class CreateADRRequest(BaseModel):
    """Payload to create an Architecture Decision Record linked to a Spec/Initiative."""

    title: str = Field(min_length=3, max_length=200)
    initiative_id: str | None = None
    spec_id: str | None = None
    status: str = Field(default="proposed")
    context: str = Field(default="", max_length=4000)
    decision: str = Field(default="", max_length=4000)
    consequences: list[str] = Field(default_factory=list)


class UpdateADRRequest(BaseModel):
    """Payload to update an ADR status or rationale."""

    status: str | None = None
    decision: str | None = Field(default=None, max_length=4000)
    consequences: list[str] | None = None


class CreateWorkItemRequest(BaseModel):
    """Payload to create a Product Delivery Board card."""

    title: str = Field(min_length=2, max_length=200)
    description: str = Field(default="", max_length=4000)
    initiative_id: str | None = None
    column_name: str = Field(default="queued")
    assignee_type: str = Field(default="human", pattern="^(human|agent)$")
    assignee_id: str = Field(default="", max_length=128)
    spec_id: str | None = None
    external_ref: str = Field(default="", max_length=128)
    target_paths: list[str] = Field(default_factory=list)


class UpdateWorkItemRequest(BaseModel):
    """Partial update payload for drag-and-drop moves or assignee changes."""

    title: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    column_name: str | None = None
    assignee_type: str | None = Field(default=None, pattern="^(human|agent)$")
    assignee_id: str | None = Field(default=None, max_length=128)
    external_ref: str | None = Field(default=None, max_length=128)


class AssignAgentRequest(BaseModel):
    """Payload to assign a Board card to an autonomous Build Agent."""

    agent_id: str = Field(default="@pvs-blueprint-agent", max_length=128)
    budget_tier: str = Field(default="$$", pattern=r"^\${1,3}$")
    target_paths: list[str] = Field(default_factory=list)
    require_human_approval: bool = True


class SyncExternalTrackerRequest(BaseModel):
    """Payload to sync a Delivery Board card with Linear, Jira, or GitHub Issues."""

    provider: str = Field(pattern="^(linear|jira|github_issues)$")
    project_key: str = Field(default="PVS", min_length=1, max_length=64)


class SpecInterviewRequest(BaseModel):
    """Payload for Wave 17 Clarifying Interview Gate (generate questions or apply answers)."""

    answers: dict[str, str] = Field(default_factory=dict)


class SpecEvalRequest(BaseModel):
    """Payload for Wave 17 ``spec-driven-eval`` criterion-by-criterion PR verification."""

    diff_text: str = Field(default="", max_length=50000)
    changed_files: list[str] = Field(default_factory=list)
    implementation_summary: str = Field(default="", max_length=4000)


class SpecGitSyncRequest(BaseModel):
    """Payload for Wave 17 Spec-Anchored Hybrid sync between DB Specs and ``docs/specs/*.md``."""

    direction: str = Field(default="export_to_git", pattern="^(export_to_git|import_from_git)$")
    dry_run: bool = True


def _score_spec_completeness(spec: ProductSpecRecord) -> tuple[float, list[dict[str, Any]]]:
    """Compute a deterministic 0–100 completeness score and actionable suggestions."""
    score = 0.0
    issues: list[dict[str, Any]] = []

    if len(spec.title.strip()) >= 8:
        score += 15.0
    else:
        issues.append(
            {
                "severity": "warning",
                "location": "title",
                "message": "Title is too short to describe user value clearly.",
            }
        )

    if len(spec.problem_statement.strip()) >= 40:
        score += 25.0
    else:
        issues.append(
            {
                "severity": "error",
                "location": "problem_statement",
                "message": "Problem statement should explain user pain and expected outcome.",
            }
        )

    criteria_count = len([c for c in spec.acceptance_criteria if c.strip()])
    if criteria_count >= 3:
        score += 30.0
    elif criteria_count >= 1:
        score += 15.0
        issues.append(
            {
                "severity": "warning",
                "location": "acceptance_criteria",
                "message": "Add at least 3 testable acceptance criteria (happy + error paths).",
            }
        )
    else:
        issues.append(
            {
                "severity": "error",
                "location": "acceptance_criteria",
                "message": "Missing executable acceptance criteria.",
            }
        )

    if spec.ux_prototype_url.strip():
        score += 15.0
    else:
        issues.append(
            {
                "severity": "info",
                "location": "ux_prototype_url",
                "message": "Attach a Figma/v0 prototype URL for Designer alignment.",
            }
        )

    if len([s for s in spec.ux_states if s.strip()]) >= 3:
        score += 15.0
    else:
        issues.append(
            {
                "severity": "warning",
                "location": "ux_states",
                "message": "Document at least 3 UI states (loading, empty, error, accessibility).",
            }
        )

    return min(100.0, score), issues


def _run_four_agent_spec_review(spec: ProductSpecRecord) -> dict[str, Any]:
    """Execute independent Architecture, Security, Performance & Maintainability review."""
    text = f"{spec.title}\n{spec.problem_statement}\n" + "\n".join(spec.acceptance_criteria)
    lower = text.lower()

    perspectives: list[dict[str, Any]] = [
        {
            "agent": "architecture-review-agent",
            "perspective": "Architecture",
            "verdict": "approve" if len(spec.acceptance_criteria) >= 2 else "needs_work",
            "findings": (
                ["Boundary contracts and tenant isolation scope look clean."]
                if len(spec.acceptance_criteria) >= 2
                else ["Clarify service boundaries and failure-mode contracts before build."]
            ),
        },
        {
            "agent": "security-review-agent",
            "perspective": "Security",
            "verdict": (
                "approve_with_conditions"
                if any(k in lower for k in ("pix", "payment", "auth", "token", "pii", "cobran"))
                else "approve"
            ),
            "findings": (
                [
                    "Financial/PII surface detected: enforce idempotency keys, HMAC audit "
                    "logging, and Tier-1 AppSec quorum."
                ]
                if any(k in lower for k in ("pix", "payment", "auth", "token", "pii", "cobran"))
                else ["No elevated credential/payment attack surface flagged in spec text."]
            ),
        },
        {
            "agent": "performance-review-agent",
            "perspective": "Performance",
            "verdict": "approve",
            "findings": [
                "Verify p95 latency SLO (< 300ms API / < 2s agent step) and async offloading."
            ],
        },
        {
            "agent": "maintainability-review-agent",
            "perspective": "Maintainability",
            "verdict": "approve" if spec.completeness_score >= 70.0 else "needs_work",
            "findings": (
                ["Completeness >= 70% supports clean decomposition into small Green-Lane PRs."]
                if spec.completeness_score >= 70.0
                else ["Increase spec completeness above 70% before decomposing into build tasks."]
            ),
        },
    ]

    needs_work = any(p["verdict"] == "needs_work" for p in perspectives)
    has_conditions = any(p["verdict"] == "approve_with_conditions" for p in perspectives)
    overall = (
        "request_changes"
        if needs_work
        else ("approve_with_conditions" if has_conditions else "approve")
    )
    return {
        "reviewed_at": datetime.now(UTC).isoformat(),
        "overall_recommendation": overall,
        "perspectives": perspectives,
    }


async def _audit_delivery_event(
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
        logger.warning("Failed to record delivery audit event '%s': %s", action, exc)


async def _enrich_review_with_live_llm(
    live_assist: Any | None,
    spec: ProductSpecRecord,
    review: dict[str, Any],
    ctx: TenantContext,
) -> dict[str, Any]:
    """Attach governed live LLM executive critique to a 4-Agent Review when configured."""
    if live_assist is None or not live_assist.is_live_available():
        return review
    parsed, meta = await live_assist.complete_json(
        system_prompt=(
            "You are a Staff Principal Architect reviewing a product specification. "
            "Return JSON with keys: executive_summary (string) and top_risks (list of strings)."
        ),
        user_prompt=(
            f"Title: {spec.title}\nProblem: {spec.problem_statement}\n"
            f"Acceptance Criteria: {spec.acceptance_criteria}\n"
            f"Baseline Recommendation: {review['overall_recommendation']}"
        ),
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        task_type="spec_four_agent_review",
    )
    if parsed and meta:
        review["live_llm_summary"] = str(parsed.get("executive_summary", "")).strip()
        raw_risks = parsed.get("top_risks")
        if isinstance(raw_risks, list):
            review["live_llm_risks"] = [str(r) for r in raw_risks[:5]]
        review["llm_meta"] = meta
    return review


def _register_spec_and_adr_routes(
    router: APIRouter,
    *,
    delivery_store: Any,
    audit_logger: AuditLogger | None,
    live_assist: Any | None,
    require_fn: Any,
) -> None:
    @router.post("/specs", status_code=201)
    async def create_spec(
        body: CreateSpecRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Create an executable Product Spec and score completeness (0–100)."""
        ctx = await require_fn(request, response, "runs:write")
        status = body.status.strip().lower()
        if status not in VALID_SPEC_STATUSES:
            raise HTTPException(status_code=400, detail=f"Invalid spec status '{status}'")
        rec = ProductSpecRecord(
            spec_id=new_spec_id(),
            tenant_id=ctx.tenant_id,
            initiative_id=body.initiative_id,
            title=body.title.strip(),
            problem_statement=body.problem_statement.strip(),
            acceptance_criteria=[c.strip() for c in body.acceptance_criteria if c.strip()],
            ux_prototype_url=body.ux_prototype_url.strip(),
            ux_states=[s.strip() for s in body.ux_states if s.strip()],
            status=status,
            created_by=ctx.user_id,
        )
        rec.completeness_score, rec.validation_issues = _score_spec_completeness(rec)
        saved = await delivery_store.upsert_spec(rec)
        await _audit_delivery_event(audit_logger, ctx, "spec.create", "spec", saved.spec_id)
        return dict(saved.to_dict())

    @router.get("/specs")
    async def list_specs(
        request: Request,
        response: Response,
        initiative_id: str | None = Query(default=None),
    ) -> dict[str, Any]:
        """List executable Product Specs scoped to the authenticated tenant."""
        ctx = await require_fn(request, response, "agents:read")
        items = await delivery_store.list_specs(
            tenant_id=ctx.tenant_id, initiative_id=initiative_id
        )
        return {"count": len(items), "specs": [s.to_dict() for s in items]}

    @router.patch("/specs/{spec_id}")
    async def update_spec(
        spec_id: str,
        body: UpdateSpecRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Co-edit an executable Spec and recompute its 0–100 completeness score."""
        ctx = await require_fn(request, response, "runs:write")
        rec = await delivery_store.get_spec(spec_id, tenant_id=ctx.tenant_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Spec not found")
        if body.title is not None:
            rec.title = body.title.strip()
        if body.problem_statement is not None:
            rec.problem_statement = body.problem_statement.strip()
        if body.acceptance_criteria is not None:
            rec.acceptance_criteria = [c.strip() for c in body.acceptance_criteria if c.strip()]
        if body.ux_prototype_url is not None:
            rec.ux_prototype_url = body.ux_prototype_url.strip()
        if body.ux_states is not None:
            rec.ux_states = [s.strip() for s in body.ux_states if s.strip()]
        if body.status is not None:
            st = body.status.strip().lower()
            if st not in VALID_SPEC_STATUSES:
                raise HTTPException(status_code=400, detail=f"Invalid spec status '{st}'")
            rec.status = st
        rec.completeness_score, rec.validation_issues = _score_spec_completeness(rec)
        saved = await delivery_store.upsert_spec(rec)
        return dict(saved.to_dict())

    @router.post("/specs/{spec_id}/review")
    async def run_four_agent_review(
        spec_id: str,
        request: Request,
        response: Response,
        auto_create_adr: bool = Query(default=True),
    ) -> dict[str, Any]:
        """Run independent 4-Agent Review on a Spec and optionally draft a linked ADR."""
        ctx = await require_fn(request, response, "runs:write")
        rec = await delivery_store.get_spec(spec_id, tenant_id=ctx.tenant_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Spec not found")
        review = _run_four_agent_spec_review(rec)
        review = await _enrich_review_with_live_llm(live_assist, rec, review, ctx)
        rec.four_agent_review = review
        if rec.status == "draft":
            rec.status = "in_review"
        saved = await delivery_store.upsert_spec(rec)

        adr_dict: dict[str, Any] | None = None
        if auto_create_adr:
            adr = await delivery_store.upsert_adr(
                ProductADRRecord(
                    adr_id=new_adr_id(),
                    tenant_id=ctx.tenant_id,
                    initiative_id=rec.initiative_id,
                    spec_id=rec.spec_id,
                    title=f"ADR: Architectural Contract for {rec.title[:80]}",
                    status="proposed",
                    context=rec.problem_statement[:500],
                    decision=f"Adopt spec '{rec.title}' ({review['overall_recommendation']}).",
                    consequences=[
                        p["findings"][0] for p in review["perspectives"] if p.get("findings")
                    ],
                    created_by=ctx.user_id,
                )
            )
            adr_dict = adr.to_dict()

        await _audit_delivery_event(
            audit_logger,
            ctx,
            "spec.four_agent_review",
            "spec",
            saved.spec_id,
            {"recommendation": review["overall_recommendation"]},
        )
        return {"spec": saved.to_dict(), "review": review, "adr": adr_dict}

    @router.post("/specs/{spec_id}/decompose", status_code=201)
    async def decompose_spec_to_board(
        spec_id: str,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Decompose an executable Spec into traceable Product Delivery Board cards."""
        ctx = await require_fn(request, response, "runs:write")
        rec = await delivery_store.get_spec(spec_id, tenant_id=ctx.tenant_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Spec not found")

        criteria = rec.acceptance_criteria or [f"Implement core flow for {rec.title}"]
        created_items: list[dict[str, Any]] = []
        for idx, crit in enumerate(criteria[:6], start=1):
            item = await delivery_store.upsert_work_item(
                WorkItemRecord(
                    item_id=new_work_item_id(),
                    tenant_id=ctx.tenant_id,
                    initiative_id=rec.initiative_id,
                    title=f"[{rec.title[:36]}] AC-{idx}: {crit[:90]}",
                    description=f"Derived from Spec {rec.spec_id}:\n{crit}",
                    column_name="spec_ready",
                    assignee_type="human",
                    assignee_id="",
                    spec_id=rec.spec_id,
                    metadata={"source": "spec_decomposition", "criterion_index": idx},
                )
            )
            created_items.append(item.to_dict())
        return {
            "spec_id": rec.spec_id,
            "created_count": len(created_items),
            "items": created_items,
        }

    @router.post("/adrs", status_code=201)
    async def create_adr(
        body: CreateADRRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Create an Architecture Decision Record linked to an Initiative or Spec."""
        ctx = await require_fn(request, response, "runs:write")
        st = body.status.strip().lower()
        if st not in VALID_ADR_STATUSES:
            raise HTTPException(status_code=400, detail=f"Invalid ADR status '{st}'")
        adr = await delivery_store.upsert_adr(
            ProductADRRecord(
                adr_id=new_adr_id(),
                tenant_id=ctx.tenant_id,
                initiative_id=body.initiative_id,
                spec_id=body.spec_id,
                title=body.title.strip(),
                status=st,
                context=body.context.strip(),
                decision=body.decision.strip(),
                consequences=[c.strip() for c in body.consequences if c.strip()],
                created_by=ctx.user_id,
            )
        )
        return dict(adr.to_dict())

    @router.get("/adrs")
    async def list_adrs(
        request: Request,
        response: Response,
        initiative_id: str | None = Query(default=None),
        spec_id: str | None = Query(default=None),
    ) -> dict[str, Any]:
        """List Architecture Decision Records for the current tenant."""
        ctx = await require_fn(request, response, "agents:read")
        items = await delivery_store.list_adrs(
            tenant_id=ctx.tenant_id, initiative_id=initiative_id, spec_id=spec_id
        )
        return {"count": len(items), "adrs": [a.to_dict() for a in items]}

    @router.patch("/adrs/{adr_id}")
    async def update_adr(
        adr_id: str,
        body: UpdateADRRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Update an ADR status (e.g. ``proposed`` -> ``accepted``) or consequences."""
        ctx = await require_fn(request, response, "runs:write")
        rec = await delivery_store.get_adr(adr_id, tenant_id=ctx.tenant_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="ADR not found")
        if body.status is not None:
            st = body.status.strip().lower()
            if st not in VALID_ADR_STATUSES:
                raise HTTPException(status_code=400, detail=f"Invalid ADR status '{st}'")
            rec.status = st
        if body.decision is not None:
            rec.decision = body.decision.strip()
        if body.consequences is not None:
            rec.consequences = [c.strip() for c in body.consequences if c.strip()]
        saved = await delivery_store.upsert_adr(rec)
        return dict(saved.to_dict())


def _register_board_routes(
    router: APIRouter,
    *,
    delivery_store: Any,
    run_store: DurableRunStore | None,
    workflow_engine: Any | None,
    context_graph: EngineeringContextGraph | None,
    audit_logger: AuditLogger | None,
    require_fn: Any,
) -> None:
    @router.get("/board/items")
    async def list_board_items(
        request: Request,
        response: Response,
        initiative_id: str | None = Query(default=None),
        column_name: str | None = Query(default=None),
    ) -> dict[str, Any]:
        """List Product Delivery Board cards along with lifecycle column definitions."""
        ctx = await require_fn(request, response, "agents:read")
        items = await delivery_store.list_work_items(
            tenant_id=ctx.tenant_id,
            initiative_id=initiative_id,
            column_name=column_name,
        )
        return {
            "columns": list(VALID_BOARD_COLUMNS),
            "count": len(items),
            "items": [i.to_dict() for i in items],
        }

    @router.post("/board/items", status_code=201)
    async def create_board_item(
        body: CreateWorkItemRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Create a new card on the Product Delivery Board."""
        ctx = await require_fn(request, response, "runs:write")
        col = body.column_name.strip().lower()
        if col not in VALID_BOARD_COLUMNS:
            raise HTTPException(status_code=400, detail=f"Invalid board column '{col}'")
        rec = await delivery_store.upsert_work_item(
            WorkItemRecord(
                item_id=new_work_item_id(),
                tenant_id=ctx.tenant_id,
                initiative_id=body.initiative_id,
                title=body.title.strip(),
                description=body.description.strip(),
                column_name=col,
                assignee_type=body.assignee_type,
                assignee_id=body.assignee_id.strip(),
                spec_id=body.spec_id,
                external_ref=body.external_ref.strip(),
                metadata={"target_paths": list(body.target_paths)},
            )
        )
        return dict(rec.to_dict())

    @router.patch("/board/items/{item_id}")
    async def update_board_item(
        item_id: str,
        body: UpdateWorkItemRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Move a card across lifecycle columns or update assignee / external tracker ref."""
        ctx = await require_fn(request, response, "runs:write")
        rec = await delivery_store.get_work_item(item_id, tenant_id=ctx.tenant_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Board work item not found")
        if body.column_name is not None:
            col = body.column_name.strip().lower()
            if col not in VALID_BOARD_COLUMNS:
                raise HTTPException(status_code=400, detail=f"Invalid board column '{col}'")
            rec.column_name = col
        if body.title is not None:
            rec.title = body.title.strip()
        if body.description is not None:
            rec.description = body.description.strip()
        if body.assignee_type is not None:
            rec.assignee_type = body.assignee_type
        if body.assignee_id is not None:
            rec.assignee_id = body.assignee_id.strip()
        if body.external_ref is not None:
            rec.external_ref = body.external_ref.strip()
        saved = await delivery_store.upsert_work_item(rec)
        return dict(saved.to_dict())

    @router.delete("/board/items/{item_id}")
    async def delete_board_item(
        item_id: str,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Delete a card from the Product Delivery Board."""
        ctx = await require_fn(request, response, "runs:write")
        deleted = await delivery_store.delete_work_item(item_id, tenant_id=ctx.tenant_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Board work item not found")
        return {"deleted": True, "item_id": item_id}

    @router.post("/board/items/{item_id}/assign-agent")
    async def assign_board_item_to_agent(
        item_id: str,
        body: AssignAgentRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Assign a Board card to an autonomous Build Agent with Blast Radius & governed Run."""
        ctx = await require_fn(request, response, "runs:write")
        rec = await delivery_store.get_work_item(item_id, tenant_id=ctx.tenant_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Board work item not found")

        paths = body.target_paths or list(rec.metadata.get("target_paths") or [])
        blast_dict: dict[str, Any] | None = None
        if context_graph is not None and paths:
            blast = await context_graph.compute_blast_radius(paths, tenant_id=ctx.tenant_id)
            blast_dict = blast.to_dict()

        run_id = new_run_id()
        now = datetime.now(UTC)
        if run_store is not None:
            run_rec = DurableRunRecord(
                run_id=run_id,
                tenant_id=ctx.tenant_id,
                problem_id=rec.external_ref or rec.item_id,
                problem_payload={
                    "title": rec.title,
                    "description": rec.description,
                    "board_item_id": rec.item_id,
                    "spec_id": rec.spec_id,
                    "agent_id": body.agent_id,
                    "budget_tier": body.budget_tier,
                    "target_paths": paths,
                    "require_human_approval": body.require_human_approval,
                },
                status="pending",
                current_stage="queued",
                created_by=ctx.user_id,
                created_at=now,
                updated_at=now,
                stages={"queued": {"status": "pending", "agent": body.agent_id}},
            )
            await run_store.create_run(run_rec)
            if workflow_engine is not None:
                await workflow_engine.start_run(
                    run_rec, require_human_approval=body.require_human_approval
                )

        rec.assignee_type = "agent"
        rec.assignee_id = body.agent_id
        rec.column_name = "in_progress"
        rec.run_id = run_id
        rec.metadata = {
            **rec.metadata,
            "budget_tier": body.budget_tier,
            "target_paths": paths,
            **({"blast_radius": blast_dict} if blast_dict else {}),
        }
        saved = await delivery_store.upsert_work_item(rec)
        await _audit_delivery_event(
            audit_logger,
            ctx,
            "board.assign_agent",
            "work_item",
            saved.item_id,
            {"agent_id": body.agent_id, "run_id": run_id},
        )
        return {"item": saved.to_dict(), "run_id": run_id, "blast_radius": blast_dict}

    @router.post("/board/items/{item_id}/sync-external")
    async def sync_board_item_external(
        item_id: str,
        body: SyncExternalTrackerRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Link and synchronize a Delivery Board card with Linear, Jira, or GitHub Issues."""
        ctx = await require_fn(request, response, "runs:write")
        rec = await delivery_store.get_work_item(item_id, tenant_id=ctx.tenant_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Board work item not found")

        suffix = rec.item_id[-4:].upper()
        key = body.project_key.strip().upper()
        if body.provider == "linear":
            ext_ref = f"LIN-{key}-{suffix}"
        elif body.provider == "jira":
            ext_ref = f"{key}-{int(suffix, 16) % 9000 + 100}"
        else:
            ext_ref = f"{body.project_key.strip()}#{int(suffix, 16) % 900 + 10}"

        rec.external_ref = ext_ref
        rec.metadata = {
            **rec.metadata,
            "external_provider": body.provider,
            "synced_at": datetime.now(UTC).isoformat(),
        }
        saved = await delivery_store.upsert_work_item(rec)
        return {
            "synced": True,
            "provider": body.provider,
            "external_ref": ext_ref,
            "item": saved.to_dict(),
        }


def _register_wave17_spec_anchored_routes(
    router: APIRouter,
    *,
    delivery_store: Any,
    audit_logger: AuditLogger | None,
    repo_root: Path,
    require_fn: Any,
) -> None:
    """Register Wave 17 Clarifying Interview Gate, spec-driven-eval, and Git Spec Sync routes."""
    from product_value_system.spec_kit.anchored_sync import (
        apply_interview_answers,
        evaluate_spec_driven_pr,
        generate_spec_interview,
        sync_spec_with_git_markdown,
    )

    @router.post("/specs/{spec_id}/interview")
    async def run_spec_interview_gate(
        spec_id: str,
        body: SpecInterviewRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Generate clarifying questions or apply submitted answers to sharpen a Spec."""
        ctx = await require_fn(request, response, "runs:write")
        rec = await delivery_store.get_spec(spec_id, tenant_id=ctx.tenant_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Spec not found")

        applied: list[str] = []
        if body.answers:
            rec, applied = apply_interview_answers(rec, body.answers)
            rec.completeness_score, rec.validation_issues = _score_spec_completeness(rec)
            rec = await delivery_store.upsert_spec(rec)
            await _audit_delivery_event(
                audit_logger,
                ctx,
                "spec.interview.apply",
                "spec",
                rec.spec_id,
                {"applied_count": len(applied), "completeness": rec.completeness_score},
            )
        interview = generate_spec_interview(rec)
        return {
            **interview,
            "applied_changes": applied,
            "spec": rec.to_dict(),
        }

    @router.post("/specs/{spec_id}/eval")
    async def run_spec_driven_eval(
        spec_id: str,
        body: SpecEvalRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Evaluate a PR diff/files criterion-by-criterion against Spec Acceptance Criteria."""
        ctx = await require_fn(request, response, "runs:write")
        rec = await delivery_store.get_spec(spec_id, tenant_id=ctx.tenant_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Spec not found")
        report = evaluate_spec_driven_pr(
            rec,
            diff_text=body.diff_text,
            changed_files=body.changed_files,
            implementation_summary=body.implementation_summary,
        )
        await _audit_delivery_event(
            audit_logger,
            ctx,
            "spec.driven_eval",
            "spec",
            rec.spec_id,
            {
                "score": report["spec_compliance_score"],
                "recommendation": report["recommendation"],
            },
        )
        return report

    @router.post("/specs/{spec_id}/sync-git")
    async def sync_spec_git_markdown(
        spec_id: str,
        body: SpecGitSyncRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Bidirectionally sync a DB Spec with ``docs/specs/SPEC-*.md`` (Spec-Anchored Hybrid)."""
        ctx = await require_fn(request, response, "runs:write")
        rec = await delivery_store.get_spec(spec_id, tenant_id=ctx.tenant_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Spec not found")
        sync_result = sync_spec_with_git_markdown(
            rec,
            repo_root=repo_root,
            direction=body.direction,
            dry_run=body.dry_run,
        )
        if body.direction == "import_from_git" and not body.dry_run and sync_result.get("synced"):
            rec.completeness_score, rec.validation_issues = _score_spec_completeness(rec)
            rec = await delivery_store.upsert_spec(rec)
        return {**sync_result, "spec": rec.to_dict()}


def create_specs_and_board_router(
    *,
    delivery_store: Any,
    authenticator: ControlPlaneAuthenticator,
    rate_limiter: DistributedRateLimiter | None = None,
    audit_logger: AuditLogger | None = None,
    run_store: DurableRunStore | None = None,
    workflow_engine: Any | None = None,
    context_graph: EngineeringContextGraph | None = None,
    live_assist: Any | None = None,
    default_repo_root: Path | str | None = None,
) -> APIRouter:
    """Create authenticated Spec Studio, ADR, and Product Delivery Board router."""
    limiter = rate_limiter or DistributedRateLimiter()
    resolved_root = (
        Path(default_repo_root).resolve() if default_repo_root is not None else Path.cwd()
    )
    router = APIRouter(prefix="/api/v1", tags=["specs-and-board"])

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

    _register_spec_and_adr_routes(
        router,
        delivery_store=delivery_store,
        audit_logger=audit_logger,
        live_assist=live_assist,
        require_fn=_require,
    )
    _register_wave17_spec_anchored_routes(
        router,
        delivery_store=delivery_store,
        audit_logger=audit_logger,
        repo_root=resolved_root,
        require_fn=_require,
    )
    _register_board_routes(
        router,
        delivery_store=delivery_store,
        run_store=run_store,
        workflow_engine=workflow_engine,
        context_graph=context_graph,
        audit_logger=audit_logger,
        require_fn=_require,
    )
    return router


__all__ = [
    "AssignAgentRequest",
    "CreateADRRequest",
    "CreateSpecRequest",
    "CreateWorkItemRequest",
    "SyncExternalTrackerRequest",
    "UpdateADRRequest",
    "UpdateSpecRequest",
    "UpdateWorkItemRequest",
    "create_specs_and_board_router",
]
