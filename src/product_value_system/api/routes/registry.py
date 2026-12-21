"""Versioned Skills & Context Tiles Registry + MCP AutoCrawler Console Router (Wave 17 / v5.8.0).

Exposes authenticated, multi-tenant routes under ``/api/v1/registry``:
- ``GET /api/v1/registry/tiles``: list & filter Context Tiles (skill, rule, playbook, library_spec)
- ``POST /api/v1/registry/tiles``: publish a tile (auto-linted + OWASP/secret scanned)
- ``POST /api/v1/registry/tiles/{tile_id}/lint-scan``: run deterministic lint & security scan
- ``POST /api/v1/registry/tiles/{tile_id}/eval``: run empirical Baseline vs. With-Skill Task Eval
- ``GET /api/v1/registry/tiles/{tile_id}/evals``: retrieve empirical eval run history
- ``POST /api/v1/registry/tiles/{tile_id}/install``: preview/install tile + pvs-skills.lock
- ``DELETE /api/v1/registry/tiles/{tile_id}``: remove a tile from tenant registry
- ``GET /api/v1/registry/mcp-tools``: list MCP Gateway + MCPAutoCrawler tools & approval state
- ``POST /api/v1/registry/mcp-tools/crawl``: crawl OpenAPI 3.x spec into pending approval queue
- ``POST /api/v1/registry/mcp-tools/{tool_name}/approve``: owner-approve discovered MCP tool
- ``POST /api/v1/registry/mcp-tools/{tool_name}/revoke``: revoke discovered MCP tool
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
from product_value_system.evaluation.skill_eval import SkillTaskEvaluator
from product_value_system.fabric.skill_registry import (
    VALID_TILE_KINDS,
    SkillTileRecord,
    install_tile_to_repo,
    lint_skill_tile,
    new_tile_id,
    scan_skill_tile_security,
)

logger = logging.getLogger(__name__)

_SAMPLE_OPENAPI_SPEC: dict[str, Any] = {
    "openapi": "3.1.0",
    "info": {"title": "Payments & Billing Internal API", "version": "2.1.0"},
    "paths": {
        "/payments/charges/{charge_id}/refund": {
            "post": {
                "operationId": "refund_charge",
                "summary": "Issue a partial or full idempotent refund for a settled charge",
                "tags": ["payments", "finops"],
                "parameters": [
                    {
                        "name": "charge_id",
                        "in": "path",
                        "required": True,
                        "schema": {"type": "string"},
                    }
                ],
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "properties": {
                                    "amount_cents": {"type": "integer"},
                                    "reason": {"type": "string"},
                                },
                            }
                        }
                    },
                },
            }
        },
        "/billing/invoices/export": {
            "get": {
                "operationId": "export_invoices",
                "summary": "Export tenant monthly billing ledger CSV for FinOps reconciliation",
                "tags": ["billing", "audit"],
                "parameters": [
                    {
                        "name": "month",
                        "in": "query",
                        "required": True,
                        "schema": {"type": "string"},
                    }
                ],
            }
        },
    },
}


class CreateSkillTileRequest(BaseModel):
    """Payload to publish a versioned Skill, Rule, Playbook, or Library Usage-Spec Tile."""

    name: str = Field(min_length=2, max_length=64)
    version: str = Field(default="1.0.0", min_length=5, max_length=32)
    kind: str = Field(default="skill")
    description: str = Field(min_length=10, max_length=400)
    instructions: str = Field(min_length=20, max_length=16000)
    paths: list[str] = Field(default_factory=list)
    triggers: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)


class InstallTileRequest(BaseModel):
    """Payload to preview or install a Context Tile into `.pvs/skills/` and `pvs-skills.lock`."""

    dry_run: bool = True


class CrawlOpenAPIRequest(BaseModel):
    """Payload to auto-discover pending MCP tools from an OpenAPI 3.x specification."""

    namespace: str = Field(default="internal_payments", min_length=2, max_length=48)
    owner: str = Field(default="payments-core", min_length=2, max_length=64)
    base_url: str = Field(default="https://api.internal.corp", max_length=256)
    openapi_spec: dict[str, Any] | None = None


async def _emit_registry_audit(
    audit_logger: AuditLogger | None,
    ctx: TenantContext,
    action: str,
    resource_type: str,
    resource_id: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Emit tamper-evident HMAC audit event for Registry and MCP governance mutations."""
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
        logger.warning("Failed to record registry audit event '%s': %s", action, exc)


