"""Control Plane Feature Flags router mounted under ``/api/v1/flags`` (Wave 9.2).

Unifies the W3-03 Feature Flags API directly into the production FastAPI control
plane with shared ``ControlPlaneAuthenticator`` (OIDC/API-key/BFF HttpOnly cookie),
``DistributedRateLimiter``, and HMAC ``AuditLogger`` so the Next.js portal in
``web/`` manages feature flags without standalone CORS/``sessionStorage`` tokens.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response

from product_value_system.api.auth import (
    ControlPlaneAuthenticator,
    DistributedRateLimiter,
    TenantContext,
)
from product_value_system.api.feature_flags_api import (
    EvaluationBatchRequest,
    FlagCreate,
    FlagUpdate,
    ReplaceRulesRequest,
    ToggleRequest,
    _parse_iso_query,
    _validate_flag_key_param,
)
from product_value_system.compliance.audit_logger import AuditEvent, AuditEventType, AuditLogger
from product_value_system.feature_flags.analytics import FlagAnalyticsTracker
from product_value_system.feature_flags.evaluator import FlagContext, FlagEvaluator
from product_value_system.feature_flags.store import (
    FlagAlreadyExistsError,
    FlagNotFoundError,
    FlagRepository,
    InMemoryFlagRepository,
)

logger = logging.getLogger(__name__)


async def _emit_flag_audit(
    audit_logger: AuditLogger | None,
    ctx: TenantContext,
    action: str,
    flag_key: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Emit a tamper-evident HMAC audit event for a feature-flag mutation."""
    if audit_logger is None:
        return
    try:
        await audit_logger.log(
            AuditEvent(
                event_type=AuditEventType.CONFIG_CHANGED,
                timestamp=datetime.now(UTC),
                user_id=ctx.user_id,
                subject_id=ctx.user_id,
                action=f"feature_flag.{action}",
                resource_type="feature_flag",
                resource_id=flag_key,
                result="success",
                metadata={"tenant_id": ctx.tenant_id, **dict(metadata or {})},
            )
        )
    except Exception as exc:
        logger.warning("Failed to record feature flag audit event for %s: %s", flag_key, exc)


def _parse_attributes_json(attributes: str | None) -> dict[str, Any]:
    """Decode and validate the optional JSON ``attributes`` query parameter."""
    if not attributes:
        return {}
    try:
        loaded = json.loads(attributes)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=400, detail="attributes query parameter must be valid JSON"
        ) from exc
    if not isinstance(loaded, dict):
        raise HTTPException(
            status_code=400, detail="attributes query parameter must decode to a JSON object"
        )
    return loaded


