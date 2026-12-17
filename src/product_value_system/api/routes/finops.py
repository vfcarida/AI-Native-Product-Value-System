"""
Distributed FinOps Showback, Chargeback & Admin Budget Override REST API (v3.2.0):
- ``GET /api/v1/finops/summary``
- ``POST /api/v1/finops/squads/{squad_id}/overrides`` (``platform_admin`` / ``finops:override``)
- ``POST /api/v1/finops/squads/{squad_id}/charges`` (``finops:override`` / ``squads:write``)
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from product_value_system.api.auth import (
    ControlPlaneAuthenticator,
    DistributedRateLimiter,
    TenantContext,
)
from product_value_system.finops.distributed_budget import DistributedFinOpsBudget


class GrantBudgetOverrideRequest(BaseModel):
    """Validation schema for grant budget override request configuration and payloads."""
    additional_usd: float = Field(gt=0.0, le=100_000.0)
    reason: str = Field(min_length=3, max_length=500)
    ttl_hours: float = Field(default=24.0, gt=0.0, le=720.0)
    run_id: str | None = Field(default=None, max_length=64)


class RecordSpendChargeRequest(BaseModel):
    """Validation schema for record spend charge request configuration and payloads."""
    cost_usd: float = Field(ge=0.0, le=10_000.0)
    run_id: str = Field(default="", max_length=64)
    stage_name: str = Field(default="", max_length=64)
    provider: str = Field(default="", max_length=64)
    model: str = Field(default="", max_length=128)
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    cache_read_tokens: int = Field(default=0, ge=0)
    sandbox_seconds: float = Field(default=0.0, ge=0.0)


def create_finops_router(
    *,
    finops_budget: DistributedFinOpsBudget,
    authenticator: ControlPlaneAuthenticator,
    rate_limiter: DistributedRateLimiter | None = None,
    workflow_engine: Any | None = None,
) -> APIRouter:
    """Create authenticated FinOps showback & platform-admin override endpoints."""
    router = APIRouter(prefix="/api/v1/finops", tags=["finops"])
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

    @router.get("/summary")
    async def get_finops_summary(
        request: Request,
        response: Response,
        squad_id: str | None = Query(default=None),
        limit: int = Query(default=25, ge=1, le=200),
    ) -> dict[str, Any]:
        ctx = await _require(request, response, "finops:read")
        target_squad = ctx.tenant_id
        if squad_id and squad_id != ctx.tenant_id:
            if ctx.role not in {"admin", "platform_admin"}:
                raise HTTPException(
                    status_code=403,
                    detail="Cross-squad FinOps inspection requires platform_admin role",
                )
            target_squad = squad_id

        status = await finops_budget.get_squad_status(target_squad)
        entries = await finops_budget.ledger_store.list_entries(target_squad, limit=limit)
        return {
            "budget": status.to_dict(),
            "recent_entries_count": len(entries),
            "recent_entries": [e.to_dict() for e in entries],
        }

    @router.post("/squads/{squad_id}/overrides", status_code=201)
    async def grant_budget_override(
        squad_id: str,
        payload: GrantBudgetOverrideRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        ctx = await _require(request, response, "finops:override")
        if ctx.role != "platform_admin" and ctx.auth_method != "anonymous_dev":
            raise HTTPException(
                status_code=403,
                detail="FinOps budget overrides require platform_admin role",
            )
        try:
            override, status = await finops_budget.grant_override(
                squad_id=squad_id,
                granted_by=ctx.user_id,
                additional_usd=payload.additional_usd,
                reason=payload.reason,
                ttl_hours=payload.ttl_hours,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if payload.run_id and workflow_engine is not None:
            await workflow_engine.signal_budget_override(
                payload.run_id,
                tenant_id=squad_id,
                override_id=override.override_id,
                additional_usd=override.additional_usd,
                granted_by=ctx.user_id,
            )
        return {
            "override": override.to_dict(),
            "budget": status.to_dict(),
        }

    @router.post("/squads/{squad_id}/charges", status_code=201)
    async def record_squad_charge(
        squad_id: str,
        payload: RecordSpendChargeRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        ctx = await _require(request, response, "squads:write")
        if squad_id != ctx.tenant_id and ctx.role not in {"admin", "platform_admin"}:
            raise HTTPException(
                status_code=403,
                detail="Cannot record FinOps charges for another squad",
            )
        charge = await finops_budget.record_spend(
            squad_id=squad_id,
            cost_usd=payload.cost_usd,
            run_id=payload.run_id,
            stage_name=payload.stage_name,
            provider=payload.provider,
            model=payload.model,
            prompt_tokens=payload.prompt_tokens,
            completion_tokens=payload.completion_tokens,
            cache_read_tokens=payload.cache_read_tokens,
            sandbox_seconds=payload.sandbox_seconds,
        )
        return {
            "entry": charge.entry.to_dict(),
            "budget": charge.status.to_dict(),
            "soft_alert_newly_triggered": charge.soft_alert_newly_triggered,
            "hard_cap_exceeded": charge.hard_cap_exceeded,
        }

    return router