def _list_mcp_gateway_tools(mcp_gateway: Any | None) -> dict[str, Any]:
    """Collect platform + auto-discovered MCP tools and pending approval counts."""
    if mcp_gateway is None:
        return {
            "gateway_available": False,
            "pending_count": 0,
            "approved_count": 0,
            "tools": [],
        }

    discovered_map = getattr(mcp_gateway, "_discovered", {}) or {}
    platform_map = getattr(mcp_gateway, "_platform_tools", {}) or {}
    tags_map = getattr(mcp_gateway, "_tool_tags", {}) or {}

    rows: list[dict[str, Any]] = []
    for tool in discovered_map.values():
        rows.append(
            {
                "name": tool.name,
                "description": tool.description,
                "namespace": tool.namespace,
                "owner": tool.owner,
                "source_kind": tool.source_kind,
                "source_ref": tool.source_ref,
                "tags": list(tool.tags),
                "approved": bool(tool.approved),
                "approved_by": tool.approved_by,
                "approved_at": tool.approved_at,
                "category": "auto_discovered",
            }
        )
    for name, tool in platform_map.items():
        if name in discovered_map:
            continue
        rows.append(
            {
                "name": name,
                "description": getattr(tool, "description", ""),
                "namespace": "platform",
                "owner": "platform-core",
                "source_kind": "builtin",
                "source_ref": "pvs-control-plane",
                "tags": list(tags_map.get(name, ())),
                "approved": True,
                "approved_by": "system",
                "approved_at": None,
                "category": "platform",
            }
        )

    rows.sort(key=lambda r: (r["approved"], r["name"]))
    pending_count = sum(1 for r in rows if not r["approved"])
    approved_count = sum(1 for r in rows if r["approved"])
    return {
        "gateway_available": True,
        "pending_count": pending_count,
        "approved_count": approved_count,
        "tools": rows,
    }


