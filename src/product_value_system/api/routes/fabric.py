"""Control Plane AI Fabric router mounted under ``/api/v1/fabric`` (Wave 9.3 / v5.0.0).

Exposes Factory Config as Code, Engineering Context Graph indexing/querying/blast
radius, Loop 3 Read-Only AI Review Harness + developer feedback, and Loop 4
commit-SHA-bound Green Lane evaluation behind the unified Control Plane auth,
distributed rate limiter, and HMAC-chained audit trail.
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
from product_value_system.fabric.config_as_code import FactoryConfigLoader
from product_value_system.fabric.context_xray import ContextXRayBuilder
from product_value_system.fabric.green_lane import (
    GreenLaneEngine,
    GreenLaneInput,
)
from product_value_system.fabric.initializer import (
    FactoryInitializer,
    load_or_synthesize_factory_blueprint,
)
from product_value_system.fabric.readiness import RepositoryReadinessGrader
from product_value_system.fabric.review_harness import ReadOnlyReviewHarness

logger = logging.getLogger(__name__)


class ContextIndexRequest(BaseModel):
    """Request payload for full or incremental Engineering Context Graph indexing."""

    repo_root: str | None = None
    changed_files: list[str] = Field(default_factory=list)


class BlastRadiusRequest(BaseModel):
    """Request payload for computing Context Graph blast radius over changed files."""

    changed_files: list[str] = Field(min_length=1)
    max_hops: int = Field(default=2, ge=1, le=6)


class ReviewPRRequest(BaseModel):
    """Request payload for executing Loop 3 Read-Only AI Review Harness on PR patches."""

    repo: str = Field(min_length=1)
    pr_number: int = Field(ge=1)
    commit_sha: str = Field(min_length=4)
    file_patches: dict[str, str] = Field(default_factory=dict)


class ReviewFeedbackRequest(BaseModel):
    """Developer ``up``/``down`` vote on a review finding to prune noisy rules."""

    finding_id: str = Field(min_length=1)
    rule_id: str = Field(min_length=1)
    vote: str = Field(pattern="^(up|down)$")
    comment: str = ""


class GreenLaneEvaluateRequest(BaseModel):
    """Request payload for commit-SHA-bound Loop 4 Green Lane evaluation."""

    repo: str = Field(min_length=1)
    pr_number: int = Field(ge=1)
    commit_sha: str = Field(min_length=1)
    ci_passed: bool = True
    changed_lines: int = Field(default=0, ge=0)
    repo_tier: str = Field(default="tier-2")
    changed_files: list[str] = Field(default_factory=list)
    file_patches: dict[str, str] = Field(default_factory=dict)
    security_clean: bool = True
    secrets_found: int = Field(default=0, ge=0)
    owasp_violations: list[str] = Field(default_factory=list)


class FactoryInitRequest(BaseModel):
    """Request payload for Zero-FDE ``pvs init --factory`` preview or scaffold."""

    dry_run: bool = True
    force: bool = False


class ReadinessScanRequest(BaseModel):
    """Request payload for 7-pillar Repository Agent Readiness scan & Catalog/Board sync."""

    sync_catalog: bool = True
    entity_identifier: str = Field(default="pvs-core-repo", min_length=1, max_length=128)
    create_board_items: bool = False


async def _emit_fabric_audit(
    audit_logger: AuditLogger | None,
    ctx: TenantContext,
    action: str,
    resource_type: str,
    resource_id: str,
    result: str = "success",
    metadata: dict[str, Any] | None = None,
) -> None:
    """Emit tamper-evident HMAC audit event for an AI Fabric control-plane action."""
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
                result=result,
                metadata={"tenant_id": ctx.tenant_id, **dict(metadata or {})},
            )
        )
    except Exception as exc:
        logger.warning("Failed to write fabric audit event '%s': %s", action, exc)


def _split_csv_paths(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [p.strip() for p in raw.split(",") if p.strip()]


async def _sync_readiness_to_catalog_and_board(
    *,
    report: Any,
    tenant_id: str,
    entity_identifier: str,
    sync_catalog: bool,
    create_board_items: bool,
    idp_store: Any | None,
    delivery_store: Any | None,
) -> tuple[bool, list[str]]:
    """Optionally sync Agent Readiness metrics to Catalog and create Board remediation items."""
    catalog_synced = False
    if sync_catalog and idp_store is not None:
        await idp_store.ensure_seeded(tenant_id)
        ent = await idp_store.get_entity("repository", entity_identifier, tenant_id=tenant_id)
        if ent is not None:
            ent.properties["agent_readiness_score"] = report.overall_score
            ent.properties["agent_readiness_level"] = report.maturity_level
            ent.properties["has_agents_md"] = any(
                "AGENTS.md" in ev
                for p in report.pillars
                if p.pillar_id == "docs_and_context"
                for ev in p.evidence
            )
            ent.properties["has_factory_yaml"] = any(
                "factory.yaml" in ev or "Factory as Code" in ev
                for p in report.pillars
                if p.pillar_id == "docs_and_context"
                for ev in p.evidence
            )
            await idp_store.upsert_entity(ent)
            catalog_synced = True

    created_ids: list[str] = []
    if create_board_items and delivery_store is not None:
        from product_value_system.persistence.delivery_store import (
            WorkItemRecord,
            new_work_item_id,
        )

        for rem in report.remediation_actions[:5]:
            card = await delivery_store.upsert_work_item(
                WorkItemRecord(
                    item_id=new_work_item_id(),
                    tenant_id=tenant_id,
                    title=f"[Readiness/{rem.get('priority', 'P1')}] {rem.get('title', '')}",
                    description=(
                        f"Agent Readiness remediation for pillar '{rem.get('pillar', '')}' "
                        f"(score={rem.get('current_pillar_score', 0)}/100)."
                    ),
                    column_name="queued",
                    assignee_type="human",
                    metadata={"source": "agent_readiness", **rem},
                )
            )
            created_ids.append(card.item_id)
    return catalog_synced, created_ids


def _register_wave16_factory_routes(
    router: APIRouter,
    *,
    repo_root: Path,
    loader: FactoryConfigLoader,
    graph: EngineeringContextGraph,
    audit_logger: AuditLogger | None,
    idp_store: Any | None,
    delivery_store: Any | None,
    run_store: Any | None,
    mcp_server: Any | None,
    require_fn: Any,
) -> None:
    """Register Wave 16 Blueprint, Zero-FDE Init, Agent Readiness, and Context X-Ray routes."""
    readiness_grader = RepositoryReadinessGrader()
    initializer = FactoryInitializer()
    xray_builder = ContextXRayBuilder(config_loader=loader)

    @router.get("/blueprint")
    async def get_factory_blueprint(request: Request, response: Response) -> dict[str, Any]:
        """Return ``factory.yaml`` Open Factory Spec, visual Blueprint DAG graph & AI Playbooks."""
        await require_fn(request, response, "agents:read")
        return load_or_synthesize_factory_blueprint(repo_root)

    @router.post("/init")
    async def run_zero_fde_factory_init(
        body: FactoryInitRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Scan repository stack and preview (or write) Zero-FDE factory configuration files."""
        ctx = await require_fn(request, response, "runs:write")
        result = initializer.run(repo_root, dry_run=body.dry_run, force=body.force)
        await _emit_fabric_audit(
            audit_logger,
            ctx,
            action="fabric.init",
            resource_type="repository",
            resource_id=repo_root.name,
            metadata={"dry_run": body.dry_run, "files_written": list(result.files_written)},
        )
        return result.to_dict()

    @router.post("/readiness/scan")
    async def scan_repository_readiness(
        body: ReadinessScanRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Grade repository across 7 Agent Readiness pillars and optionally sync Catalog/Board."""
        ctx = await require_fn(request, response, "runs:write")
        report = readiness_grader.grade(repo_root)
        catalog_synced, created_items = await _sync_readiness_to_catalog_and_board(
            report=report,
            tenant_id=ctx.tenant_id,
            entity_identifier=body.entity_identifier,
            sync_catalog=body.sync_catalog,
            create_board_items=body.create_board_items,
            idp_store=idp_store,
            delivery_store=delivery_store,
        )
        await _emit_fabric_audit(
            audit_logger,
            ctx,
            action="fabric.readiness.scan",
            resource_type="repository",
            resource_id=body.entity_identifier,
            metadata={
                "overall_score": report.overall_score,
                "maturity_level": report.maturity_level,
                "catalog_synced": catalog_synced,
            },
        )
        return {
            **report.to_dict(),
            "catalog_synced": catalog_synced,
            "created_board_items": created_items,
        }

    @router.get("/xray")
    async def get_context_xray(
        request: Request,
        response: Response,
        paths: str | None = Query(default=None),
        q: str = Query(default=""),
        run_id: str | None = Query(default=None),
    ) -> dict[str, Any]:
        """Return transparent Context X-Ray Manifest and real-USD Cost-per-PR breakdown."""
        ctx = await require_fn(request, response, "agents:read")
        run_rec = None
        if run_id and run_store is not None:
            run_rec = await run_store.get_run(run_id, tenant_id=ctx.tenant_id)
            if run_rec is None:
                raise HTTPException(status_code=404, detail="Run not found for Context X-Ray")
        report = await xray_builder.build(
            repo_root=repo_root,
            tenant_id=ctx.tenant_id,
            paths=_split_csv_paths(paths),
            query=q,
            context_graph=graph,
            mcp_server=mcp_server,
            run_record=run_rec,
        )
        return report.to_dict()


def create_fabric_router(
    *,
    authenticator: ControlPlaneAuthenticator,
    rate_limiter: DistributedRateLimiter | None = None,
    audit_logger: AuditLogger | None = None,
    context_graph: EngineeringContextGraph | None = None,
    config_loader: FactoryConfigLoader | None = None,
    review_harness: ReadOnlyReviewHarness | None = None,
    green_lane_engine: GreenLaneEngine | None = None,
    default_repo_root: Path | str | None = None,
    idp_store: Any | None = None,
    delivery_store: Any | None = None,
    run_store: Any | None = None,
    mcp_server: Any | None = None,
) -> APIRouter:
    """Create the authenticated ``/api/v1/fabric`` AI Fabric control-plane router."""
    limiter = rate_limiter or DistributedRateLimiter()
    graph = context_graph or EngineeringContextGraph()
    loader = config_loader or FactoryConfigLoader()
    harness = review_harness or ReadOnlyReviewHarness(config_loader=loader)
    green_lane = green_lane_engine or GreenLaneEngine()
    repo_root = Path(default_repo_root).resolve() if default_repo_root is not None else Path.cwd()

    router = APIRouter(prefix="/api/v1/fabric", tags=["ai-fabric"])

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

    @router.get("/config")
    async def get_factory_config(
        request: Request,
        response: Response,
        paths: str | None = Query(default=None),
    ) -> dict[str, Any]:
        """Return repository Factory Config as Code, optionally resolved for ``paths``."""
        await _require(request, response, "agents:read")
        cfg = loader.load(repo_root)
        payload = cfg.to_dict()
        selected_paths = _split_csv_paths(paths)
        if selected_paths:
            payload["resolved"] = cfg.resolve_for_paths(selected_paths).to_dict()
        return payload

    @router.get("/skills")
    async def list_factory_skills(request: Request, response: Response) -> dict[str, Any]:
        """List all procedural skills discovered under ``.pvs/skills/*/SKILL.md``."""
        await _require(request, response, "agents:read")
        cfg = loader.load(repo_root)
        return {
            "count": len(cfg.skills),
            "skills": [skill.to_dict() for skill in cfg.skills],
        }

    @router.post("/context/index")
    async def index_context_graph(
        body: ContextIndexRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Run full or incremental indexing of repository entities into the Context Graph."""
        ctx = await _require(request, response, "runs:write")
        target_root = repo_root
        if body.repo_root:
            candidate = Path(body.repo_root).resolve()
            if not candidate.is_dir():
                raise HTTPException(status_code=400, detail="repo_root directory does not exist")
            target_root = candidate

        if body.changed_files:
            summary = await graph.index_changed_files(
                target_root, body.changed_files, tenant_id=ctx.tenant_id
            )
        else:
            summary = await graph.index_repository(target_root, tenant_id=ctx.tenant_id)
        await _emit_fabric_audit(
            audit_logger,
            ctx,
            action="fabric.context.index",
            resource_type="context_graph",
            resource_id=str(target_root.name),
            metadata=summary,
        )
        return {"tenant_id": ctx.tenant_id, "index_summary": summary}

    @router.get("/context/query")
    async def query_context_graph(
        request: Request,
        response: Response,
        q: str = Query(default="", min_length=0),
        paths: str | None = Query(default=None),
        max_tokens: int = Query(default=2000, ge=100, le=16000),
    ) -> dict[str, Any]:
        """Query the Engineering Context Graph with a strict token budget."""
        ctx = await _require(request, response, "agents:read")
        subgraph = await graph.query_context(
            q,
            tenant_id=ctx.tenant_id,
            paths=_split_csv_paths(paths),
            max_tokens=max_tokens,
        )
        return {
            **subgraph.to_dict(),
            "markdown": subgraph.render_markdown(),
        }

    @router.post("/context/blast-radius")
    async def compute_context_blast_radius(
        body: BlastRadiusRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Compute transitive dependency blast radius for a set of changed files."""
        ctx = await _require(request, response, "agents:read")
        report = await graph.compute_blast_radius(
            body.changed_files,
            tenant_id=ctx.tenant_id,
            max_hops=body.max_hops,
        )
        return report.to_dict()

    @router.post("/review/pr")
    async def review_pr_harness(
        body: ReviewPRRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Execute the 3-stage Read-Only AI Review Harness strictly on changed diff lines."""
        ctx = await _require(request, response, "runs:write")
        report = await harness.review_pr(
            repo=body.repo,
            pr_number=body.pr_number,
            commit_sha=body.commit_sha,
            file_patches=body.file_patches,
            repo_root=repo_root,
        )
        await _emit_fabric_audit(
            audit_logger,
            ctx,
            action="fabric.review.pr",
            resource_type="github_pr",
            resource_id=f"{body.repo}#{body.pr_number}",
            metadata={
                "commit_sha": body.commit_sha,
                "total_findings": len(report.findings),
                "blocking_findings": report.blocking_count,
            },
        )
        return report.to_dict()

    @router.post("/review/feedback")
    async def record_review_feedback(
        body: ReviewFeedbackRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Record a developer ``up``/``down`` vote against a review rule finding."""
        ctx = await _require(request, response, "runs:write")
        record = harness.record_feedback(
            finding_id=body.finding_id,
            rule_id=body.rule_id,
            vote=body.vote,
            reviewer_id=ctx.user_id,
            comment=body.comment,
        )
        return {"recorded": record.to_dict(), "summary": harness.feedback_summary()}

    @router.get("/review/feedback")
    async def get_review_feedback_summary(
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Return aggregated review rule signal quality and pruning candidates."""
        await _require(request, response, "agents:read")
        return harness.feedback_summary()

    @router.post("/green-lane/evaluate")
    async def evaluate_green_lane(
        body: GreenLaneEvaluateRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Evaluate commit-SHA-bound Green Lane auto-approval for a pull request."""
        ctx = await _require(request, response, "runs:write")
        review_report = None
        if body.file_patches:
            review_report = await harness.review_pr(
                repo=body.repo,
                pr_number=body.pr_number,
                commit_sha=body.commit_sha,
                file_patches=body.file_patches,
                repo_root=repo_root,
            )
        target_files = body.changed_files or sorted(body.file_patches.keys())
        blast = (
            await graph.compute_blast_radius(target_files, tenant_id=ctx.tenant_id)
            if target_files
            else None
        )
        decision = green_lane.evaluate(
            GreenLaneInput(
                repo=body.repo,
                pr_number=body.pr_number,
                commit_sha=body.commit_sha,
                ci_passed=body.ci_passed,
                changed_lines=body.changed_lines,
                repo_tier=body.repo_tier,
                review_report=review_report,
                blast_radius=blast,
                security_clean=body.security_clean,
                secrets_found=body.secrets_found,
                owasp_violations=tuple(body.owasp_violations),
                tenant_id=ctx.tenant_id,
                actor=ctx.user_id,
            )
        )
        await _emit_fabric_audit(
            audit_logger,
            ctx,
            action="fabric.green_lane.evaluate",
            resource_type="github_pr",
            resource_id=f"{body.repo}#{body.pr_number}@{body.commit_sha[:12]}",
            result="success" if decision.approved else "denied",
            metadata={
                "commit_sha": decision.commit_sha,
                "approved": decision.approved,
                "risk_tier": decision.risk_tier,
                "blocking_reasons": list(decision.blocking_reasons),
            },
        )
        return {
            "decision": decision.to_dict(),
            "blast_radius": blast.to_dict() if blast is not None else None,
            "review_report": review_report.to_dict() if review_report is not None else None,
        }

    _register_wave16_factory_routes(
        router,
        repo_root=repo_root,
        loader=loader,
        graph=graph,
        audit_logger=audit_logger,
        idp_store=idp_store,
        delivery_store=delivery_store,
        run_store=run_store,
        mcp_server=mcp_server,
        require_fn=_require,
    )
    return router


__all__ = [
    "BlastRadiusRequest",
    "ContextIndexRequest",
    "FactoryInitRequest",
    "GreenLaneEvaluateRequest",
    "ReadinessScanRequest",
    "ReviewFeedbackRequest",
    "ReviewPRRequest",
    "create_fabric_router",
]
