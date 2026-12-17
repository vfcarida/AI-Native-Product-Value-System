"""
Control Plane REST API for multi-tenant Value Stream Runs, durable HITL
approvals, and Agent Registry introspection (EVO-P3-02 & EVO-P3-05).

Endpoints:
- ``POST /api/v1/runs``: Create and start a tenant-scoped value stream run
- ``GET  /api/v1/runs``: List runs belonging to the authenticated tenant
- ``GET  /api/v1/runs/{run_id}``: Inspect run status, stages, artifacts, and approvals
- ``POST /api/v1/runs/{run_id}/approve``: Approve pending HITL gate and resume run
- ``POST /api/v1/runs/{run_id}/reject``: Reject pending HITL gate and cancel run
- ``GET  /api/v1/agents``: List registered PVS agents, capabilities, and schemas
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
from product_value_system.api.worker import DurableRunWorker, RunEventBus, RunJobQueue
from product_value_system.compliance.audit_logger import (
    AuditEvent,
    AuditEventType,
    AuditLogger,
)
from product_value_system.finops.distributed_budget import (
    DistributedFinOpsBudget,
    SquadBudgetExceededError,
)
from product_value_system.persistence.platform_store import (
    PlatformCatalogStore,
)
from product_value_system.persistence.run_store import (
    ApprovalRecord,
    DurableRunRecord,
    DurableRunStore,
    new_approval_id,
    new_run_id,
)
from product_value_system.workflows.engine import WorkflowEngine

DEFAULT_AGENT_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "name": "discovery-agent",
        "version": "1.0.0",
        "stage": "discovery",
        "capabilities": ["problem_analysis", "evidence_synthesis", "opportunity_mapping"],
    },
    {
        "name": "specification-agent",
        "version": "1.0.0",
        "stage": "specification",
        "capabilities": ["executable_specs", "acceptance_criteria", "contract_validation"],
    },
    {
        "name": "architecture-review-agent",
        "version": "1.0.0",
        "stage": "review",
        "capabilities": ["architecture_review", "boundary_analysis", "adr_compliance"],
    },
    {
        "name": "security-review-agent",
        "version": "1.0.0",
        "stage": "review",
        "capabilities": ["owasp_review", "cedar_policy_check", "secret_scanning"],
    },
    {
        "name": "build-agent",
        "version": "1.0.0",
        "stage": "build",
        "capabilities": ["code_generation", "test_generation", "sandbox_execution"],
    },
    {
        "name": "brownfield-agent",
        "version": "1.0.0",
        "stage": "modernization",
        "capabilities": ["git_forensics", "modularity_detection", "strangler_fig_acl"],
    },
    {
        "name": "measurement-agent",
        "version": "1.0.0",
        "stage": "learn",
        "capabilities": ["outcome_tracking", "ab_evaluation", "feedback_synthesis"],
    },
)


class CreateRunRequest(BaseModel):
    """Validation schema for create run request configuration and payloads."""
    problem_id: str = Field(min_length=1, max_length=120)
    title: str = Field(min_length=1, max_length=300)
    description: str = Field(default="", max_length=10_000)
    require_human_approval: bool = True
    execute_async: bool = False
    repo_id: str | None = Field(default=None, max_length=128)
    jira_issue_key: str | None = Field(default=None, max_length=64)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ApprovalDecisionRequest(BaseModel):
    """Validation schema for approval decision request configuration and payloads."""
    comment: str = Field(default="", max_length=1000)


async def _log_audit(
    audit_logger: AuditLogger | None,
    *,
    event_type: AuditEventType,
    ctx: TenantContext,
    action: str,
    resource_id: str,
    result: str,
    metadata: dict[str, Any] | None = None,
    request: Request | None = None,
) -> None:
    if audit_logger is None:
        return
    await audit_logger.log(
        AuditEvent(
            event_type=event_type,
            timestamp=datetime.now(UTC),
            user_id=ctx.user_id,
            subject_id=None,
            action=action,
            resource_type="value_stream_run",
            resource_id=resource_id,
            result=result,
            metadata={"tenant_id": ctx.tenant_id, **(metadata or {})},
            client_ip=request.client.host if request and request.client else None,
            user_agent=request.headers.get("user-agent") if request else None,
        )
    )


def create_control_plane_router(
    *,
    run_store: DurableRunStore,
    authenticator: ControlPlaneAuthenticator,
    rate_limiter: DistributedRateLimiter | None = None,
    audit_logger: AuditLogger | None = None,
    agents_catalog: list[dict[str, Any]] | None = None,
    job_queue: RunJobQueue | None = None,
    event_bus: RunEventBus | None = None,
    worker: DurableRunWorker | None = None,
    platform_store: PlatformCatalogStore | None = None,
    finops_budget: DistributedFinOpsBudget | None = None,
    workflow_engine: WorkflowEngine | None = None,
) -> APIRouter:
    """Create authenticated, tenant-isolated Control Plane REST API router."""
    router = APIRouter(prefix="/api/v1", tags=["control-plane"])
    limiter = rate_limiter or DistributedRateLimiter()
    catalog = list(agents_catalog) if agents_catalog is not None else list(DEFAULT_AGENT_CATALOG)
    bus = event_bus or RunEventBus(job_queue)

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
            await _log_audit(
                audit_logger,
                event_type=AuditEventType.USER_LOGIN_FAILED,
                ctx=ctx,
                action=f"Denied missing permission '{permission}'",
                resource_id=request.url.path,
                result="denied",
                request=request,
            )
            raise HTTPException(
                status_code=403,
                detail=f"Missing required permission '{permission}'",
            )
        return ctx

    @router.get("/agents")
    async def list_agents(request: Request, response: Response) -> dict[str, Any]:
        ctx = await _require(request, response, "agents:read")
        return {
            "tenant_id": ctx.tenant_id,
            "count": len(catalog),
            "agents": catalog,
        }

    @router.post("/runs", status_code=201)
    async def create_run(
        payload: CreateRunRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        ctx = await _require(request, response, "runs:write")
        now = datetime.now(UTC)
        run_id = new_run_id()

        if finops_budget is not None:
            try:
                await finops_budget.check_can_start(ctx.tenant_id)
            except SquadBudgetExceededError as exc:
                await _log_audit(
                    audit_logger,
                    event_type=AuditEventType.AGENT_FAILED,
                    ctx=ctx,
                    action=f"Blocked run creation for squad '{ctx.tenant_id}': FinOps cap reached",
                    resource_id=run_id,
                    result="denied",
                    metadata={
                        "problem_id": payload.problem_id,
                        "budget": exc.status.to_dict(),
                    },
                    request=request,
                )
                raise HTTPException(
                    status_code=402,
                    detail={
                        "error_code": "budget_exceeded",
                        "message": str(exc),
                        "budget": exc.status.to_dict(),
                    },
                ) from exc

        repo_policy: dict[str, Any] | None = None
        if payload.repo_id and platform_store is not None:
            repo_rec = await platform_store.get_repository(
                payload.repo_id, squad_id=ctx.tenant_id
            )
            if repo_rec is None:
                raise HTTPException(
                    status_code=404,
                    detail=f"Repository '{payload.repo_id}' not found in squad '{ctx.tenant_id}'",
                )
            repo_policy = {
                "repo_id": repo_rec.repo_id,
                "github_full_name": repo_rec.github_full_name,
                "default_branch": repo_rec.default_branch,
                "tier": repo_rec.tier,
                "required_approvals": int(repo_rec.required_approvals or 1),
                "required_roles": list(repo_rec.required_roles or ("approver",)),
                "block_self_approval": repo_rec.tier == "tier-1",
                "sandbox_image": repo_rec.sandbox_image,
                "allowed_egress_domains": list(repo_rec.allowed_egress_domains),
            }

        extra_payload: dict[str, Any] = {}
        if payload.repo_id:
            extra_payload["repo_id"] = payload.repo_id
        if payload.jira_issue_key:
            extra_payload["jira_issue_key"] = payload.jira_issue_key
        if repo_policy is not None:
            extra_payload["repository_policy"] = repo_policy

        effective_require_approval = payload.require_human_approval or (
            repo_policy is not None and repo_policy["tier"] == "tier-1"
        )

        if payload.execute_async and (workflow_engine is not None or job_queue is not None):
            exec_backend = (
                workflow_engine.backend_name if workflow_engine is not None else "async_worker"
            )
            record = DurableRunRecord(
                run_id=run_id,
                tenant_id=ctx.tenant_id,
                problem_id=payload.problem_id,
                problem_payload={
                    "title": payload.title,
                    "description": payload.description,
                    "metadata": payload.metadata,
                    "execution_mode": "async_worker",
                    "workflow_backend": exec_backend,
                    "require_human_approval": effective_require_approval,
                    **extra_payload,
                },
                status="pending",
                current_stage="queued",
                created_by=ctx.user_id,
                created_at=now,
                updated_at=now,
                completed_at=None,
                stages={"queued": {"status": "pending", "queued_at": now.isoformat()}},
            )
            await run_store.create_run(record)
            if workflow_engine is not None:
                workflow_or_job_id = await workflow_engine.start_run(
                    record,
                    require_human_approval=effective_require_approval,
                )
            else:
                assert job_queue is not None
                job = await job_queue.enqueue(
                    run_id=run_id,
                    tenant_id=ctx.tenant_id,
                    job_type="start",
                    payload={"require_human_approval": effective_require_approval},
                )
                workflow_or_job_id = job.job_id
                if worker is not None:
                    worker.notify()
            await bus.publish(
                run_id=run_id,
                tenant_id=ctx.tenant_id,
                event_type="run.queued",
                stage_name="queued",
                payload={
                    "job_id": workflow_or_job_id,
                    "workflow_backend": exec_backend,
                    "problem_id": payload.problem_id,
                },
            )
            await _log_audit(
                audit_logger,
                event_type=AuditEventType.AGENT_STARTED,
                ctx=ctx,
                action=(
                    f"Enqueued async value stream run {run_id} "
                    f"(backend={exec_backend}, id={workflow_or_job_id})"
                ),
                resource_id=run_id,
                result="success",
                metadata={
                    "problem_id": payload.problem_id,
                    "job_id": workflow_or_job_id,
                    "workflow_backend": exec_backend,
                },
                request=request,
            )
            out = record.to_dict()
            out["job_id"] = workflow_or_job_id
            out["workflow_id"] = workflow_or_job_id
            return out

        stages: dict[str, dict[str, Any]] = {
            "problem_analysis": {
                "status": "completed",
                "completed_at": now.isoformat(),
            },
            "discovery": {
                "status": "completed",
                "completed_at": now.isoformat(),
            },
        }

        if effective_require_approval:
            initial_status = "waiting_approval"
            current_stage = "decision_gate"
            completed_at = None
            gate_stage: dict[str, Any] = {
                "status": "waiting_approval",
                "requested_at": now.isoformat(),
            }
            if repo_policy is not None:
                gate_stage["tier"] = repo_policy["tier"]
                gate_stage["required_approvals"] = repo_policy["required_approvals"]
                gate_stage["required_roles"] = repo_policy["required_roles"]
                gate_stage["approvals_received"] = 0
            stages["decision_gate"] = gate_stage
        else:
            initial_status = "completed"
            current_stage = "completed"
            completed_at = now
            stages["decision_gate"] = {"status": "skipped", "completed_at": now.isoformat()}
            stages["specification"] = {"status": "completed", "completed_at": now.isoformat()}

        record = DurableRunRecord(
            run_id=run_id,
            tenant_id=ctx.tenant_id,
            problem_id=payload.problem_id,
            problem_payload={
                "title": payload.title,
                "description": payload.description,
                "metadata": payload.metadata,
                **extra_payload,
            },
            status=initial_status,
            current_stage=current_stage,
            created_by=ctx.user_id,
            created_at=now,
            updated_at=now,
            completed_at=completed_at,
            stages=stages,
        )
        await run_store.create_run(record)

        await bus.publish(
            run_id=run_id,
            tenant_id=ctx.tenant_id,
            event_type="run.started",
            stage_name="discovery",
            payload={"problem_id": payload.problem_id},
        )
        if effective_require_approval:
            approval = ApprovalRecord(
                approval_id=new_approval_id(),
                run_id=run_id,
                tenant_id=ctx.tenant_id,
                stage_name="decision_gate",
                status="pending",
                requested_at=now,
            )
            await run_store.create_approval(approval)
            record.approvals.append(approval)
            await bus.publish(
                run_id=run_id,
                tenant_id=ctx.tenant_id,
                event_type="hitl.approval_requested",
                stage_name="decision_gate",
                payload={
                    "approval_id": approval.approval_id,
                    **(
                        {
                            "tier": repo_policy["tier"],
                            "required_approvals": repo_policy["required_approvals"],
                            "required_roles": repo_policy["required_roles"],
                        }
                        if repo_policy is not None
                        else {}
                    ),
                },
            )
        else:
            await bus.publish(
                run_id=run_id,
                tenant_id=ctx.tenant_id,
                event_type="run.completed",
                stage_name="completed",
                payload={"problem_id": payload.problem_id},
            )

        await _log_audit(
            audit_logger,
            event_type=AuditEventType.AGENT_STARTED,
            ctx=ctx,
            action=f"Created value stream run {run_id} (status={initial_status})",
            resource_id=run_id,
            result="success",
            metadata={"problem_id": payload.problem_id, "status": initial_status},
            request=request,
        )
        return record.to_dict()

    @router.get("/runs")
    async def list_runs(
        request: Request,
        response: Response,
        status: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        ctx = await _require(request, response, "runs:read")
        runs = await run_store.list_runs(
            tenant_id=ctx.tenant_id,
            status=status,
            limit=limit,
            offset=offset,
        )
        return {
            "tenant_id": ctx.tenant_id,
            "count": len(runs),
            "runs": [r.to_dict() for r in runs],
        }

    @router.get("/runs/{run_id}")
    async def get_run(
        run_id: str,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        ctx = await _require(request, response, "runs:read")
        rec = await run_store.get_run(run_id, tenant_id=ctx.tenant_id)
        if rec is None:
            raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")
        return rec.to_dict()

    @router.get("/runs/{run_id}/events")
    async def stream_run_events(
        run_id: str,
        request: Request,
        response: Response,
        after_seq: int = Query(default=0, ge=0),
        follow: bool = Query(default=True),
        timeout_seconds: float = Query(default=15.0, ge=0.2, le=120.0),
    ) -> StreamingResponse:
        """Stream durable and live lifecycle events for a run via Server-Sent Events (SSE)."""
        ctx = await _require(request, response, "runs:read")
        rec = await run_store.get_run(run_id, tenant_id=ctx.tenant_id)
        if rec is None:
            raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")

        last_evt_hdr = (request.headers.get("last-event-id") or "").strip()
        cursor = after_seq
        if last_evt_hdr.isdigit():
            cursor = max(cursor, int(last_evt_hdr))

        return StreamingResponse(
            bus.stream_sse(
                run_id,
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

    @router.post("/runs/{run_id}/approve")
    async def approve_run(
        run_id: str,
        body: ApprovalDecisionRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        ctx = await _require(request, response, "runs:approve")
        rec = await run_store.get_run(run_id, tenant_id=ctx.tenant_id)
        if rec is None:
            raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")
        if rec.status != "waiting_approval":
            raise HTTPException(
                status_code=409,
                detail=f"Run '{run_id}' is not waiting for approval (status={rec.status})",
            )

        repo_policy = rec.problem_payload.get("repository_policy")
        quorum_payload: dict[str, Any] | None = None
        if isinstance(repo_policy, dict) and platform_store is not None:
            req_approvals = max(1, int(repo_policy.get("required_approvals", 1)))
            req_roles = tuple(str(r) for r in (repo_policy.get("required_roles") or ["approver"]))
            block_self = bool(repo_policy.get("block_self_approval", False))
            pending_apr = next((a for a in rec.approvals if a.status == "pending"), None)
            if pending_apr is None:
                raise HTTPException(status_code=409, detail="No pending approval gate found")
            if req_approvals > 1 or block_self or "appsec" in req_roles:
                try:
                    quorum = await platform_store.record_approval_vote(
                        approval_id=pending_apr.approval_id,
                        run_id=run_id,
                        tenant_id=ctx.tenant_id,
                        actor_user_id=ctx.user_id,
                        actor_role=ctx.role,
                        decision="approved",
                        comment=body.comment,
                        required_approvals=req_approvals,
                        required_roles=req_roles,
                        run_created_by=rec.created_by,
                        block_self_approval=block_self,
                    )
                except PermissionError as exc:
                    raise HTTPException(status_code=403, detail=str(exc)) from exc
                except ValueError as exc:
                    raise HTTPException(status_code=409, detail=str(exc)) from exc

                quorum_payload = quorum.to_dict()
                if not quorum.is_satisfied:
                    now = datetime.now(UTC)
                    gate = dict(rec.stages.get("decision_gate") or {})
                    gate.update(
                        {
                            "status": "waiting_approval",
                            "updated_at": now.isoformat(),
                            "quorum": quorum_payload,
                        }
                    )
                    rec.stages["decision_gate"] = gate
                    await run_store.update_run(rec)
                    await bus.publish(
                        run_id=run_id,
                        tenant_id=ctx.tenant_id,
                        event_type="hitl.approval_progress",
                        stage_name="decision_gate",
                        payload={
                            "approval_id": pending_apr.approval_id,
                            "actor_user_id": ctx.user_id,
                            "actor_role": ctx.role,
                            "approvals_received": quorum.approvals_received,
                            "required_approvals": quorum.required_approvals,
                            "missing_roles": list(quorum.missing_roles),
                        },
                    )
                    await _log_audit(
                        audit_logger,
                        event_type=AuditEventType.AGENT_STARTED,
                        ctx=ctx,
                        action=f"Recorded partial HITL quorum vote for run {run_id}",
                        resource_id=run_id,
                        result="success",
                        metadata={
                            "approval_id": pending_apr.approval_id,
                            "quorum": quorum_payload,
                        },
                        request=request,
                    )
                    is_async_partial = rec.problem_payload.get("execution_mode") == "async_worker"
                    if workflow_engine is not None and is_async_partial:
                        await workflow_engine.signal_approval(
                            run_id,
                            tenant_id=ctx.tenant_id,
                            actor_user_id=ctx.user_id,
                            actor_role=ctx.role,
                            comment=body.comment,
                            quorum_satisfied=False,
                        )
                    updated_partial = await run_store.get_run(run_id, tenant_id=ctx.tenant_id)
                    assert updated_partial is not None
                    out_partial = updated_partial.to_dict()
                    out_partial["quorum"] = quorum_payload
                    return out_partial

        resolved = await run_store.resolve_approval(
            run_id=run_id,
            tenant_id=ctx.tenant_id,
            decision="approved",
            decided_by=ctx.user_id,
            comment=body.comment,
        )
        if resolved is None:
            raise HTTPException(status_code=409, detail="No pending approval gate found")

        now = datetime.now(UTC)
        is_async = rec.problem_payload.get("execution_mode") == "async_worker"
        gate_done: dict[str, Any] = {
            "status": "completed",
            "approved_by": ctx.user_id,
            "completed_at": now.isoformat(),
        }
        if quorum_payload is not None:
            gate_done["quorum"] = quorum_payload
        rec.stages["decision_gate"] = gate_done
        if is_async and (workflow_engine is not None or job_queue is not None):
            rec.status = "running"
            rec.current_stage = "build"
            rec.completed_at = None
        else:
            rec.stages["specification"] = {"status": "completed", "completed_at": now.isoformat()}
            rec.status = "completed"
            rec.current_stage = "completed"
            rec.completed_at = now
        await run_store.update_run(rec)

        await bus.publish(
            run_id=run_id,
            tenant_id=ctx.tenant_id,
            event_type="hitl.approval_resolved",
            stage_name="decision_gate",
            payload={
                "decision": "approved",
                "decided_by": ctx.user_id,
                "approval_id": resolved.approval_id,
                "comment": body.comment,
                **({"quorum": quorum_payload} if quorum_payload is not None else {}),
            },
        )
        if is_async and workflow_engine is not None:
            await workflow_engine.signal_approval(
                run_id,
                tenant_id=ctx.tenant_id,
                actor_user_id=ctx.user_id,
                actor_role=ctx.role,
                comment=body.comment,
                quorum_satisfied=True,
            )
        elif is_async and job_queue is not None:
            await job_queue.enqueue(
                run_id=run_id,
                tenant_id=ctx.tenant_id,
                job_type="resume",
                payload={"approved_by": ctx.user_id},
            )
            if worker is not None:
                worker.notify()
        else:
            await bus.publish(
                run_id=run_id,
                tenant_id=ctx.tenant_id,
                event_type="run.completed",
                stage_name="completed",
                payload={"approved_by": ctx.user_id},
            )

        updated = await run_store.get_run(run_id, tenant_id=ctx.tenant_id)
        assert updated is not None

        await _log_audit(
            audit_logger,
            event_type=AuditEventType.AGENT_COMPLETED,
            ctx=ctx,
            action=f"Approved HITL gate for run {run_id}",
            resource_id=run_id,
            result="success",
            metadata={
                "approval_id": resolved.approval_id,
                "comment": body.comment,
                **({"quorum": quorum_payload} if quorum_payload is not None else {}),
            },
            request=request,
        )
        out = updated.to_dict()
        if quorum_payload is not None:
            out["quorum"] = quorum_payload
        return out

    @router.post("/runs/{run_id}/reject")
    async def reject_run(
        run_id: str,
        body: ApprovalDecisionRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        ctx = await _require(request, response, "runs:approve")
        rec = await run_store.get_run(run_id, tenant_id=ctx.tenant_id)
        if rec is None:
            raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")
        if rec.status != "waiting_approval":
            raise HTTPException(
                status_code=409,
                detail=f"Run '{run_id}' is not waiting for approval (status={rec.status})",
            )

        resolved = await run_store.resolve_approval(
            run_id=run_id,
            tenant_id=ctx.tenant_id,
            decision="rejected",
            decided_by=ctx.user_id,
            comment=body.comment,
        )
        if resolved is None:
            raise HTTPException(status_code=409, detail="No pending approval gate found")

        now = datetime.now(UTC)
        rec.stages["decision_gate"] = {
            "status": "rejected",
            "rejected_by": ctx.user_id,
            "completed_at": now.isoformat(),
        }
        rec.status = "cancelled"
        rec.current_stage = "decision_gate"
        rec.completed_at = now
        await run_store.update_run(rec)

        if (
            workflow_engine is not None
            and rec.problem_payload.get("execution_mode") == "async_worker"
        ):
            await workflow_engine.signal_rejection(
                run_id,
                tenant_id=ctx.tenant_id,
                actor_user_id=ctx.user_id,
                comment=body.comment,
            )

        await bus.publish(
            run_id=run_id,
            tenant_id=ctx.tenant_id,
            event_type="hitl.approval_resolved",
            stage_name="decision_gate",
            payload={
                "decision": "rejected",
                "decided_by": ctx.user_id,
                "approval_id": resolved.approval_id,
                "comment": body.comment,
            },
        )
        await bus.publish(
            run_id=run_id,
            tenant_id=ctx.tenant_id,
            event_type="run.cancelled",
            stage_name="decision_gate",
            payload={"comment": body.comment},
        )

        updated = await run_store.get_run(run_id, tenant_id=ctx.tenant_id)
        assert updated is not None

        await _log_audit(
            audit_logger,
            event_type=AuditEventType.AGENT_FAILED,
            ctx=ctx,
            action=f"Rejected HITL gate for run {run_id}",
            resource_id=run_id,
            result="denied",
            metadata={"approval_id": resolved.approval_id, "comment": body.comment},
            request=request,
        )
        return updated.to_dict()

    return router
