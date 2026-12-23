"""
FastAPI routes exposing open agent interoperability protocols (EVO-P3-07):
- A2A Agent Card discovery: ``GET /.well-known/agent.json``
- A2A Specialist Cards: ``GET /api/v1/a2a/agents`` and ``GET /api/v1/a2a/agents/{name}/card``
- A2A Multi-Tenant Tasks: ``POST /api/v1/a2a/tasks/send`` and ``GET /api/v1/a2a/tasks/{task_id}``
- Cedar-Governed MCP JSON-RPC 2.0: ``POST /api/v1/mcp``
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from product_value_system.api.auth import (
    ControlPlaneAuthenticator,
    DistributedRateLimiter,
    TenantContext,
)
from product_value_system.api.worker import RunEventBus
from product_value_system.compliance.audit_logger import (
    AuditEvent,
    AuditEventType,
    AuditLogger,
)
from product_value_system.protocols.a2a import (
    A2AMessage,
    A2ARegistry,
    A2ATaskDispatcher,
)
from product_value_system.protocols.mcp import MCPServer
from product_value_system.security.prompt_injection_detector import PromptInjectionDetector

_A2A_INJECTION_DETECTOR = PromptInjectionDetector()

_ROLE_ALLOWED_MCP_AGENTS: dict[str, frozenset[str] | None] = {
    "viewer": frozenset({"discovery", "specification", "architecture_review", "security_review"}),
    "developer": frozenset(
        {"discovery", "specification", "architecture_review", "security_review"}
    ),
    "appsec": frozenset({"discovery", "specification", "architecture_review", "security_review"}),
    "approver": frozenset(
        {"discovery", "specification", "architecture_review", "security_review", "measurement"}
    ),
    "admin": None,  # Unrestricted (still subject to Cedar PolicyEngine)
    "platform_admin": None,  # Unrestricted (still subject to Cedar PolicyEngine)
}


class A2ACancelTaskRequest(BaseModel):
    """Payload for cancelling an active or waiting A2A task."""

    reason: str = Field(default="", max_length=500)


class A2ASendTaskRequest(BaseModel):
    """Accepts direct A2A task send payloads or JSON-RPC 2.0 envelopes."""

    id: str | None = None
    agent: str = Field(default="discovery-agent", max_length=120)
    message: dict[str, Any] | None = None
    require_human_approval: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)
    # Optional JSON-RPC 2.0 wrapper fields
    jsonrpc: str | None = None
    method: str | None = None
    params: dict[str, Any] | None = None


def create_protocols_router(
    *,
    mcp_server: MCPServer,
    a2a_registry: A2ARegistry,
    a2a_dispatcher: A2ATaskDispatcher,
    authenticator: ControlPlaneAuthenticator,
    rate_limiter: DistributedRateLimiter | None = None,
    audit_logger: AuditLogger | None = None,
    event_bus: RunEventBus | None = None,
) -> APIRouter:
    """Create FastAPI router exposing A2A discovery/tasks/SSE and Cedar-governed MCP JSON-RPC."""
    router = APIRouter(tags=["protocols"])
    limiter = rate_limiter or DistributedRateLimiter()
    bus = event_bus or RunEventBus()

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

    @router.get("/.well-known/agent.json")
    async def well_known_agent_card(request: Request) -> dict[str, Any]:
        """Standard public A2A Agent Card discovery endpoint."""
        base_url = str(request.base_url).rstrip("/")
        return a2a_registry.get_platform_card(base_url).to_dict()

    @router.get("/.well-known/oauth-protected-resource")
    async def well_known_oauth_protected_resource(request: Request) -> dict[str, Any]:
        """RFC 9728 OAuth 2.1 Protected Resource Metadata for MCP 2025/2026 clients."""
        base_url = str(request.base_url).rstrip("/")
        issuer = getattr(authenticator, "_jwt_issuer", None) or getattr(
            authenticator, "jwt_issuer", None
        )
        auth_servers = [str(issuer)] if issuer else [f"{base_url}/oauth"]
        metadata: dict[str, Any] = {
            "resource": f"{base_url}/api/v1/mcp",
            "authorization_servers": auth_servers,
            "bearer_methods_supported": ["header"],
            "scopes_supported": ["runs:read", "runs:write", "runs:approve", "agents:read"],
            "resource_documentation": f"{base_url}/docs",
        }
        jwks_uri = getattr(authenticator, "jwks_url", "")
        if jwks_uri:
            metadata["jwks_uri"] = jwks_uri
        return metadata

    @router.get("/api/v1/a2a/agents")
    async def list_a2a_agents(request: Request, response: Response) -> dict[str, Any]:
        ctx = await _require(request, response, "agents:read")
        base_url = str(request.base_url).rstrip("/")
        cards = [c.to_dict() for c in a2a_registry.list_agent_cards(base_url)]
        return {
            "tenant_id": ctx.tenant_id,
            "count": len(cards),
            "agents": cards,
        }

    @router.get("/api/v1/a2a/agents/{agent_name}/card")
    async def get_a2a_agent_card(
        agent_name: str,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        await _require(request, response, "agents:read")
        base_url = str(request.base_url).rstrip("/")
        card = a2a_registry.get_agent_card(agent_name, base_url)
        if card is None:
            raise HTTPException(status_code=404, detail=f"Agent '{agent_name}' not found")
        return card.to_dict()

    @router.post("/api/v1/a2a/tasks/send", status_code=201)
    async def send_a2a_task(
        payload: A2ASendTaskRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        ctx = await _require(request, response, "runs:write")
        is_jsonrpc = payload.jsonrpc == "2.0" and payload.params is not None
        params = payload.params if is_jsonrpc and payload.params is not None else {}

        raw_msg = params.get("message") if is_jsonrpc else payload.message
        if not isinstance(raw_msg, dict) or not isinstance(raw_msg.get("parts"), list):
            raise HTTPException(
                status_code=422,
                detail="A2A task requires message object with 'parts' list",
            )

        agent_name = str(params.get("agent") or payload.agent)
        task_id = params.get("id") if is_jsonrpc else payload.id
        require_approval = bool(
            params.get("require_human_approval", payload.require_human_approval)
        )
        if not require_approval and not ctx.has_permission("runs:approve"):
            raise HTTPException(
                status_code=403,
                detail=(
                    "Bypassing decision_gate (require_human_approval=false) requires "
                    "'runs:approve' permission"
                ),
            )
        metadata = dict(params.get("metadata") or payload.metadata)
        message_obj = A2AMessage(
            role=str(raw_msg.get("role", "user")),
            parts=list(raw_msg["parts"]),
        )
        raw_text = message_obj.extract_text()
        if raw_text:
            inj = _A2A_INJECTION_DETECTOR.detect(raw_text)
            if inj.detected:
                if audit_logger is not None:
                    await audit_logger.log(
                        AuditEvent(
                            event_type=AuditEventType.AGENT_FAILED,
                            timestamp=datetime.now(UTC),
                            user_id=ctx.user_id,
                            subject_id=None,
                            action="Blocked A2A task payload (OWASP LLM01 prompt injection)",
                            resource_type="a2a_task",
                            resource_id=str(task_id or "pending"),
                            result="denied",
                            metadata={
                                "tenant_id": ctx.tenant_id,
                                "confidence": inj.confidence,
                                "category": inj.category.value if inj.category else "unknown",
                            },
                        )
                    )
                raise HTTPException(
                    status_code=400,
                    detail="A2A task payload blocked by OWASP LLM01 prompt injection guard",
                )

        task = await a2a_dispatcher.send_task(
            tenant_id=ctx.tenant_id,
            user_id=ctx.user_id,
            message=message_obj,
            agent_name=agent_name,
            task_id=str(task_id) if task_id else None,
            require_human_approval=require_approval,
            metadata=metadata,
        )

        if audit_logger is not None:
            await audit_logger.log(
                AuditEvent(
                    event_type=AuditEventType.AGENT_STARTED,
                    timestamp=datetime.now(UTC),
                    user_id=ctx.user_id,
                    subject_id=None,
                    action=f"Dispatched A2A task {task.id} to {agent_name}",
                    resource_type="a2a_task",
                    resource_id=task.id,
                    result="success",
                    metadata={"tenant_id": ctx.tenant_id, "state": task.state.value},
                )
            )

        if is_jsonrpc:
            return {"jsonrpc": "2.0", "id": payload.id, "result": task.to_dict()}
        return task.to_dict()

    @router.post("/api/v1/a2a/tasks/{task_id}/cancel")
    async def cancel_a2a_task(
        task_id: str,
        payload: A2ACancelTaskRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Cancel a running or waiting A2A task and emit cancellation telemetry."""
        ctx = await _require(request, response, "runs:write")
        task = await a2a_dispatcher.cancel_task(
            task_id,
            tenant_id=ctx.tenant_id,
            user_id=ctx.user_id,
            reason=payload.reason,
        )
        if task is None:
            raise HTTPException(status_code=404, detail=f"A2A task '{task_id}' not found")
        if audit_logger is not None:
            await audit_logger.log(
                AuditEvent(
                    event_type=AuditEventType.AGENT_FAILED,
                    timestamp=datetime.now(UTC),
                    user_id=ctx.user_id,
                    subject_id=None,
                    action=f"Cancelled A2A task {task.id}",
                    resource_type="a2a_task",
                    resource_id=task.id,
                    result="cancelled",
                    metadata={"tenant_id": ctx.tenant_id, "reason": payload.reason},
                )
            )
        return task.to_dict()

    @router.post("/api/v1/a2a")
    async def a2a_jsonrpc_endpoint(
        payload: dict[str, Any],
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Unified JSON-RPC 2.0 A2A endpoint (``tasks/send``, ``tasks/get``, ``tasks/cancel``)."""
        req_id = payload.get("id")
        method = str(payload.get("method") or "")
        raw_params = payload.get("params")
        params: dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}
        if method == "tasks/get":
            ctx = await _require(request, response, "runs:read")
            task = await a2a_dispatcher.get_task(
                str(params.get("id") or ""), tenant_id=ctx.tenant_id
            )
            if task is None:
                raise HTTPException(status_code=404, detail="A2A task not found")
            return {"jsonrpc": "2.0", "id": req_id, "result": task.to_dict()}
        if method == "tasks/cancel":
            ctx = await _require(request, response, "runs:write")
            task = await a2a_dispatcher.cancel_task(
                str(params.get("id") or ""),
                tenant_id=ctx.tenant_id,
                user_id=ctx.user_id,
                reason=str(params.get("reason") or ""),
            )
            if task is None:
                raise HTTPException(status_code=404, detail="A2A task not found")
            return {"jsonrpc": "2.0", "id": req_id, "result": task.to_dict()}
        if method == "tasks/send":
            send_req = A2ASendTaskRequest(
                id=str(req_id) if req_id is not None else None,
                jsonrpc="2.0",
                method="tasks/send",
                params=params,
            )
            return await send_a2a_task(send_req, request, response)
        raise HTTPException(status_code=400, detail=f"Unsupported A2A method '{method}'")

    @router.get("/api/v1/a2a/tasks/{task_id}")
    async def get_a2a_task(
        task_id: str,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        ctx = await _require(request, response, "runs:read")
        task = await a2a_dispatcher.get_task(task_id, tenant_id=ctx.tenant_id)
        if task is None:
            raise HTTPException(status_code=404, detail=f"A2A task '{task_id}' not found")
        return task.to_dict()

    @router.get("/api/v1/a2a/tasks/{task_id}/events")
    async def stream_a2a_task_events(
        task_id: str,
        request: Request,
        response: Response,
        after_seq: int = Query(default=0, ge=0),
        follow: bool = Query(default=True),
        timeout_seconds: float = Query(default=15.0, ge=0.2, le=120.0),
    ) -> StreamingResponse:
        """Stream A2A task status and artifact updates over Server-Sent Events (SSE)."""
        ctx = await _require(request, response, "runs:read")
        task = await a2a_dispatcher.get_task(task_id, tenant_id=ctx.tenant_id)
        if task is None:
            raise HTTPException(status_code=404, detail=f"A2A task '{task_id}' not found")
        last_evt_hdr = (request.headers.get("last-event-id") or "").strip()
        cursor = after_seq
        if last_evt_hdr.isdigit():
            cursor = max(cursor, int(last_evt_hdr))
        return StreamingResponse(
            bus.stream_sse(
                task_id,
                tenant_id=ctx.tenant_id,
                after_seq=cursor,
                follow=follow,
                idle_timeout_seconds=timeout_seconds,
            ),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                "X-Tenant-ID": ctx.tenant_id,
            },
        )

    @router.post("/api/v1/mcp")
    async def mcp_jsonrpc_endpoint(
        payload: dict[str, Any],
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Authenticated, RBAC + Cedar-governed MCP JSON-RPC 2.0 endpoint."""
        method = str(payload.get("method", ""))
        required_perm = "runs:write" if method == "tools/call" else "agents:read"
        ctx = await _require(request, response, required_perm)
        agent_name = (request.headers.get("x-agent-name") or "discovery").strip() or "discovery"
        allowed_agents = _ROLE_ALLOWED_MCP_AGENTS.get(
            ctx.role, _ROLE_ALLOWED_MCP_AGENTS["viewer"]
        )
        if allowed_agents is not None and agent_name not in allowed_agents:
            raise HTTPException(
                status_code=403,
                detail=(
                    f"Role '{ctx.role}' is not authorized to invoke MCP as agent '{agent_name}'"
                ),
            )
        return await mcp_server.handle_jsonrpc(
            payload,
            agent_name=agent_name,
            tenant_id=ctx.tenant_id,
            user_id=ctx.user_id,
        )

    return router