def create_feature_flags_router(
    *,
    repository: FlagRepository | None = None,
    authenticator: ControlPlaneAuthenticator,
    rate_limiter: DistributedRateLimiter | None = None,
    audit_logger: AuditLogger | None = None,
    analytics: FlagAnalyticsTracker | None = None,
) -> APIRouter:
    """Create the Control-Plane-authenticated ``/api/v1/flags`` ``APIRouter``."""
    repo: FlagRepository = repository if repository is not None else InMemoryFlagRepository()
    evaluator = FlagEvaluator()
    tracker = analytics if analytics is not None else FlagAnalyticsTracker()
    limiter = rate_limiter or DistributedRateLimiter()

    router = APIRouter(prefix="/api/v1/flags", tags=["feature-flags"])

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

    @router.get("")
    async def list_flags(
        request: Request,
        response: Response,
        tag: str | None = Query(default=None),
        enabled: bool | None = Query(default=None),
        search: str | None = Query(default=None),
    ) -> list[dict[str, Any]]:
        """List feature flags filtered by optional tag, enabled state, or search term."""
        await _require(request, response, "flags:read")
        return await repo.list_flags(tag=tag, enabled=enabled, search=search)

    @router.get("/{flag_key}")
    async def get_flag(
        flag_key: str,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Fetch a single feature flag definition by key."""
        await _require(request, response, "flags:read")
        safe_key = _validate_flag_key_param(flag_key)
        try:
            return await repo.get_flag(safe_key)
        except FlagNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Flag not found") from exc

    @router.post("", status_code=201)
    async def create_flag(
        flag: FlagCreate,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Create a new feature flag definition."""
        ctx = await _require(request, response, "flags:write")
        data = flag.model_dump(exclude={"reason"}, exclude_none=True)
        try:
            created = await repo.create_flag(data, changed_by=ctx.user_id, reason=flag.reason)
        except FlagAlreadyExistsError as exc:
            raise HTTPException(status_code=400, detail="Flag key already exists") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        await _emit_flag_audit(audit_logger, ctx, "created", flag.key, {"reason": flag.reason})
        return created

    @router.put("/{flag_key}")
    async def update_flag(
        flag_key: str,
        update: FlagUpdate,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Update an existing feature flag's rollout percentage, variants, or metadata."""
        ctx = await _require(request, response, "flags:write")
        safe_key = _validate_flag_key_param(flag_key)
        data = update.model_dump(exclude={"reason"}, exclude_none=True)
        try:
            updated = await repo.update_flag(
                safe_key, data, changed_by=ctx.user_id, reason=update.reason
            )
        except FlagNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Flag not found") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        await _emit_flag_audit(audit_logger, ctx, "updated", safe_key, {"reason": update.reason})
        return {"status": "updated", "flag": updated}

    @router.delete("/{flag_key}")
    async def delete_flag(
        flag_key: str,
        request: Request,
        response: Response,
        reason: str | None = Query(default=None, max_length=500),
    ) -> dict[str, Any]:
        """Delete a feature flag by key."""
        ctx = await _require(request, response, "flags:write")
        safe_key = _validate_flag_key_param(flag_key)
        try:
            result = await repo.delete_flag(safe_key, changed_by=ctx.user_id, reason=reason)
        except FlagNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Flag not found") from exc
        await _emit_flag_audit(audit_logger, ctx, "deleted", safe_key, {"reason": reason})
        return result

    @router.post("/{flag_key}/toggle")
    async def toggle_flag(
        flag_key: str,
        request: Request,
        response: Response,
        body: ToggleRequest | None = None,
        enabled: bool | None = Query(default=None),
    ) -> dict[str, Any]:
        """Toggle a feature flag on or off (instant kill switch)."""
        ctx = await _require(request, response, "flags:write")
        safe_key = _validate_flag_key_param(flag_key)
        target_enabled = body.enabled if (body and body.enabled is not None) else enabled
        reason = body.reason if body else None
        try:
            updated = await repo.toggle_flag(
                safe_key, target_enabled, changed_by=ctx.user_id, reason=reason
            )
        except FlagNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Flag not found") from exc
        await _emit_flag_audit(
            audit_logger, ctx, "toggled", safe_key, {"enabled": updated["enabled"]}
        )
        return {
            "status": "toggled",
            "flag_key": safe_key,
            "enabled": updated["enabled"],
            "flag": updated,
        }

    @router.post("/{flag_key}/targeting-rules")
    async def replace_targeting_rules(
        flag_key: str,
        body: ReplaceRulesRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Replace the ordered targeting rules for a feature flag."""
        ctx = await _require(request, response, "flags:write")
        safe_key = _validate_flag_key_param(flag_key)
        rules_payload = [rule.model_dump() for rule in body.rules]
        try:
            stored = await repo.replace_targeting_rules(
                safe_key, rules_payload, changed_by=ctx.user_id, reason=body.reason
            )
        except FlagNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Flag not found") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        await _emit_flag_audit(
            audit_logger, ctx, "targeting_updated", safe_key, {"rule_count": len(stored)}
        )
        return {"flag_key": safe_key, "targeting_rules": stored}

    @router.get("/{flag_key}/evaluate")
    async def evaluate_flag(
        flag_key: str,
        request: Request,
        response: Response,
        user_id: str = Query(..., min_length=1, max_length=255),
        attributes: str | None = Query(default=None),
        record: bool = Query(default=True),
    ) -> dict[str, Any]:
        """Evaluate a feature flag for a user context and optionally record telemetry."""
        await _require(request, response, "flags:read")
        safe_key = _validate_flag_key_param(flag_key)
        user_attributes = _parse_attributes_json(attributes)
        try:
            flag = await repo.get_flag(safe_key)
        except FlagNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Flag not found") from exc

        context = FlagContext(user_id=user_id, attributes=user_attributes)
        evaluation = evaluator.evaluate(flag, context)
        if record:
            tracker.record_evaluation(evaluation, context)
            await repo.record_evaluation(
                safe_key,
                user_id=user_id,
                variant=evaluation.variant,
                enabled=evaluation.enabled,
                reason=evaluation.reason,
                timestamp=evaluation.timestamp,
            )
        return evaluation.to_dict()

    @router.post("/{flag_key}/evaluations", status_code=202)
    async def ingest_evaluations(
        flag_key: str,
        body: EvaluationBatchRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Ingest a batch of SDK-side feature flag evaluations."""
        await _require(request, response, "flags:write")
        safe_key = _validate_flag_key_param(flag_key)
        try:
            await repo.get_flag(safe_key)
        except FlagNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Flag not found") from exc
        for item in body.evaluations:
            ts = _parse_iso_query(item.timestamp, "timestamp") or datetime.now(UTC)
            await repo.record_evaluation(
                safe_key,
                user_id=item.user_id,
                variant=item.variant,
                enabled=item.enabled,
                reason=item.reason,
                timestamp=ts,
            )
        return {"accepted": len(body.evaluations), "flag_key": safe_key}

    @router.get("/{flag_key}/analytics")
    async def get_flag_analytics(
        flag_key: str,
        request: Request,
        response: Response,
        start_date: str | None = Query(default=None),
        end_date: str | None = Query(default=None),
    ) -> dict[str, Any]:
        """Return evaluation counts, rollout distribution, and variant outcomes for a flag."""
        await _require(request, response, "flags:read")
        safe_key = _validate_flag_key_param(flag_key)
        start_dt = _parse_iso_query(start_date, "start_date")
        end_dt = _parse_iso_query(end_date, "end_date")
        if start_dt and end_dt and end_dt < start_dt:
            raise HTTPException(status_code=400, detail="end_date must be >= start_date")
        try:
            summary = await repo.get_analytics(safe_key, start_date=start_dt, end_date=end_dt)
        except FlagNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Flag not found") from exc
        live = tracker.get_flag_analytics(safe_key, start_date=start_dt, end_date=end_dt)
        summary["variant_outcomes"] = live["variant_outcomes"]
        return summary

    @router.get("/{flag_key}/audit")
    async def get_flag_audit_log(
        flag_key: str,
        request: Request,
        response: Response,
        limit: int = Query(default=100, ge=1, le=500),
    ) -> dict[str, Any]:
        """Return recent mutation audit entries for a feature flag."""
        await _require(request, response, "flags:read")
        safe_key = _validate_flag_key_param(flag_key)
        try:
            entries = await repo.get_audit_log(safe_key, limit=limit)
        except FlagNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Flag not found") from exc
        return {"flag_key": safe_key, "audit_log": entries}

    return router


__all__ = ["create_feature_flags_router"]