def _register_tile_routes(
    router: APIRouter,
    *,
    registry_store: Any,
    evaluator: SkillTaskEvaluator,
    repo_root: Path,
    audit_logger: AuditLogger | None,
    require_fn: Any,
) -> None:
    """Register CRUD, lint/security scan, empirical Task Eval, and install routes for Tiles."""

    @router.get("/tiles")
    async def list_registry_tiles(
        request: Request,
        response: Response,
        kind: str | None = Query(default=None),
        status: str | None = Query(default=None),
        q: str = Query(default="", max_length=120),
    ) -> dict[str, Any]:
        """List versioned Context Tiles with verification & activation telemetry summary."""
        ctx = await require_fn(request, response, "agents:read")
        await registry_store.ensure_seeded(ctx.tenant_id)
        tiles = await registry_store.list_tiles(
            tenant_id=ctx.tenant_id, kind=kind, status=status, query=q
        )
        deltas = [t.last_eval_delta_pct for t in tiles if t.last_eval_delta_pct is not None]
        return {
            "count": len(tiles),
            "summary": {
                "total": len(tiles),
                "verified": sum(1 for t in tiles if t.status == "verified"),
                "quarantined": sum(1 for t in tiles if t.status == "quarantined"),
                "total_activations": sum(t.activation_count for t in tiles),
                "avg_eval_delta_pct": round(sum(deltas) / len(deltas), 1) if deltas else 0.0,
            },
            "tiles": [t.to_dict() for t in tiles],
        }

    @router.post("/tiles", status_code=201)
    async def create_registry_tile(
        body: CreateSkillTileRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Publish a Context Tile; automatically runs linter and OWASP prompt-injection scan."""
        ctx = await require_fn(request, response, "runs:write")
        await registry_store.ensure_seeded(ctx.tenant_id)
        kind = body.kind.strip().lower()
        if kind not in VALID_TILE_KINDS:
            raise HTTPException(status_code=400, detail=f"Invalid tile kind '{kind}'")

        tile = SkillTileRecord(
            tile_id=new_tile_id(),
            tenant_id=ctx.tenant_id,
            name=body.name.strip().lower(),
            version=body.version.strip(),
            kind=kind,
            description=body.description.strip(),
            instructions=body.instructions.strip(),
            paths=[p.strip() for p in body.paths if p.strip()],
            triggers=[t.strip() for t in body.triggers if t.strip()],
            dependencies=[d.strip() for d in body.dependencies if d.strip()],
            tags=[t.strip() for t in body.tags if t.strip()],
            author=ctx.user_id,
        )
        lint = lint_skill_tile(tile)
        scan = scan_skill_tile_security(tile.instructions, tile_name=tile.name)
        tile.lint_score = lint.score
        tile.security_clean = scan.clean
        tile.status = "quarantined" if not scan.clean else "draft"

        saved = await registry_store.upsert_tile(tile)
        await _emit_registry_audit(
            audit_logger,
            ctx,
            action="registry.tile.publish",
            resource_type="skill_tile",
            resource_id=saved.tile_id,
            metadata={"name": saved.name, "status": saved.status, "security_clean": scan.clean},
        )
        return {
            "tile": saved.to_dict(),
            "lint": lint.to_dict(),
            "security_scan": scan.to_dict(),
        }

    @router.post("/tiles/{tile_id}/lint-scan")
    async def lint_and_scan_tile(
        tile_id: str,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Run deterministic linter and OWASP ASI01/ASI04 + secret scan on a Registry tile."""
        ctx = await require_fn(request, response, "agents:read")
        await registry_store.ensure_seeded(ctx.tenant_id)
        tile = await registry_store.get_tile(tile_id, tenant_id=ctx.tenant_id)
        if tile is None:
            raise HTTPException(status_code=404, detail="Skill tile not found")
        lint = lint_skill_tile(tile)
        scan = scan_skill_tile_security(tile.instructions, tile_name=tile.name)
        return {
            "tile_id": tile.tile_id,
            "tile_name": tile.name,
            "lint": lint.to_dict(),
            "security_scan": scan.to_dict(),
        }

    @router.post("/tiles/{tile_id}/eval")
    async def evaluate_registry_tile(
        tile_id: str,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Run Empirical Baseline vs. With-Skill Task Eval and update tile verification status."""
        ctx = await require_fn(request, response, "runs:write")
        await registry_store.ensure_seeded(ctx.tenant_id)
        tile = await registry_store.get_tile(tile_id, tenant_id=ctx.tenant_id)
        if tile is None:
            raise HTTPException(status_code=404, detail="Skill tile not found")

        eval_run = evaluator.evaluate(tile)
        await registry_store.record_eval_run(eval_run)
        tile.last_eval_delta_pct = eval_run.delta_success_pct
        if eval_run.verdict == "approved" and tile.security_clean:
            tile.status = "verified"
        elif not tile.security_clean:
            tile.status = "quarantined"
        saved = await registry_store.upsert_tile(tile)
        await _emit_registry_audit(
            audit_logger,
            ctx,
            action="registry.tile.eval",
            resource_type="skill_tile",
            resource_id=saved.tile_id,
            metadata={
                "verdict": eval_run.verdict,
                "delta_success_pct": eval_run.delta_success_pct,
            },
        )
        return {"tile": saved.to_dict(), "eval_run": eval_run.to_dict()}

    @router.get("/tiles/{tile_id}/evals")
    async def list_tile_eval_runs(
        tile_id: str,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """List historical Baseline vs. With-Skill empirical evaluation runs for a tile."""
        ctx = await require_fn(request, response, "agents:read")
        await registry_store.ensure_seeded(ctx.tenant_id)
        tile = await registry_store.get_tile(tile_id, tenant_id=ctx.tenant_id)
        if tile is None:
            raise HTTPException(status_code=404, detail="Skill tile not found")
        runs = await registry_store.list_eval_runs(tenant_id=ctx.tenant_id, tile_id=tile.tile_id)
        return {"count": len(runs), "eval_runs": [r.to_dict() for r in runs]}

    @router.post("/tiles/{tile_id}/install")
    async def install_registry_tile(
        tile_id: str,
        body: InstallTileRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Preview (``dry_run=True``) or install a verified tile into `.pvs/skills/` & lockfile."""
        ctx = await require_fn(request, response, "runs:write")
        await registry_store.ensure_seeded(ctx.tenant_id)
        tile = await registry_store.get_tile(tile_id, tenant_id=ctx.tenant_id)
        if tile is None:
            raise HTTPException(status_code=404, detail="Skill tile not found")
        if not tile.security_clean:
            raise HTTPException(
                status_code=409,
                detail="Cannot install quarantined tile with active security findings.",
            )
        result = install_tile_to_repo(tile, repo_root, dry_run=body.dry_run)
        activations = await registry_store.increment_activation(
            tile.tile_id, tenant_id=ctx.tenant_id
        )
        result["activation_count"] = activations
        return result

    @router.delete("/tiles/{tile_id}")
    async def delete_registry_tile(
        tile_id: str,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Remove a Context Tile from the tenant's Registry."""
        ctx = await require_fn(request, response, "runs:write")
        deleted = await registry_store.delete_tile(tile_id, tenant_id=ctx.tenant_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Skill tile not found")
        return {"deleted": True, "tile_id": tile_id}


def _register_mcp_governance_routes(
    router: APIRouter,
    *,
    mcp_gateway: Any | None,
    audit_logger: AuditLogger | None,
    require_fn: Any,
) -> None:
    """Register MCPAutoCrawler OpenAPI crawl and owner Approve/Revoke governance routes."""

    @router.get("/mcp-tools")
    async def list_mcp_tools(request: Request, response: Response) -> dict[str, Any]:
        """List platform and MCPAutoCrawler discovered tools with approval status."""
        await require_fn(request, response, "agents:read")
        return _list_mcp_gateway_tools(mcp_gateway)

    @router.post("/mcp-tools/crawl")
    async def crawl_openapi_for_mcp_tools(
        body: CrawlOpenAPIRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Crawl an OpenAPI 3.x spec into the MCPAutoCrawler pending-approval queue."""
        ctx = await require_fn(request, response, "runs:write")
        if mcp_gateway is None or not hasattr(mcp_gateway, "crawl_openapi"):
            raise HTTPException(status_code=503, detail="MCPGateway crawler is not enabled")
        spec = body.openapi_spec or _SAMPLE_OPENAPI_SPEC
        discovered = mcp_gateway.crawl_openapi(
            spec,
            namespace=body.namespace.strip(),
            owner=body.owner.strip(),
            base_url=body.base_url.strip(),
        )
        await _emit_registry_audit(
            audit_logger,
            ctx,
            action="registry.mcp.crawl",
            resource_type="mcp_namespace",
            resource_id=body.namespace,
            metadata={"discovered_count": len(discovered)},
        )
        return {
            "discovered_count": len(discovered),
            "discovered": [t.to_catalog_summary() for t in discovered],
            "catalog": _list_mcp_gateway_tools(mcp_gateway),
        }

    @router.post("/mcp-tools/{tool_name}/approve")
    async def approve_mcp_tool(
        tool_name: str,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Owner-approve an auto-discovered MCP tool so agents may invoke it via Cedar."""
        ctx = await require_fn(request, response, "runs:write")
        if mcp_gateway is None or not hasattr(mcp_gateway, "approve_tool"):
            raise HTTPException(status_code=503, detail="MCPGateway is not enabled")
        try:
            tool = mcp_gateway.approve_tool(tool_name, approved_by=ctx.user_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        await _emit_registry_audit(
            audit_logger,
            ctx,
            action="registry.mcp.approve",
            resource_type="mcp_tool",
            resource_id=tool_name,
            metadata={"approved_by": ctx.user_id},
        )
        return {
            "approved": True,
            "tool": tool.to_catalog_summary(),
            "catalog": _list_mcp_gateway_tools(mcp_gateway),
        }

    @router.post("/mcp-tools/{tool_name}/revoke")
    async def revoke_mcp_tool(
        tool_name: str,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Revoke approval for an auto-discovered MCP tool immediately."""
        ctx = await require_fn(request, response, "runs:write")
        if mcp_gateway is None or not hasattr(mcp_gateway, "revoke_tool"):
            raise HTTPException(status_code=503, detail="MCPGateway is not enabled")
        revoked = mcp_gateway.revoke_tool(tool_name)
        if not revoked:
            raise HTTPException(status_code=404, detail=f"Discovered tool '{tool_name}' not found")
        await _emit_registry_audit(
            audit_logger,
            ctx,
            action="registry.mcp.revoke",
            resource_type="mcp_tool",
            resource_id=tool_name,
        )
        return {
            "revoked": True,
            "tool_name": tool_name,
            "catalog": _list_mcp_gateway_tools(mcp_gateway),
        }


def create_registry_router(
    *,
    registry_store: Any,
    authenticator: ControlPlaneAuthenticator,
    rate_limiter: DistributedRateLimiter | None = None,
    audit_logger: AuditLogger | None = None,
    mcp_gateway: Any | None = None,
    default_repo_root: Path | str | None = None,
) -> APIRouter:
    """Create the authenticated ``/api/v1/registry`` Skills/Tiles & MCP Governance router."""
    limiter = rate_limiter or DistributedRateLimiter()
    repo_root = Path(default_repo_root).resolve() if default_repo_root is not None else Path.cwd()
    evaluator = SkillTaskEvaluator()
    router = APIRouter(prefix="/api/v1/registry", tags=["skill-registry"])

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

    _register_tile_routes(
        router,
        registry_store=registry_store,
        evaluator=evaluator,
        repo_root=repo_root,
        audit_logger=audit_logger,
        require_fn=_require,
    )
    _register_mcp_governance_routes(
        router,
        mcp_gateway=mcp_gateway,
        audit_logger=audit_logger,
        require_fn=_require,
    )
    return router


__all__ = [
    "CrawlOpenAPIRequest",
    "CreateSkillTileRequest",
    "InstallTileRequest",
    "create_registry_router",
]
