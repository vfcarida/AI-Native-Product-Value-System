"""Multiplayer Mission Control, Git-Worktree Milestones & Inline Diff Review Router (Wave 18).

Exposes authenticated, multi-tenant routes under ``/api/v1/missions``:
- ``GET /api/v1/missions``: list tenant Missions + Task Matrix counts
- ``POST /api/v1/missions``: create a Multi-Milestone Mission with isolated Git Worktrees
- ``GET /api/v1/missions/{mission_id}``: fetch full Mission, milestones, diffs & alerts
- ``POST /api/v1/missions/{mission_id}/control``: mid-flight pause/resume/steer/advance/cancel
- ``POST /api/v1/missions/{mission_id}/milestones/{milestone_id}/comments``: inline diff comment
  with optional 1-click Agent Re-Prompt verified by AST Assertion & Anti-Shortcut guards
- ``POST /api/v1/missions/{mission_id}/moving-target-check``: Moving-Target Parity Drift watcher
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from product_value_system.api.auth import (
    ControlPlaneAuthenticator,
    DistributedRateLimiter,
    TenantContext,
)
from product_value_system.compliance.audit_logger import AuditEvent, AuditEventType, AuditLogger
from product_value_system.fabric.missions import (
    VALID_CONTROL_ACTIONS,
    MissionRecord,
    add_inline_diff_comment_and_reprompt,
    apply_mission_control,
    build_default_milestones,
    check_moving_target_drift,
    new_mission_id,
)

logger = logging.getLogger(__name__)


class CreateMissionRequest(BaseModel):
    """Payload to launch a new Multi-Milestone Mission with clean-context Git worktrees."""

    title: str = Field(min_length=4, max_length=200)
    objective: str = Field(min_length=10, max_length=4000)
    spec_id: str | None = None
    budget_tier: str = Field(default="$$", pattern=r"^\${1,3}$")
    isolation_mode: str = Field(default="git_worktree", pattern="^(git_worktree|microvm)$")
    target_paths: list[str] = Field(default_factory=list)


class MissionControlRequest(BaseModel):
    """Mid-flight control directive (pause, resume, steer, advance, cancel)."""

    action: str = Field(pattern="^(pause|resume|steer|cancel|advance)$")
    steering_note: str = Field(default="", max_length=2000)
    milestone_id: str | None = None
    updated_plan_steps: list[str] | None = None


class InlineDiffCommentRequest(BaseModel):
    """Inline Split-Diff review comment with optional 1-click Agent Re-Prompt."""

    file_path: str = Field(min_length=1, max_length=256)
    line: int = Field(default=1, ge=1)
    body: str = Field(min_length=3, max_length=2000)
    trigger_reprompt: bool = True


class MovingTargetCheckRequest(BaseModel):
    """Base-branch commit check for Anthropic Moving-Target Parity Drift."""

    base_commit_sha: str = Field(min_length=4, max_length=64)
    changed_files: list[str] = Field(min_length=1)
    create_board_item: bool = False


async def _emit_mission_audit(
    audit_logger: AuditLogger | None,
    ctx: TenantContext,
    action: str,
    mission_id: str,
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
                resource_type="mission",
                resource_id=mission_id,
                result="success",
                metadata={"tenant_id": ctx.tenant_id, **dict(metadata or {})},
            )
        )
    except Exception as exc:
        logger.warning("Failed to write mission audit '%s': %s", action, exc)


def _summarize_task_matrix(missions: list[MissionRecord]) -> dict[str, int]:
    """Compute Fleet Task Matrix counts across all mission milestones."""
    counts = {"queued": 0, "working": 0, "waiting_human": 0, "paused": 0, "shipped": 0}
    for m in missions:
        for ms in m.milestones:
            st = str(ms.get("status", "queued"))
            if st in counts:
                counts[st] += 1
    return counts


def create_missions_router(
    *,
    mission_store: Any,
    authenticator: ControlPlaneAuthenticator,
    rate_limiter: DistributedRateLimiter | None = None,
    audit_logger: AuditLogger | None = None,
    delivery_store: Any | None = None,
    idp_event_bus: Any | None = None,
) -> APIRouter:
    """Create the authenticated ``/api/v1/missions`` Multiplayer Mission Control router."""
    limiter = rate_limiter or DistributedRateLimiter()
    router = APIRouter(prefix="/api/v1/missions", tags=["missions"])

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
    async def list_missions(request: Request, response: Response) -> dict[str, Any]:
        """List multiplayer Missions and aggregate Fleet Task Matrix milestone counts."""
        ctx = await _require(request, response, "agents:read")
        await mission_store.ensure_seeded(ctx.tenant_id)
        missions = await mission_store.list_missions(tenant_id=ctx.tenant_id)
        return {
            "count": len(missions),
            "task_matrix": _summarize_task_matrix(missions),
            "missions": [m.to_dict() for m in missions],
        }

    @router.post("", status_code=201)
    async def create_mission(
        body: CreateMissionRequest, request: Request, response: Response
    ) -> dict[str, Any]:
        """Create a new Multi-Milestone Mission with clean-context Git worktrees."""
        ctx = await _require(request, response, "runs:write")
        await mission_store.ensure_seeded(ctx.tenant_id)
        mid = new_mission_id()
        milestones = build_default_milestones(
            mid,
            body.title.strip(),
            [p.strip() for p in body.target_paths if p.strip()],
            isolation_mode=body.isolation_mode,
        )
        mission = MissionRecord(
            mission_id=mid,
            tenant_id=ctx.tenant_id,
            title=body.title.strip(),
            objective=body.objective.strip(),
            status="waiting_human",
            spec_id=body.spec_id,
            budget_tier=body.budget_tier,
            milestones=milestones,
            participants=[ctx.user_id, "@pvs-blueprint-agent"],
            created_by=ctx.user_id,
        )
        saved = await mission_store.upsert_mission(mission)
        await _emit_mission_audit(audit_logger, ctx, "mission.create", saved.mission_id)
        if idp_event_bus is not None:
            idp_event_bus.publish(
                ctx.tenant_id,
                "mission.updated",
                {"mission_id": saved.mission_id, "status": saved.status},
            )
        return dict(saved.to_dict())

    @router.get("/{mission_id}")
    async def get_mission(mission_id: str, request: Request, response: Response) -> dict[str, Any]:
        """Fetch full details for one Mission including split-diffs and comments."""
        ctx = await _require(request, response, "agents:read")
        await mission_store.ensure_seeded(ctx.tenant_id)
        mission = await mission_store.get_mission(mission_id, tenant_id=ctx.tenant_id)
        if mission is None:
            raise HTTPException(status_code=404, detail="Mission not found")
        return dict(mission.to_dict())

    @router.post("/{mission_id}/control")
    async def control_mission(
        mission_id: str,
        body: MissionControlRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Execute mid-flight pause, resume, steer (plan edit), advance, or cancel."""
        ctx = await _require(request, response, "runs:write")
        await mission_store.ensure_seeded(ctx.tenant_id)
        if body.action not in VALID_CONTROL_ACTIONS:
            raise HTTPException(status_code=400, detail=f"Invalid action '{body.action}'")
        mission = await mission_store.get_mission(mission_id, tenant_id=ctx.tenant_id)
        if mission is None:
            raise HTTPException(status_code=404, detail="Mission not found")

        updated, detail = apply_mission_control(
            mission,
            action=body.action,
            actor=ctx.user_id,
            steering_note=body.steering_note,
            milestone_id=body.milestone_id,
            updated_plan_steps=body.updated_plan_steps,
        )
        saved = await mission_store.upsert_mission(updated)
        await _emit_mission_audit(
            audit_logger, ctx, f"mission.{body.action}", saved.mission_id, {"detail": detail}
        )
        return {"detail": detail, "mission": saved.to_dict()}

    @router.post("/{mission_id}/milestones/{milestone_id}/comments", status_code=201)
    async def comment_and_reprompt_milestone(
        mission_id: str,
        milestone_id: str,
        body: InlineDiffCommentRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Post an inline split-diff comment and optionally run 1-click guarded Agent Re-Prompt."""
        ctx = await _require(request, response, "runs:write")
        await mission_store.ensure_seeded(ctx.tenant_id)
        mission = await mission_store.get_mission(mission_id, tenant_id=ctx.tenant_id)
        if mission is None:
            raise HTTPException(status_code=404, detail="Mission not found")
        try:
            comment, ms = add_inline_diff_comment_and_reprompt(
                mission,
                milestone_id=milestone_id,
                file_path=body.file_path,
                line=body.line,
                body=body.body,
                author=ctx.user_id,
                trigger_reprompt=body.trigger_reprompt,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        saved = await mission_store.upsert_mission(mission)
        await _emit_mission_audit(
            audit_logger,
            ctx,
            "mission.inline_diff_reprompt",
            saved.mission_id,
            {"milestone_id": milestone_id, "line": body.line, "reprompt": body.trigger_reprompt},
        )
        return {"comment": comment, "milestone": ms, "mission": saved.to_dict()}

    @router.post("/{mission_id}/moving-target-check")
    async def moving_target_parity_check(
        mission_id: str,
        body: MovingTargetCheckRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Detect Moving-Target Parity Drift when base-branch commits overlap active worktrees."""
        ctx = await _require(request, response, "runs:write")
        await mission_store.ensure_seeded(ctx.tenant_id)
        mission = await mission_store.get_mission(mission_id, tenant_id=ctx.tenant_id)
        if mission is None:
            raise HTTPException(status_code=404, detail="Mission not found")

        alert = check_moving_target_drift(
            mission,
            new_base_sha=body.base_commit_sha,
            changed_files=body.changed_files,
        )
        created_item_id: str | None = None
        if alert["drift_detected"] and body.create_board_item and delivery_store is not None:
            from product_value_system.persistence.delivery_store import (
                WorkItemRecord,
                new_work_item_id,
            )

            card = await delivery_store.upsert_work_item(
                WorkItemRecord(
                    item_id=new_work_item_id(),
                    tenant_id=ctx.tenant_id,
                    title=f"[Moving-Target Drift] Sync {mission.title[:48]}",
                    description=(
                        f"Base commit {body.base_commit_sha} touched overlapping paths: "
                        + ", ".join(alert["overlapping_files"])
                    ),
                    column_name="queued",
                    assignee_type="agent",
                    assignee_id="@pvs-blueprint-agent",
                    metadata={"source": "moving_target_watcher", "mission_id": mission.mission_id},
                )
            )
            created_item_id = card.item_id

        saved = await mission_store.upsert_mission(mission)
        return {
            "alert": alert,
            "created_board_item_id": created_item_id,
            "mission": saved.to_dict(),
        }

    return router


__all__ = [
    "CreateMissionRequest",
    "InlineDiffCommentRequest",
    "MissionControlRequest",
    "MovingTargetCheckRequest",
    "create_missions_router",
]
