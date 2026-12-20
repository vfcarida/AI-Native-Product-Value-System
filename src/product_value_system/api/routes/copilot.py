"""Conversational AG-UI Co-Pilot Router mounted under ``/api/v1/copilot`` (Wave 11.1).

Streams Server-Sent Events (SSE) using the open AG-UI event contract so the
Next.js Antigravity-style Co-Pilot Drawer renders token deltas, tool-call chips,
Memory proposals, and inline Generative UI cards in real time.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from product_value_system.api.auth import (
    ControlPlaneAuthenticator,
    DistributedRateLimiter,
    TenantContext,
)
from product_value_system.context_graph.engine import EngineeringContextGraph
from product_value_system.copilot.engine import PlatformCopilotEngine
from product_value_system.persistence.product_store import (
    CopilotSessionRecord,
    new_copilot_session_id,
)


class CreateCopilotSessionRequest(BaseModel):
    """Payload to open a new context-aware conversational Co-Pilot session."""

    title: str = Field(default="Product Copilot Session", min_length=1, max_length=160)
    initiative_id: str | None = None
    active_route: str = Field(default="/studio", max_length=128)
    context_pills: list[str] = Field(default_factory=list)


class SendCopilotMessageRequest(BaseModel):
    """Payload to send a user prompt into a Co-Pilot session and stream AG-UI SSE."""

    message: str = Field(min_length=1, max_length=8000)
    active_route: str | None = None
    initiative_id: str | None = None
    context_pills: list[str] = Field(default_factory=list)


def create_copilot_router(
    *,
    product_store: Any,
    authenticator: ControlPlaneAuthenticator,
    rate_limiter: DistributedRateLimiter | None = None,
    context_graph: EngineeringContextGraph | None = None,
    model_gateway: Any | None = None,
    live_assist: Any | None = None,
) -> APIRouter:
    """Create the authenticated ``/api/v1/copilot`` AG-UI streaming router."""
    limiter = rate_limiter or DistributedRateLimiter()
    engine = PlatformCopilotEngine(
        product_store=product_store,
        context_graph=context_graph,
        model_gateway=model_gateway,
        live_assist=live_assist,
    )
    router = APIRouter(prefix="/api/v1/copilot", tags=["copilot"])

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

    @router.post("/sessions", status_code=201)
    async def create_session(
        body: CreateCopilotSessionRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Create a persistent Co-Pilot session anchored to route and initiative."""
        ctx = await _require(request, response, "agents:read")
        rec = CopilotSessionRecord(
            session_id=new_copilot_session_id(),
            tenant_id=ctx.tenant_id,
            title=body.title.strip(),
            initiative_id=body.initiative_id,
            active_route=body.active_route,
            context_pills=list(body.context_pills),
            created_by=ctx.user_id,
        )
        saved = await product_store.upsert_copilot_session(rec)
        return dict(saved.to_dict())

    @router.get("/sessions")
    async def list_sessions(request: Request, response: Response) -> dict[str, Any]:
        """List recent conversational Co-Pilot sessions for the current tenant."""
        ctx = await _require(request, response, "agents:read")
        items = await product_store.list_copilot_sessions(tenant_id=ctx.tenant_id)
        return {"count": len(items), "sessions": [s.to_dict() for s in items]}

    @router.get("/sessions/{session_id}")
    async def get_session(
        session_id: str,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Fetch session metadata and full message history for ``session_id``."""
        ctx = await _require(request, response, "agents:read")
        sess = await product_store.get_copilot_session(session_id, tenant_id=ctx.tenant_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="Copilot session not found")
        messages = await product_store.list_copilot_messages(session_id, tenant_id=ctx.tenant_id)
        return {"session": sess.to_dict(), "messages": [m.to_dict() for m in messages]}

    @router.post("/sessions/{session_id}/messages")
    async def stream_copilot_message(
        session_id: str,
        body: SendCopilotMessageRequest,
        request: Request,
        response: Response,
    ) -> StreamingResponse:
        """Stream an AG-UI SSE turn (token deltas, tool calls, GenUI cards, memory proposals)."""
        ctx = await _require(request, response, "agents:read")
        sess = await product_store.get_copilot_session(session_id, tenant_id=ctx.tenant_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="Copilot session not found")

        async def _event_stream() -> AsyncIterator[str]:
            async for ev in engine.stream_turn(
                session=sess,
                user_message=body.message,
                user_id=ctx.user_id,
                active_route=body.active_route,
                initiative_id=body.initiative_id,
                context_pills=body.context_pills,
            ):
                yield ev.to_sse()

        return StreamingResponse(
            _event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    return router


__all__ = [
    "CreateCopilotSessionRequest",
    "SendCopilotMessageRequest",
    "create_copilot_router",
]
