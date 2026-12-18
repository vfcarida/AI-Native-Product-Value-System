"""
Internal Engineering Platform Squad & Repository Registry REST routes (v3.1.0):
- ``POST /api/v1/squads`` & ``GET /api/v1/squads``
- ``POST /api/v1/repositories`` & ``GET /api/v1/repositories``
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from product_value_system.api.auth import (
    ControlPlaneAuthenticator,
    DistributedRateLimiter,
    TenantContext,
)
from product_value_system.compliance.audit_logger import (
    AuditEvent,
    AuditEventType,
    AuditLogger,
)
from product_value_system.persistence.platform_store import (
    DEFAULT_TIER_POLICIES,
    PlatformCatalogStore,
    RepositoryRecord,
    SquadRecord,
)


class UpsertSquadRequest(BaseModel):
    """Validation schema for upsert squad request configuration and payloads."""
    squad_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=200)
    tribe: str = Field(default="", max_length=128)
    oidc_group_dn: str = Field(default="", max_length=256)
    slack_channel_id: str = Field(default="", max_length=64)
    jira_project_key: str = Field(default="", max_length=64)
    monthly_budget_usd: float = Field(default=500.0, gt=0.0)
    daily_budget_usd: float = Field(default=50.0, gt=0.0)
    per_run_budget_usd: float = Field(default=5.0, gt=0.0)
    soft_alert_pct: float = Field(default=0.80, gt=0.0, lt=1.0)
    organization: str = Field(default="default", max_length=128)
    budget_tier: str = Field(default="$$", max_length=16)
    team_memory: dict[str, Any] = Field(default_factory=dict)


class UpsertRepositoryRequest(BaseModel):
    """Validation schema for upsert repository request configuration and payloads."""
    repo_id: str = Field(min_length=1, max_length=128)
    github_full_name: str = Field(
        min_length=3,
        max_length=256,
        pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$",
    )
    default_branch: str = Field(default="main", min_length=1, max_length=128)
    tier: str = Field(default="tier-2", pattern="^(tier-1|tier-2|tier-3)$")
    required_approvals: int | None = Field(default=None, ge=1, le=5)
    required_roles: list[str] | None = None
    sandbox_image: str = Field(default="python:3.12-slim", min_length=1, max_length=256)
    allowed_egress_domains: list[str] = Field(default_factory=lambda: ["api.github.com"])


def create_platform_catalog_router(
    *,
    platform_store: PlatformCatalogStore,
    authenticator: ControlPlaneAuthenticator,
    rate_limiter: DistributedRateLimiter | None = None,
    audit_logger: AuditLogger | None = None,
) -> APIRouter:
    """Create authenticated Squad & Repository governance routes."""
    router = APIRouter(prefix="/api/v1", tags=["platform-catalog"])
    limiter = rate_limiter or DistributedRateLimiter()

    async def _require(request: Request, response: Response, permission: str) -> TenantContext:
        ctx = authenticator.authenticate(request)
        response.headers["X-Tenant-ID"] = ctx.tenant_id
        allowed, retry_after = await limiter.check_and_record(f"{ctx.tenant_id}:{ctx.user_id}")
        if not allowed:
            raise HTTPException(
                status_code=429,
                detail="Rate limit exceeded",
                headers={"Retry-After": str(retry_after)},
            )
        if not ctx.has_permission(permission):
            raise HTTPException(
                status_code=403,
                detail=f"Missing required permission '{permission}'",
            )
        return ctx

    @router.post("/squads", status_code=201)
    async def upsert_squad(
        payload: UpsertSquadRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        ctx = await _require(request, response, "squads:write")
        if payload.squad_id != ctx.tenant_id and ctx.role != "platform_admin":
            raise HTTPException(
                status_code=403,
                detail="Cross-squad mutation requires platform_admin role",
            )
        rec = SquadRecord(
            squad_id=payload.squad_id,
            name=payload.name,
            tribe=payload.tribe,
            oidc_group_dn=payload.oidc_group_dn,
            slack_channel_id=payload.slack_channel_id,
            jira_project_key=payload.jira_project_key,
            monthly_budget_usd=payload.monthly_budget_usd,
            daily_budget_usd=payload.daily_budget_usd,
            per_run_budget_usd=payload.per_run_budget_usd,
            soft_alert_pct=payload.soft_alert_pct,
            organization=payload.organization,
            budget_tier=payload.budget_tier,
            team_memory=payload.team_memory,
        )
        saved = await platform_store.upsert_squad(rec)
        if audit_logger is not None:
            await audit_logger.log(
                AuditEvent(
                    event_type=AuditEventType.CONFIG_CHANGED,
                    timestamp=datetime.now(UTC),
                    user_id=ctx.user_id,
                    subject_id=None,
                    action=f"Upserted engineering squad '{saved.squad_id}'",
                    resource_type="squad",
                    resource_id=saved.squad_id,
                    result="success",
                    metadata={
                        "tenant_id": ctx.tenant_id,
                        "monthly_budget_usd": saved.monthly_budget_usd,
                    },
                )
            )
        return saved.to_dict()

    @router.get("/squads")
    async def list_squads(request: Request, response: Response) -> dict[str, Any]:
        ctx = await _require(request, response, "squads:read")
        is_platform = ctx.role in {"admin", "platform_admin"}
        items = await platform_store.list_squads(
            squad_id=None if is_platform else ctx.tenant_id
        )
        return {
            "tenant_id": ctx.tenant_id,
            "count": len(items),
            "squads": [s.to_dict() for s in items],
        }

    @router.post("/repositories", status_code=201)
    async def upsert_repository(
        payload: UpsertRepositoryRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        ctx = await _require(request, response, "squads:write")
        # Prevent cross-tenant overwrite of an existing repo_id owned by another squad
        existing_any = await platform_store.get_repository(payload.repo_id, squad_id=None)
        if existing_any is not None and existing_any.squad_id != ctx.tenant_id:
            if ctx.role != "platform_admin":
                raise HTTPException(
                    status_code=403,
                    detail=f"Repository '{payload.repo_id}' belongs to another squad",
                )

        default_count, default_roles = DEFAULT_TIER_POLICIES[payload.tier]
        req_approvals = (
            payload.required_approvals if payload.required_approvals is not None else default_count
        )
        req_roles = (
            tuple(r.strip().lower() for r in payload.required_roles if r.strip())
            if payload.required_roles
            else default_roles
        )
        # Enforce Tier-1 minimum dual-approval governance floor (Tech Lead + AppSec)
        if payload.tier == "tier-1":
            if req_approvals < 2 or not {"approver", "appsec"}.issubset(set(req_roles)):
                raise HTTPException(
                    status_code=422,
                    detail=(
                        "Tier-1 repositories require at least 2 approvals including both "
                        "'approver' and 'appsec' roles"
                    ),
                )

        rec = RepositoryRecord(
            repo_id=payload.repo_id,
            squad_id=ctx.tenant_id,
            github_full_name=payload.github_full_name,
            default_branch=payload.default_branch,
            tier=payload.tier,
            required_approvals=req_approvals,
            required_roles=req_roles,
            sandbox_image=payload.sandbox_image,
            allowed_egress_domains=tuple(payload.allowed_egress_domains),
        )
        try:
            saved = await platform_store.upsert_repository(rec)
        except Exception as exc:
            err_msg = str(exc).lower()
            if "unique" in err_msg or "duplicate" in err_msg:
                raise HTTPException(
                    status_code=409,
                    detail=f"Repository '{payload.github_full_name}' is already registered",
                ) from exc
            raise
        if audit_logger is not None:
            await audit_logger.log(
                AuditEvent(
                    event_type=AuditEventType.CONFIG_CHANGED,
                    timestamp=datetime.now(UTC),
                    user_id=ctx.user_id,
                    subject_id=None,
                    action=f"Registered repository '{saved.github_full_name}' ({saved.tier})",
                    resource_type="repository",
                    resource_id=saved.repo_id,
                    result="success",
                    metadata={
                        "tenant_id": ctx.tenant_id,
                        "tier": saved.tier,
                        "required_approvals": saved.required_approvals,
                        "required_roles": list(saved.required_roles or ()),
                    },
                )
            )
        return saved.to_dict()

    @router.get("/repositories")
    async def list_repositories(request: Request, response: Response) -> dict[str, Any]:
        ctx = await _require(request, response, "squads:read")
        items = await platform_store.list_repositories(squad_id=ctx.tenant_id)
        return {
            "tenant_id": ctx.tenant_id,
            "count": len(items),
            "repositories": [r.to_dict() for r in items],
        }

    return router
