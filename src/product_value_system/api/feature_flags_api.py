"""
FastAPI REST API and WebSocket hub for self-hosted Feature Flag management (W3-03).

Endpoints:
- ``GET /health``: Liveness and repository readiness status
- ``GET /metrics``: Prometheus exposition format for flag evaluations & variant outcomes
- ``GET /api/flags``: List all active (non-deleted) flags
- ``GET /api/flags/{flag_key}``: Retrieve flag details, targeting, rollout, variants, analytics
- ``POST /api/flags``: Create a feature flag (admin role)
- ``PUT /api/flags/{flag_key}``: Update metadata, rollout, targeting, or variants (admin role)
- ``DELETE /api/flags/{flag_key}``: Soft-delete and disable a flag (admin role)
- ``POST /api/flags/{flag_key}/toggle``: Instant kill switch (admin role)
- ``POST /api/flags/{flag_key}/targeting-rules``: Replace targeting rules (admin role)
- ``GET /api/flags/{flag_key}/evaluate``: Evaluate flag for a user context
- ``GET /api/flags/{flag_key}/analytics``: Retrieve evaluation counts, enabled rate, variant split
- ``POST /api/flags/{flag_key}/evaluations``: Ingest batched SDK evaluation records
- ``GET /api/flags/{flag_key}/audit``: Read mutation audit log
- ``WS /ws/flags``: Real-time push stream broadcasting create/update/delete events
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import math
import os
import threading
import time
from collections import defaultdict, deque
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, WebSocket
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.websockets import WebSocketDisconnect

from product_value_system.__version__ import __version__
from product_value_system.api.health import install_security_headers
from product_value_system.feature_flags.analytics import FlagAnalyticsTracker
from product_value_system.feature_flags.evaluator import FlagContext, FlagEvaluator
from product_value_system.feature_flags.store import (
    ALLOWED_RULE_TYPES,
    FLAG_KEY_PATTERN,
    FlagAlreadyExistsError,
    FlagNotFoundError,
    FlagRepository,
    FlagStorageUnavailableError,
    InMemoryFlagRepository,
    PostgresFlagRepository,
)

logger = logging.getLogger(__name__)


def _iso_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _parse_iso_query(value: str | None, field_name: str) -> datetime | None:
    if value is None or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid ISO-8601 timestamp for '{field_name}'",
        ) from exc
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _validate_flag_key_param(flag_key: str) -> str:
    if not FLAG_KEY_PATTERN.match(flag_key):
        raise HTTPException(
            status_code=400,
            detail=(
                "Invalid flag_key format: must match ^[a-z][a-z0-9_-]{1,63}$ "
                "(lowercase alphanumeric, '_' or '-')"
            ),
        )
    return flag_key


class VariantInput(BaseModel):
    """Validation schema for variant input configuration and payloads."""
    model_config = ConfigDict(extra="ignore")

    key: str = Field(..., min_length=1, max_length=128)
    name: str | None = Field(default=None, max_length=255)
    weight: int = Field(..., ge=0, le=100)
    metadata: dict[str, Any] = Field(default_factory=dict)


class TargetingRuleInput(BaseModel):
    """Validation schema for targeting rule input configuration and payloads."""
    model_config = ConfigDict(extra="forbid")

    rule_type: Literal["user_whitelist", "user_blacklist", "cohort", "custom"]
    rule_data: dict[str, Any]
    priority: int = Field(default=0, ge=-1000, le=10_000)

    @field_validator("rule_type")
    @classmethod
    def _check_rule_type(cls, value: str) -> str:
        if value not in ALLOWED_RULE_TYPES:
            raise ValueError(f"Unsupported rule_type: {value}")
        return value


class TargetingBlockInput(BaseModel):
    """Validation schema for targeting block input configuration and payloads."""
    model_config = ConfigDict(extra="forbid")

    user_whitelist: list[str] = Field(default_factory=list)
    user_blacklist: list[str] = Field(default_factory=list)
    cohort_rules: list[dict[str, Any]] = Field(default_factory=list)
    cohort_logic: Literal["and", "or"] = "and"
    custom_rules: list[dict[str, Any]] = Field(default_factory=list)


class FlagCreate(BaseModel):
    """Validation schema for flag create configuration and payloads."""
    model_config = ConfigDict(extra="forbid")

    key: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    enabled: bool = False
    default_value: bool = False
    tags: list[str] = Field(default_factory=list, max_length=50)
    rollout_percentage: int = Field(default=0, ge=0, le=100)
    targeting: TargetingBlockInput | None = None
    targeting_rules: list[TargetingRuleInput] | None = None
    variants: list[VariantInput] | None = None
    reason: str | None = Field(default=None, max_length=500)

    @field_validator("key")
    @classmethod
    def _check_key(cls, value: str) -> str:
        if not FLAG_KEY_PATTERN.match(value):
            raise ValueError("key must match ^[a-z][a-z0-9_-]{1,63}$")
        return value


class FlagUpdate(BaseModel):
    """Validation schema for flag update configuration and payloads."""
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    enabled: bool | None = None
    default_value: bool | None = None
    tags: list[str] | None = Field(default=None, max_length=50)
    rollout_percentage: int | None = Field(default=None, ge=0, le=100)
    targeting: TargetingBlockInput | None = None
    targeting_rules: list[TargetingRuleInput] | None = None
    variants: list[VariantInput] | None = None
    reason: str | None = Field(default=None, max_length=500)


class ToggleRequest(BaseModel):
    """Validation schema for toggle request configuration and payloads."""
    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = None
    reason: str | None = Field(default=None, max_length=500)


class ReplaceRulesRequest(BaseModel):
    """Validation schema for replace rules request configuration and payloads."""
    model_config = ConfigDict(extra="forbid")

    rules: list[TargetingRuleInput]
    reason: str | None = Field(default=None, max_length=500)


class EvaluationIngestItem(BaseModel):
    """Validation schema for evaluation ingest item configuration and payloads."""
    model_config = ConfigDict(extra="ignore")

    user_id: str = Field(..., min_length=1, max_length=255)
    variant: str | None = Field(default=None, max_length=255)
    enabled: bool
    reason: str = Field(default="", max_length=255)
    timestamp: str | None = None


class EvaluationBatchRequest(BaseModel):
    """Validation schema for evaluation batch request configuration and payloads."""
    model_config = ConfigDict(extra="forbid")

    evaluations: list[EvaluationIngestItem] = Field(..., max_length=1000)


@dataclass(frozen=True)
class ApiPrincipal:
    """Authenticated caller identity with coarse-grained RBAC role."""

    actor: str
    role: Literal["admin", "viewer"]
    key_fingerprint: str


class SlidingWindowRateLimiter:
    """Thread-safe per-key sliding-window rate limiter (requests per 60 seconds)."""

    def __init__(self, limit_per_minute: int = 1000, window_seconds: float = 60.0) -> None:
        self.limit = max(1, int(limit_per_minute))
        self.window = float(window_seconds)
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> tuple[bool, int]:
        """Return ``(allowed, retry_after_seconds)`` for ``key``."""
        now = time.monotonic()
        cutoff = now - self.window
        with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.limit:
                retry_after = max(1, int(math.ceil(bucket[0] + self.window - now)))
                return False, retry_after
            bucket.append(now)
            return True, 0


class FlagConnectionManager:
    """Tracks live WebSocket subscribers and broadcasts flag change notifications safely."""

    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def connect(self, websocket: WebSocket) -> None:
        """Execute connect for ``FlagConnectionManager``.

        Args:
            websocket: Input value for websocket.
        """
        await websocket.accept()
        async with self._lock:
            self._connections.add(websocket)

    async def disconnect(self, websocket: WebSocket) -> None:
        """Execute disconnect for ``FlagConnectionManager``.

        Args:
            websocket: Input value for websocket.
        """
        async with self._lock:
            self._connections.discard(websocket)

    @property
    def active_count(self) -> int:
        """Return the active count attribute for ``FlagConnectionManager``.

        Returns:
            int: Computed result of ``active_count``.
        """
        return len(self._connections)

    async def broadcast(self, event_type: str, flag_key: str) -> int:
        """Broadcast ``event_type`` for ``flag_key`` to a snapshot of active subscribers."""
        message = {"type": event_type, "flag_key": flag_key, "timestamp": _iso_now()}
        async with self._lock:
            snapshot = list(self._connections)
        stale: list[WebSocket] = []
        delivered = 0
        for ws in snapshot:
            try:
                await ws.send_json(message)
                delivered += 1
            except Exception as exc:
                logger.debug("Removing disconnected flag WebSocket client: %s", exc)
                stale.append(ws)
        if stale:
            async with self._lock:
                for ws in stale:
                    self._connections.discard(ws)
        return delivered


def _extract_token(headers: Any, query_token: str | None = None) -> str:
    api_key_hdr = str(headers.get("x-api-key") or "").strip()
    if api_key_hdr:
        return api_key_hdr
    auth_hdr = str(headers.get("authorization") or "").strip()
    if auth_hdr.lower().startswith("bearer "):
        return auth_hdr[7:].strip()
    return (query_token or "").strip()


def _authenticate_token(
    token: str,
    *,
    admin_key: str,
    viewer_key: str,
    actor_header: str | None,
    allow_anonymous_dev: bool,
) -> ApiPrincipal | None:
    if admin_key and token and hmac.compare_digest(token, admin_key):
        return ApiPrincipal(
            actor=(actor_header or "api_admin").strip()[:128],
            role="admin",
            key_fingerprint="admin",
        )
    if viewer_key and token and hmac.compare_digest(token, viewer_key):
        return ApiPrincipal(
            actor=(actor_header or "api_viewer").strip()[:128],
            role="viewer",
            key_fingerprint="viewer",
        )
    if allow_anonymous_dev and not admin_key and not viewer_key:
        return ApiPrincipal(
            actor=(actor_header or "dev_anonymous").strip()[:128],
            role="admin",
            key_fingerprint="anonymous",
        )
    return None


def create_feature_flags_app(
    *,
    repository: FlagRepository | None = None,
    database_url: str | None = None,
    api_key: str | None = None,
    viewer_api_key: str | None = None,
    allow_anonymous_dev: bool = False,
    rate_limit_per_minute: int = 1000,
    ping_interval_sec: float = 30.0,
    cors_origins: Sequence[str] = ("http://localhost:3000", "http://127.0.0.1:3000"),
    analytics: FlagAnalyticsTracker | None = None,
) -> FastAPI:
    """
    Build the self-hosted Feature Flags FastAPI application (W3-03).

    Fails closed (HTTP 401 / WS 4401) unless ``api_key`` (or ``FEATURE_FLAG_API_KEY``)
    matches, or ``allow_anonymous_dev=True`` is explicitly requested with no key set.
    """
    resolved_admin_key = (
        api_key if api_key is not None else os.getenv("FEATURE_FLAG_API_KEY", "")
    ).strip()
    resolved_viewer_key = (
        viewer_api_key
        if viewer_api_key is not None
        else os.getenv("FEATURE_FLAG_VIEWER_API_KEY", "")
    ).strip()
    resolved_dsn = database_url if database_url is not None else os.getenv("DATABASE_URL", "")
    evaluator = FlagEvaluator()
    tracker = analytics if analytics is not None else FlagAnalyticsTracker()
    limiter = SlidingWindowRateLimiter(limit_per_minute=rate_limit_per_minute)
    ws_manager = FlagConnectionManager()
    state_holder: dict[str, Any] = {
        "repo": repository,
        "owns_repo": False,
    }

    async def _get_repo() -> FlagRepository:
        repo: FlagRepository | None = state_holder["repo"]
        if repo is None:
            if resolved_dsn.startswith(("postgres://", "postgresql://")):
                repo = await PostgresFlagRepository.from_dsn(resolved_dsn)
                state_holder["owns_repo"] = True
            else:
                repo = InMemoryFlagRepository()
                state_holder["owns_repo"] = False
            state_holder["repo"] = repo
        return repo

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await _get_repo()
        try:
            yield
        finally:
            if state_holder["owns_repo"] and state_holder["repo"] is not None:
                await state_holder["repo"].close()
                state_holder["repo"] = None

    app = FastAPI(
        title="AI-Native Product Value System — Feature Flags API",
        version=__version__,
        lifespan=lifespan,
    )
    install_security_headers(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-API-Key", "X-Actor"],
    )
    app.state.ws_manager = ws_manager
    app.state.analytics = tracker

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": exc.errors()})

    @app.exception_handler(FlagStorageUnavailableError)
    async def _handle_storage_unavailable(
        _request: Request, exc: FlagStorageUnavailableError
    ) -> JSONResponse:
        logger.error("Feature flag storage unavailable: %s", exc)
        return JSONResponse(status_code=503, content={"detail": "Feature flag storage unavailable"})

    def _require_principal(request: Request) -> ApiPrincipal:
        token = _extract_token(request.headers)
        principal = _authenticate_token(
            token,
            admin_key=resolved_admin_key,
            viewer_key=resolved_viewer_key,
            actor_header=request.headers.get("x-actor"),
            allow_anonymous_dev=allow_anonymous_dev,
        )
        if principal is None:
            raise HTTPException(status_code=401, detail="Invalid or missing API key")
        allowed, retry_after = limiter.allow(principal.key_fingerprint)
        if not allowed:
            raise HTTPException(
                status_code=429,
                detail="Rate limit exceeded",
                headers={"Retry-After": str(retry_after)},
            )
        return principal

    def _require_admin(principal: ApiPrincipal = Depends(_require_principal)) -> ApiPrincipal:
        if principal.role != "admin":
            raise HTTPException(status_code=403, detail="Admin role required for this operation")
        return principal

    @app.get("/health")
    async def health() -> JSONResponse:
        repo = await _get_repo()
        healthy = await repo.ping()
        status_code = 200 if healthy else 503
        return JSONResponse(
            status_code=status_code,
            content={
                "status": "healthy" if healthy else "degraded",
                "service": "feature-flags-api",
                "version": __version__,
                "websocket_connections": ws_manager.active_count,
            },
        )

    @app.get("/metrics")
    async def metrics(_principal: ApiPrincipal = Depends(_require_principal)) -> Response:
        return Response(
            content=tracker.render_prometheus_metrics(),
            media_type="text/plain; version=0.0.4; charset=utf-8",
        )

    @app.get("/api/flags")
    async def list_flags(
        tag: str | None = Query(default=None),
        enabled: bool | None = Query(default=None),
        search: str | None = Query(default=None),
        _principal: ApiPrincipal = Depends(_require_principal),
    ) -> list[dict[str, Any]]:
        repo = await _get_repo()
        return await repo.list_flags(tag=tag, enabled=enabled, search=search)

    @app.get("/api/flags/{flag_key}")
    async def get_flag(
        flag_key: str,
        _principal: ApiPrincipal = Depends(_require_principal),
    ) -> dict[str, Any]:
        safe_key = _validate_flag_key_param(flag_key)
        repo = await _get_repo()
        try:
            return await repo.get_flag(safe_key)
        except FlagNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Flag not found") from exc

    @app.post("/api/flags", status_code=201)
    async def create_flag(
        flag: FlagCreate,
        principal: ApiPrincipal = Depends(_require_admin),
    ) -> dict[str, Any]:
        repo = await _get_repo()
        data = flag.model_dump(exclude={"reason"}, exclude_none=True)
        try:
            created = await repo.create_flag(data, changed_by=principal.actor, reason=flag.reason)
        except FlagAlreadyExistsError as exc:
            raise HTTPException(status_code=400, detail="Flag key already exists") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        await ws_manager.broadcast("flag_created", flag.key)
        return created

    @app.put("/api/flags/{flag_key}")
    async def update_flag(
        flag_key: str,
        update: FlagUpdate,
        principal: ApiPrincipal = Depends(_require_admin),
    ) -> dict[str, Any]:
        safe_key = _validate_flag_key_param(flag_key)
        repo = await _get_repo()
        data = update.model_dump(exclude={"reason"}, exclude_none=True)
        try:
            updated = await repo.update_flag(
                safe_key,
                data,
                changed_by=principal.actor,
                reason=update.reason,
            )
        except FlagNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Flag not found") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        await ws_manager.broadcast("flag_updated", safe_key)
        return {"status": "updated", "flag": updated}

    @app.delete("/api/flags/{flag_key}")
    async def delete_flag(
        flag_key: str,
        reason: str | None = Query(default=None, max_length=500),
        principal: ApiPrincipal = Depends(_require_admin),
    ) -> dict[str, Any]:
        safe_key = _validate_flag_key_param(flag_key)
        repo = await _get_repo()
        try:
            result = await repo.delete_flag(safe_key, changed_by=principal.actor, reason=reason)
        except FlagNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Flag not found") from exc
        await ws_manager.broadcast("flag_deleted", safe_key)
        return result

    @app.post("/api/flags/{flag_key}/toggle")
    async def toggle_flag(
        flag_key: str,
        request: Request,
        enabled: bool | None = Query(default=None),
        principal: ApiPrincipal = Depends(_require_admin),
    ) -> dict[str, Any]:
        safe_key = _validate_flag_key_param(flag_key)
        reason: str | None = None
        target_enabled = enabled
        raw_body = await request.body()
        if raw_body.strip():
            try:
                parsed = ToggleRequest.model_validate_json(raw_body)
            except Exception as exc:
                raise HTTPException(
                    status_code=400, detail=f"Invalid toggle payload: {exc}"
                ) from exc
            if parsed.enabled is not None:
                target_enabled = parsed.enabled
            reason = parsed.reason

        repo = await _get_repo()
        try:
            updated = await repo.toggle_flag(
                safe_key,
                target_enabled,
                changed_by=principal.actor,
                reason=reason,
            )
        except FlagNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Flag not found") from exc
        await ws_manager.broadcast("flag_updated", safe_key)
        return {
            "status": "toggled",
            "flag_key": safe_key,
            "enabled": updated["enabled"],
            "flag": updated,
        }

    @app.post("/api/flags/{flag_key}/targeting-rules")
    async def replace_targeting_rules(
        flag_key: str,
        body: ReplaceRulesRequest,
        principal: ApiPrincipal = Depends(_require_admin),
    ) -> dict[str, Any]:
        safe_key = _validate_flag_key_param(flag_key)
        repo = await _get_repo()
        rules_payload = [rule.model_dump() for rule in body.rules]
        try:
            stored = await repo.replace_targeting_rules(
                safe_key,
                rules_payload,
                changed_by=principal.actor,
                reason=body.reason,
            )
        except FlagNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Flag not found") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        await ws_manager.broadcast("flag_updated", safe_key)
        return {"flag_key": safe_key, "targeting_rules": stored}

    @app.get("/api/flags/{flag_key}/evaluate")
    async def evaluate_flag(
        flag_key: str,
        user_id: str = Query(..., min_length=1, max_length=255),
        attributes: str | None = Query(default=None),
        record: bool = Query(default=True),
        _principal: ApiPrincipal = Depends(_require_principal),
    ) -> dict[str, Any]:
        safe_key = _validate_flag_key_param(flag_key)
        user_attributes: dict[str, Any] = {}
        if attributes:
            try:
                loaded = json.loads(attributes)
            except json.JSONDecodeError as exc:
                raise HTTPException(
                    status_code=400,
                    detail="attributes query parameter must be valid JSON",
                ) from exc
            if not isinstance(loaded, dict):
                raise HTTPException(
                    status_code=400,
                    detail="attributes query parameter must decode to a JSON object",
                )
            user_attributes = loaded

        repo = await _get_repo()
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

    @app.post("/api/flags/{flag_key}/evaluations", status_code=202)
    async def ingest_evaluations(
        flag_key: str,
        body: EvaluationBatchRequest,
        _principal: ApiPrincipal = Depends(_require_principal),
    ) -> dict[str, Any]:
        safe_key = _validate_flag_key_param(flag_key)
        repo = await _get_repo()
        try:
            await repo.get_flag(safe_key)
        except FlagNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Flag not found") from exc
        for item in body.evaluations:
            ts = _parse_iso_query(item.timestamp, "timestamp")
            await repo.record_evaluation(
                safe_key,
                user_id=item.user_id,
                variant=item.variant,
                enabled=item.enabled,
                reason=item.reason,
                timestamp=ts,
            )
        return {"accepted": len(body.evaluations), "flag_key": safe_key}

    @app.get("/api/flags/{flag_key}/analytics")
    async def get_flag_analytics(
        flag_key: str,
        start_date: str | None = Query(default=None),
        end_date: str | None = Query(default=None),
        _principal: ApiPrincipal = Depends(_require_principal),
    ) -> dict[str, Any]:
        safe_key = _validate_flag_key_param(flag_key)
        start_dt = _parse_iso_query(start_date, "start_date")
        end_dt = _parse_iso_query(end_date, "end_date")
        if start_dt and end_dt and end_dt < start_dt:
            raise HTTPException(status_code=400, detail="end_date must be >= start_date")
        repo = await _get_repo()
        try:
            summary = await repo.get_analytics(safe_key, start_date=start_dt, end_date=end_dt)
        except FlagNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Flag not found") from exc
        live = tracker.get_flag_analytics(safe_key, start_date=start_dt, end_date=end_dt)
        summary["variant_outcomes"] = live["variant_outcomes"]
        return summary

    @app.get("/api/flags/{flag_key}/audit")
    async def get_flag_audit_log(
        flag_key: str,
        limit: int = Query(default=100, ge=1, le=500),
        _principal: ApiPrincipal = Depends(_require_principal),
    ) -> dict[str, Any]:
        safe_key = _validate_flag_key_param(flag_key)
        repo = await _get_repo()
        try:
            entries = await repo.get_audit_log(safe_key, limit=limit)
        except FlagNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Flag not found") from exc
        return {"flag_key": safe_key, "audit_log": entries}

    @app.websocket("/ws/flags")
    async def websocket_flags(websocket: WebSocket) -> None:
        token = _extract_token(websocket.headers, websocket.query_params.get("token"))
        principal = _authenticate_token(
            token,
            admin_key=resolved_admin_key,
            viewer_key=resolved_viewer_key,
            actor_header=websocket.headers.get("x-actor"),
            allow_anonymous_dev=allow_anonymous_dev,
        )
        if principal is None:
            await websocket.close(code=4401, reason="Unauthorized")
            return
        await ws_manager.connect(websocket)
        try:
            while True:
                try:
                    raw = await asyncio.wait_for(
                        websocket.receive_text(), timeout=ping_interval_sec
                    )
                    if raw == "ping":
                        await websocket.send_json({"type": "pong"})
                        continue
                    try:
                        msg = json.loads(raw)
                        if isinstance(msg, dict) and msg.get("type") == "ping":
                            await websocket.send_json({"type": "pong"})
                    except json.JSONDecodeError:
                        continue
                except TimeoutError:
                    await websocket.send_json({"type": "ping"})
        except WebSocketDisconnect:
            pass
        finally:
            await ws_manager.disconnect(websocket)

    return app


if TYPE_CHECKING:
    from product_value_system.api.routes.feature_flags import (
        create_feature_flags_router as create_feature_flags_router,
    )

    app: FastAPI

_DEFAULT_FLAGS_APP: FastAPI | None = None


def __getattr__(name: str) -> Any:
    """Lazily instantiate the standalone feature-flags FastAPI ``app`` on first access."""
    global _DEFAULT_FLAGS_APP
    if name == "app":
        if _DEFAULT_FLAGS_APP is None:
            _DEFAULT_FLAGS_APP = create_feature_flags_app()
        return _DEFAULT_FLAGS_APP
    if name == "create_feature_flags_router":
        from product_value_system.api.routes.feature_flags import create_feature_flags_router

        return create_feature_flags_router
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "ApiPrincipal",
    "FlagConnectionManager",
    "FlagCreate",
    "FlagUpdate",
    "ReplaceRulesRequest",
    "SlidingWindowRateLimiter",
    "TargetingBlockInput",
    "TargetingRuleInput",
    "ToggleRequest",
    "VariantInput",
    "app",
    "create_feature_flags_app",
    "create_feature_flags_router",
]
