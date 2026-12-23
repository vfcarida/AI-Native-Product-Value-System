"""Wave 19 (v6.0.0) Evolution Control Plane Router — Outermost Loop, SRE Agent & BYO Harnesses.

Mounted under ``/api/v1/fabric``:
- ``GET /api/v1/fabric/retrospectives``: list tenant Outermost Loop rule/tile/pruning proposals
- ``POST /api/v1/fabric/retrospectives/run``: compile proposals from missions/shadow/guards
- ``POST /api/v1/fabric/retrospectives/{proposal_id}/decide``: approve/reject & optionally promote
- ``GET /api/v1/fabric/sre/runs``: list autonomous CVE & SLO incident remediation runs
- ``POST /api/v1/fabric/sre/cve``: run autonomous CVE remediation (Draft PR + HITL)
- ``POST /api/v1/fabric/sre/incident``: run autonomous SLO incident RCA & Flagger canary rollback
- ``POST /api/v1/fabric/sre/runs/{run_id}/hitl``: human HITL sign-off for an SRE remediation run
- ``GET /api/v1/fabric/harnesses``: list registered Multi-Harness BYO Agents
- ``POST /api/v1/fabric/harnesses/exec``: governed headless execution + Local<->Cloud Handoff
"""

from __future__ import annotations

import logging
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from product_value_system.api.auth import (
    ControlPlaneAuthenticator,
    DistributedRateLimiter,
    TenantContext,
)
from product_value_system.compliance.audit_logger import AuditEvent, AuditEventType, AuditLogger
from product_value_system.fabric.chatops_hitl import (
    dispatch_chatops_notification,
    parse_chatops_command,
    verify_chatops_signature,
)
from product_value_system.fabric.harness_federation import (
    FederatedExecRequest,
    FederatedHarnessExecutor,
)
from product_value_system.fabric.live_connectors import LiveRuleWriter, LiveSREConnector
from product_value_system.fabric.retrospective_engine import (
    RetrospectiveEngine,
    apply_proposal_decision,
)
from product_value_system.fabric.shadow_middleware import invoke_live_shadow_probe
from product_value_system.fabric.sre_agent import (
    AutonomousSREAgent,
    CVEAdvisoryInput,
    SLOIncidentInput,
    resolve_sre_hitl,
)
from product_value_system.security.capability_guard import (
    CapabilityGuard,
    ExternalWriteSink,
    ProvenanceLevel,
    TaintContext,
)

logger = logging.getLogger(__name__)
_SYSTEM_INITIATORS: frozenset[str] = frozenset({"", "sre-agent", "retrospective-engine", "system"})
_CAPABILITY_GUARD = CapabilityGuard()


def _assert_not_self_approval(initiator: str, actor: str, resource_label: str) -> None:
    """Enforce separation of duties by blocking self-approval on human-initiated records."""
    init_norm = (initiator or "").strip().lower()
    actor_norm = (actor or "").strip().lower()
    if init_norm not in _SYSTEM_INITIATORS and init_norm == actor_norm:
        raise HTTPException(
            status_code=403,
            detail=(
                f"Separation of duties violation: initiator '{initiator}' cannot self-approve "
                f"{resource_label}"
            ),
        )


def _enforce_taint_guard(
    request: Request,
    ctx: TenantContext,
    sink: ExternalWriteSink,
    *,
    hitl_approved: bool = False,
    hitl_approver: str = "",
) -> None:
    """Evaluate CaMeL-inspired provenance taint guard before external write sinks."""
    raw_prov = (request.headers.get("x-pvs-provenance") or "").strip().lower()
    prov = (
        ProvenanceLevel.UNTRUSTED_EXTERNAL
        if raw_prov == ProvenanceLevel.UNTRUSTED_EXTERNAL.value
        else ProvenanceLevel.TRUSTED_USER
    )
    taint_ctx = TaintContext(
        session_id=request.headers.get("x-request-id") or f"{ctx.tenant_id}:{ctx.user_id}",
        initiator=ctx.user_id,
        provenance=prov,
    )
    decision = _CAPABILITY_GUARD.authorize_sink(
        taint_ctx,
        sink,
        hitl_approved=hitl_approved,
        hitl_approver=hitl_approver,
    )
    if not decision.allowed:
        raise HTTPException(status_code=403, detail=decision.reason)


class RunRetrospectiveRequest(BaseModel):
    """Optional extra guard violations or Loop 3 review feedback for retrospective compilation."""

    guard_violations: list[dict[str, Any]] = Field(default_factory=list)
    review_feedback: list[dict[str, Any]] = Field(default_factory=list)


class ProposalDecisionRequest(BaseModel):
    """Approve or reject a compiled Outermost Loop rule proposal."""

    decision: str = Field(pattern="^(approve|reject)$")
    promote_to_registry: bool = True
    apply_to_workspace: bool = False
    apply_dry_run: bool = True


class SRELiveDispatchRequest(BaseModel):
    """Live connector dispatch options for an HITL-approved SRE remediation run."""

    connector: str = Field(
        default="auto", pattern="^(auto|github_draft_pr|flagger_canary_rollback)$"
    )
    target_repo: str = Field(default="acme/platform", max_length=128)
    base_branch: str = Field(default="main", max_length=64)
    namespace: str = Field(default="production", max_length=64)
    flagger_webhook_url: str = Field(default="", max_length=512)


class LiveShadowReplayRequest(BaseModel):
    """Live HTTP/ASGI split-replay shadow parity probe request (PII-redacted)."""

    service_name: str = Field(default="control-plane-api", min_length=1, max_length=128)
    endpoint: str = Field(default="/api/v1/fabric/shadow/probe", min_length=1, max_length=256)
    method: str = Field(default="GET", pattern="^(GET|HEAD|OPTIONS|POST)$")
    primary_payload: dict[str, Any] = Field(default_factory=dict)
    candidate_payload: dict[str, Any] | None = None
    candidate_url: str = Field(default="", max_length=512)
    side_effects_isolated: bool = True
    primary_label: str = Field(default="python-primary", max_length=64)
    candidate_label: str = Field(default="candidate-live", max_length=64)


class ChatOpsNotifyRequest(BaseModel):
    """Build or dispatch a Slack, MS Teams, or GitHub PR HITL approval card."""

    provider: str = Field(default="slack", pattern="^(slack|teams|github)$")
    target_kind: str = Field(default="sre_run", pattern="^(sre_run|retrospective_proposal)$")
    target_id: str = Field(min_length=2, max_length=128)
    webhook_url: str = Field(default="", max_length=512)


class ChatOpsDecisionRequest(BaseModel):
    """Inbound ChatOps HITL approval/rejection from Slack, Teams, or GitHub PR comments."""

    provider: str = Field(default="github", pattern="^(slack|teams|github)$")
    target_kind: str | None = Field(default=None, pattern="^(sre_run|retrospective_proposal)$")
    target_id: str | None = None
    decision: str | None = Field(default=None, pattern="^(approve|reject)$")
    command_text: str = Field(default="", max_length=500)
    actor: str = Field(default="", max_length=128)
    comment: str = Field(default="", max_length=1000)


class CVERemediationRequest(BaseModel):
    """SBOM/Trivy/OWASP vulnerability advisory input for Autonomous SRE Agent."""

    cve_id: str = Field(min_length=4, max_length=64)
    package_name: str = Field(min_length=1, max_length=128)
    installed_version: str = Field(min_length=1, max_length=64)
    fixed_version: str = Field(min_length=1, max_length=64)
    severity: str = Field(default="high", pattern="^(low|medium|high|critical)$")
    service_name: str = Field(default="payments-api", min_length=1, max_length=128)
    affected_files: list[str] = Field(default_factory=lambda: ["pyproject.toml"])
    create_board_item: bool = False


class SLOIncidentRequest(BaseModel):
    """Prometheus/OTel SLO burn-rate incident alert input for Autonomous SRE Agent."""

    incident_id: str = Field(min_length=3, max_length=64)
    service_name: str = Field(min_length=1, max_length=128)
    alert_name: str = Field(min_length=2, max_length=128)
    error_rate_pct: float = Field(ge=0.0, le=100.0)
    p99_latency_ms: float = Field(ge=0.0)
    burn_rate: float = Field(default=4.0, ge=0.0)
    recent_commit_sha: str = Field(default="73c1237", min_length=4, max_length=64)
    affected_files: list[str] = Field(
        default_factory=lambda: ["src/product_value_system/api/routes/fabric.py"]
    )
    create_board_item: bool = False


class SREHitlDecisionRequest(BaseModel):
    """Human HITL approval or rejection for an autonomous SRE action."""

    decision: str = Field(pattern="^(approve|reject)$")


class HarnessExecAPIRequest(BaseModel):
    """Governed BYO Agent execution payload (Cedar + FinOps + Context X-Ray + Handoff)."""

    harness_id: str = Field(default="claude-code", min_length=2, max_length=64)
    task: str = Field(min_length=4, max_length=4000)
    target_paths: list[str] = Field(default_factory=list)
    budget_usd: float = Field(default=1.0, gt=0.0, le=100.0)
    environment: str = Field(default="local_worktree", pattern="^(local_worktree|cloud_microvm)$")
    dry_run: bool = True
    proposed_patches: dict[str, str] = Field(default_factory=dict)


async def _emit_evolution_audit(
    audit_logger: AuditLogger | None,
    ctx: TenantContext,
    action: str,
    resource_type: str,
    resource_id: str,
    result: str = "success",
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
                resource_type=resource_type,
                resource_id=resource_id,
                result=result,
                metadata={"tenant_id": ctx.tenant_id, **dict(metadata or {})},
            )
        )
    except Exception as exc:
        logger.warning("Failed to write evolution audit '%s': %s", action, exc)


async def _maybe_create_sre_board_card(
    delivery_store: Any | None,
    tenant_id: str,
    run_dict: dict[str, Any],
) -> str | None:
    if delivery_store is None:
        return None
    from product_value_system.persistence.delivery_store import WorkItemRecord, new_work_item_id

    card = await delivery_store.upsert_work_item(
        WorkItemRecord(
            item_id=new_work_item_id(),
            tenant_id=tenant_id,
            title=f"[Autonomous SRE/{run_dict['severity'].upper()}] {run_dict['title']}",
            description=str(run_dict["rca_summary"]),
            column_name="ci_review",
            assignee_type="agent",
            assignee_id="@pvs-sre-agent",
            metadata={
                "source": "autonomous_sre_agent",
                "sre_run_id": run_dict["run_id"],
                "recommended_action": run_dict["recommended_action"],
            },
        )
    )
    return str(card.item_id)


def _register_retrospective_routes(
    router: APIRouter,
    *,
    retrospective_store: Any,
    mission_store: Any | None,
    shadow_store: Any | None,
    skill_registry_store: Any | None,
    audit_logger: AuditLogger | None,
    repo_root: Path,
    require_fn: Any,
) -> None:
    engine = RetrospectiveEngine()
    rule_writer = LiveRuleWriter()

    @router.get("/retrospectives")
    async def list_retrospective_proposals(
        request: Request, response: Response, status: str | None = None
    ) -> dict[str, Any]:
        """List Outermost Memory Loop rule, Context Tile, and pruning proposals."""
        ctx = await require_fn(request, response, "agents:read")
        await retrospective_store.ensure_seeded(ctx.tenant_id)
        items = await retrospective_store.list_proposals(tenant_id=ctx.tenant_id, status=status)
        return {"count": len(items), "proposals": [p.to_dict() for p in items]}

    @router.post("/retrospectives/run")
    async def run_retrospective_cycle(
        body: RunRetrospectiveRequest, request: Request, response: Response
    ) -> dict[str, Any]:
        """Compile new empirical rule proposals from missions, shadow diffs, guards & feedback."""
        ctx = await require_fn(request, response, "runs:write")
        missions_data = (
            [m.to_dict() for m in await mission_store.list_missions(tenant_id=ctx.tenant_id)]
            if mission_store is not None
            else []
        )
        shadow_data = (
            await shadow_store.list_runs(tenant_id=ctx.tenant_id)
            if shadow_store is not None
            else []
        )
        compiled = engine.compile_cycle(
            tenant_id=ctx.tenant_id,
            missions=missions_data,
            shadow_runs=shadow_data,
            guard_violations=body.guard_violations,
            review_feedback=body.review_feedback,
        )
        for item in compiled:
            item.created_by = ctx.user_id
        saved = [await retrospective_store.upsert_proposal(p) for p in compiled]
        await _emit_evolution_audit(
            audit_logger,
            ctx,
            "fabric.retrospective.run",
            "retrospective",
            ctx.tenant_id,
            metadata={"compiled_count": len(saved)},
        )
        return {"compiled_count": len(saved), "proposals": [p.to_dict() for p in saved]}

    @router.post("/retrospectives/{proposal_id}/decide")
    async def decide_retrospective_proposal(
        proposal_id: str,
        body: ProposalDecisionRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Approve or reject an Outermost Loop proposal and optionally promote into Registry."""
        ctx = await require_fn(request, response, "runs:approve")
        await retrospective_store.ensure_seeded(ctx.tenant_id)
        prop = await retrospective_store.get_proposal(proposal_id, tenant_id=ctx.tenant_id)
        if prop is None:
            raise HTTPException(status_code=404, detail="Retrospective proposal not found")
        if body.decision == "approve":
            _assert_not_self_approval(
                getattr(prop, "created_by", ""), ctx.user_id, "retrospective proposal"
            )
            if body.apply_to_workspace and not body.apply_dry_run:
                _enforce_taint_guard(
                    request,
                    ctx,
                    ExternalWriteSink.WORKSPACE_WRITE,
                    hitl_approved=True,
                    hitl_approver=ctx.user_id,
                )

        updated = apply_proposal_decision(prop, decision=body.decision, actor=ctx.user_id)
        saved = await retrospective_store.upsert_proposal(updated)
        promoted_tile_id: str | None = None
        if (
            body.decision == "approve"
            and body.promote_to_registry
            and saved.kind in {"context_tile", "agents_md_rule"}
            and skill_registry_store is not None
        ):
            from product_value_system.fabric.skill_registry import (
                SkillTileRecord,
                compute_tile_sha256,
                new_tile_id,
            )

            slug = f"compiled-{saved.proposal_id[-8:]}"
            tile = SkillTileRecord(
                tile_id=new_tile_id(),
                tenant_id=ctx.tenant_id,
                name=slug,
                version="1.0.0",
                kind="rule" if saved.kind == "agents_md_rule" else "skill",
                description=saved.title,
                instructions=saved.rule_content,
                sha256=compute_tile_sha256(slug, "1.0.0", "rule", saved.rule_content),
                status="verified",
                tags=["outermost-loop", "compiled"],
            )
            created_tile = await skill_registry_store.upsert_tile(tile)
            promoted_tile_id = str(created_tile.tile_id)

        workspace_apply: dict[str, Any] | None = None
        if body.decision == "approve" and body.apply_to_workspace:
            try:
                apply_res = rule_writer.apply_proposal(
                    saved, repo_root=repo_root, dry_run=body.apply_dry_run
                )
                workspace_apply = apply_res.to_dict()
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        await _emit_evolution_audit(
            audit_logger,
            ctx,
            f"fabric.retrospective.{body.decision}",
            "retrospective_proposal",
            saved.proposal_id,
            metadata={
                "promoted_tile_id": promoted_tile_id,
                "workspace_applied": bool(workspace_apply and workspace_apply.get("applied")),
            },
        )
        return {
            "proposal": dict(saved.to_dict()),
            "promoted_tile_id": promoted_tile_id,
            "workspace_apply": workspace_apply,
        }


def _register_sre_and_harness_routes(
    router: APIRouter,
    *,
    sre_store: Any,
    context_graph: Any | None,
    delivery_store: Any | None,
    audit_logger: AuditLogger | None,
    repo_root: Path,
    require_fn: Any,
) -> None:
    sre_agent = AutonomousSREAgent()
    harness_executor = FederatedHarnessExecutor()

    @router.get("/sre/runs")
    async def list_sre_runs(request: Request, response: Response) -> dict[str, Any]:
        """List tenant autonomous CVE remediation and SLO incident runs."""
        ctx = await require_fn(request, response, "agents:read")
        await sre_store.ensure_seeded(ctx.tenant_id)
        runs = await sre_store.list_runs(tenant_id=ctx.tenant_id)
        return {"count": len(runs), "runs": [r.to_dict() for r in runs]}

    @router.post("/sre/cve", status_code=201)
    async def trigger_cve_remediation(
        body: CVERemediationRequest, request: Request, response: Response
    ) -> dict[str, Any]:
        """Run autonomous CVE blast-radius analysis, verified patch & Draft PR plan."""
        ctx = await require_fn(request, response, "runs:write")
        rec = sre_agent.remediate_cve(
            CVEAdvisoryInput(
                cve_id=body.cve_id,
                package_name=body.package_name,
                installed_version=body.installed_version,
                fixed_version=body.fixed_version,
                severity=body.severity,
                service_name=body.service_name,
                affected_files=tuple(body.affected_files),
            ),
            tenant_id=ctx.tenant_id,
            actor=ctx.user_id,
            context_graph=context_graph,
        )
        saved = await sre_store.upsert_run(rec)
        run_dict = dict(saved.to_dict())
        board_id = (
            await _maybe_create_sre_board_card(delivery_store, ctx.tenant_id, run_dict)
            if body.create_board_item
            else None
        )
        await _emit_evolution_audit(
            audit_logger,
            ctx,
            "fabric.sre.cve",
            "sre_run",
            saved.run_id,
            metadata={"cve_id": body.cve_id, "severity": body.severity},
        )
        return {"run": run_dict, "created_board_item_id": board_id}

    @router.post("/sre/incident", status_code=201)
    async def trigger_slo_incident(
        body: SLOIncidentRequest, request: Request, response: Response
    ) -> dict[str, Any]:
        """Correlate SLO burn-rate spike with blast radius & Flagger Canary Rollback plan."""
        ctx = await require_fn(request, response, "runs:write")
        rec = sre_agent.investigate_slo_incident(
            SLOIncidentInput(
                incident_id=body.incident_id,
                service_name=body.service_name,
                alert_name=body.alert_name,
                error_rate_pct=body.error_rate_pct,
                p99_latency_ms=body.p99_latency_ms,
                burn_rate=body.burn_rate,
                recent_commit_sha=body.recent_commit_sha,
                affected_files=tuple(body.affected_files),
            ),
            tenant_id=ctx.tenant_id,
            actor=ctx.user_id,
            context_graph=context_graph,
        )
        saved = await sre_store.upsert_run(rec)
        run_dict = dict(saved.to_dict())
        board_id = (
            await _maybe_create_sre_board_card(delivery_store, ctx.tenant_id, run_dict)
            if body.create_board_item
            else None
        )
        await _emit_evolution_audit(
            audit_logger,
            ctx,
            "fabric.sre.incident",
            "sre_run",
            saved.run_id,
            metadata={"incident_id": body.incident_id, "action": saved.recommended_action},
        )
        return {"run": run_dict, "created_board_item_id": board_id}

    @router.post("/sre/runs/{run_id}/hitl")
    async def resolve_sre_run_hitl(
        run_id: str, body: SREHitlDecisionRequest, request: Request, response: Response
    ) -> dict[str, Any]:
        """Approve or reject an autonomous SRE remediation action under HITL governance."""
        ctx = await require_fn(request, response, "runs:approve")
        await sre_store.ensure_seeded(ctx.tenant_id)
        rec = await sre_store.get_run(run_id, tenant_id=ctx.tenant_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="SRE incident run not found")
        if body.decision == "approve":
            _assert_not_self_approval(rec.created_by, ctx.user_id, "SRE remediation run")
        updated = resolve_sre_hitl(rec, decision=body.decision, actor=ctx.user_id)
        saved = await sre_store.upsert_run(updated)
        await _emit_evolution_audit(
            audit_logger,
            ctx,
            f"fabric.sre.hitl.{body.decision}",
            "sre_run",
            saved.run_id,
        )
        return {"run": dict(saved.to_dict())}

    @router.get("/harnesses")
    async def list_federated_harnesses(request: Request, response: Response) -> dict[str, Any]:
        """List all registered BYO Agent Harnesses supported by the Control Plane."""
        await require_fn(request, response, "agents:read")
        harnesses = [h.to_dict() for h in harness_executor.list_harnesses()]
        return {"count": len(harnesses), "harnesses": harnesses}

    @router.post("/harnesses/exec")
    async def execute_federated_harness(
        body: HarnessExecAPIRequest, request: Request, response: Response
    ) -> dict[str, Any]:
        """Execute a governed BYO agent task under Cedar, FinOps, X-Ray & Local<->Cloud Handoff."""
        ctx = await require_fn(request, response, "runs:write")
        try:
            res = await harness_executor.execute(
                FederatedExecRequest(
                    harness_id=body.harness_id,
                    task=body.task,
                    target_paths=tuple(body.target_paths),
                    tenant_id=ctx.tenant_id,
                    actor=ctx.user_id,
                    budget_usd=body.budget_usd,
                    environment=body.environment,
                    dry_run=body.dry_run,
                    proposed_patches=body.proposed_patches,
                ),
                repo_root=repo_root,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        await _emit_evolution_audit(
            audit_logger,
            ctx,
            "fabric.harnesses.exec",
            "harness",
            body.harness_id,
            result="success" if res.exit_code == 0 else "denied",
            metadata={"status": res.status, "handoff_id": res.handoff_bundle.handoff_id},
        )
        return res.to_dict()


def _register_live_connector_routes(
    router: APIRouter,
    *,
    sre_store: Any,
    shadow_store: Any | None,
    audit_logger: AuditLogger | None,
    require_fn: Any,
) -> None:
    sre_connector = LiveSREConnector()

    @router.post("/sre/runs/{run_id}/dispatch")
    async def dispatch_sre_live_action(
        run_id: str, body: SRELiveDispatchRequest, request: Request, response: Response
    ) -> dict[str, Any]:
        """Dispatch an HITL-approved SRE run to GitHub Draft PR or Flagger Canary Rollback."""
        ctx = await require_fn(request, response, "runs:approve")
        await sre_store.ensure_seeded(ctx.tenant_id)
        rec = await sre_store.get_run(run_id, tenant_id=ctx.tenant_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="SRE incident run not found")

        connector_kind = body.connector
        if connector_kind == "auto":
            connector_kind = (
                "flagger_canary_rollback"
                if rec.recommended_action == "canary_rollback_flagger"
                else "github_draft_pr"
            )
        sink = (
            ExternalWriteSink.FLAGGER_ROLLBACK
            if connector_kind == "flagger_canary_rollback"
            else ExternalWriteSink.GITHUB_PR_DISPATCH
        )
        _enforce_taint_guard(
            request,
            ctx,
            sink,
            hitl_approved=rec.hitl_status == "approved",
            hitl_approver=rec.reviewed_by,
        )
        if connector_kind == "flagger_canary_rollback":
            receipt = await sre_connector.dispatch_flagger_canary_rollback(
                rec,
                webhook_url=body.flagger_webhook_url,
                namespace=body.namespace,
            )
        else:
            receipt = await sre_connector.dispatch_github_draft_pr(
                rec,
                repo=body.target_repo,
                base_branch=body.base_branch,
            )

        ok_statuses = {"dispatched", "manifest_ready", "dry_run"}
        await _emit_evolution_audit(
            audit_logger,
            ctx,
            f"fabric.sre.dispatch.{connector_kind}",
            "sre_run",
            rec.run_id,
            result="success" if receipt.status in ok_statuses else "denied",
            metadata={"receipt_status": receipt.status, "external_ref": receipt.external_ref},
        )
        return {"run_id": rec.run_id, "receipt": receipt.to_dict()}

    @router.post("/shadow/replay-live")
    async def run_live_shadow_replay(
        body: LiveShadowReplayRequest, request: Request, response: Response
    ) -> dict[str, Any]:
        """Execute a live zero-PII split-replay shadow parity probe and persist its report."""
        ctx = await require_fn(request, response, "runs:write")
        try:
            report = await invoke_live_shadow_probe(
                service_name=body.service_name,
                endpoint=body.endpoint,
                method=body.method,
                primary_payload=body.primary_payload,
                candidate_payload=body.candidate_payload,
                candidate_url=body.candidate_url,
                side_effects_isolated=body.side_effects_isolated,
                tenant_id=ctx.tenant_id,
                primary_label=body.primary_label,
                candidate_label=body.candidate_label,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if shadow_store is not None:
            await shadow_store.save_run(report)
        await _emit_evolution_audit(
            audit_logger,
            ctx,
            "fabric.shadow.replay_live",
            "shadow_parity",
            report.run_id,
            metadata={"decision": report.cutover_decision, "parity_pct": report.parity_pct},
        )
        return report.to_dict()


def _register_chatops_routes(
    router: APIRouter,
    *,
    sre_store: Any,
    retrospective_store: Any,
    audit_logger: AuditLogger | None,
    require_fn: Any,
) -> None:
    @router.post("/chatops/notify")
    async def notify_chatops_hitl(
        body: ChatOpsNotifyRequest, request: Request, response: Response
    ) -> dict[str, Any]:
        """Build or dispatch a Slack, MS Teams, or GitHub PR HITL approval card."""
        ctx = await require_fn(request, response, "runs:write")
        if body.webhook_url.strip():
            _enforce_taint_guard(request, ctx, ExternalWriteSink.CHATOPS_NOTIFY)
        title, summary, severity, blast = "", "", "high", 0.0
        if body.target_kind == "sre_run":
            await sre_store.ensure_seeded(ctx.tenant_id)
            run = await sre_store.get_run(body.target_id, tenant_id=ctx.tenant_id)
            if run is None:
                raise HTTPException(status_code=404, detail="SRE incident run not found")
            title, summary, severity, blast = (
                run.title,
                run.rca_summary,
                run.severity,
                run.blast_radius_score,
            )
        else:
            await retrospective_store.ensure_seeded(ctx.tenant_id)
            prop = await retrospective_store.get_proposal(body.target_id, tenant_id=ctx.tenant_id)
            if prop is None:
                raise HTTPException(status_code=404, detail="Retrospective proposal not found")
            title, summary, severity, blast = (
                prop.title,
                prop.rationale,
                "medium",
                abs(prop.empirical_delta_pct),
            )

        receipt = await dispatch_chatops_notification(
            provider=body.provider,
            target_kind=body.target_kind,
            target_id=body.target_id,
            title=title,
            summary=summary,
            severity=severity,
            blast_radius=blast,
            webhook_url=body.webhook_url,
            signing_secret=os.environ.get("PVS_CHATOPS_SECRET", ""),
        )
        await _emit_evolution_audit(
            audit_logger,
            ctx,
            f"fabric.chatops.notify.{body.provider}",
            body.target_kind,
            body.target_id,
            metadata={"status": receipt.status},
        )
        return {"receipt": receipt.to_dict()}

    async def _apply_chatops_target(
        *,
        tenant_id: str,
        event: Any,
        acting_user: str,
    ) -> tuple[str, dict[str, Any]]:
        reviewer_tag = f"chatops:{event.provider}:{event.actor}"
        if event.target_kind == "sre_run":
            await sre_store.ensure_seeded(tenant_id)
            rec = await sre_store.get_run(event.target_id, tenant_id=tenant_id)
            if rec is None:
                raise HTTPException(status_code=404, detail="SRE incident run not found")
            if event.decision == "approve":
                _assert_not_self_approval(rec.created_by, acting_user, "SRE remediation run")
                _assert_not_self_approval(rec.created_by, event.actor, "SRE remediation run")
            saved_sre = await sre_store.upsert_run(
                resolve_sre_hitl(rec, decision=event.decision, actor=reviewer_tag)
            )
            return reviewer_tag, dict(saved_sre.to_dict())

        await retrospective_store.ensure_seeded(tenant_id)
        prop = await retrospective_store.get_proposal(event.target_id, tenant_id=tenant_id)
        if prop is None:
            raise HTTPException(status_code=404, detail="Retrospective proposal not found")
        if event.decision == "approve":
            creator = getattr(prop, "created_by", "")
            _assert_not_self_approval(creator, acting_user, "retrospective proposal")
            _assert_not_self_approval(creator, event.actor, "retrospective proposal")
        saved_prop = await retrospective_store.upsert_proposal(
            apply_proposal_decision(prop, decision=event.decision, actor=reviewer_tag)
        )
        return reviewer_tag, dict(saved_prop.to_dict())

    @router.post("/chatops/decision")
    async def apply_chatops_hitl_decision(
        body: ChatOpsDecisionRequest, request: Request, response: Response
    ) -> dict[str, Any]:
        """Apply an authenticated Portal HITL decision gated by ``runs:approve``."""
        ctx = await require_fn(request, response, "runs:approve")
        has_sig_hdr = any(
            h in {k.lower() for k in request.headers}
            for h in ("x-slack-signature", "x-hub-signature-256", "x-pvs-signature-256")
        )
        if has_sig_hdr:
            secret = os.environ.get("PVS_CHATOPS_SECRET", "").strip()
            raw = await request.body()
            if not secret or not verify_chatops_signature(
                body.provider, raw, dict(request.headers), secret
            ):
                raise HTTPException(status_code=401, detail="Invalid ChatOps HMAC signature")
        try:
            event = parse_chatops_command(
                body.provider,
                {
                    "target_kind": body.target_kind,
                    "target_id": body.target_id,
                    "decision": body.decision,
                    "command_text": body.command_text,
                    "actor": body.actor or ctx.user_id,
                    "comment": body.comment,
                },
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        reviewer_tag, updated_dict = await _apply_chatops_target(
            tenant_id=ctx.tenant_id, event=event, acting_user=ctx.user_id
        )
        await _emit_evolution_audit(
            audit_logger,
            ctx,
            f"fabric.chatops.{event.provider}.{event.decision}",
            event.target_kind,
            event.target_id,
            metadata={"actor": reviewer_tag},
        )
        return {
            "provider": event.provider,
            "target_kind": event.target_kind,
            "target_id": event.target_id,
            "decision": event.decision,
            "reviewed_by": reviewer_tag,
            "record": updated_dict,
        }

    @router.post("/chatops/webhook")
    async def ingest_external_chatops_webhook(request: Request) -> dict[str, Any]:
        """Ingest external Slack/Teams/GitHub ChatOps webhook with mandatory HMAC & replay check."""
        secret = os.environ.get("PVS_CHATOPS_SECRET", "").strip()
        if not secret:
            raise HTTPException(
                status_code=403,
                detail="External ChatOps webhook ingestion disabled (PVS_CHATOPS_SECRET unset)",
            )
        raw = await request.body()
        try:
            payload = dict(await request.json())
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Invalid JSON webhook payload") from exc

        provider = str(payload.get("provider") or "github").strip().lower()
        if not verify_chatops_signature(provider, raw, dict(request.headers), secret):
            raise HTTPException(
                status_code=401,
                detail="Invalid or expired external ChatOps HMAC signature",
            )
        try:
            event = parse_chatops_command(provider, payload)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        tenant_id = str(
            payload.get("tenant_id") or request.headers.get("x-tenant-id") or "default"
        ).strip()
        reviewer_tag, updated_dict = await _apply_chatops_target(
            tenant_id=tenant_id, event=event, acting_user=event.actor
        )
        webhook_ctx = TenantContext(
            tenant_id=tenant_id,
            user_id=reviewer_tag,
            role="approver",
            permissions=frozenset({"runs:approve"}),
            auth_method="chatops_hmac",
        )
        await _emit_evolution_audit(
            audit_logger,
            webhook_ctx,
            f"fabric.chatops.webhook.{event.provider}.{event.decision}",
            event.target_kind,
            event.target_id,
            metadata={"actor": reviewer_tag},
        )
        return {
            "provider": event.provider,
            "target_kind": event.target_kind,
            "target_id": event.target_id,
            "decision": event.decision,
            "reviewed_by": reviewer_tag,
            "record": updated_dict,
        }


def create_evolution_router(
    *,
    retrospective_store: Any,
    sre_store: Any,
    authenticator: ControlPlaneAuthenticator,
    rate_limiter: DistributedRateLimiter | None = None,
    audit_logger: AuditLogger | None = None,
    mission_store: Any | None = None,
    shadow_store: Any | None = None,
    skill_registry_store: Any | None = None,
    context_graph: Any | None = None,
    delivery_store: Any | None = None,
    default_repo_root: Path | str | None = None,
) -> APIRouter:
    """Create the authenticated Wave 19 Evolution router under ``/api/v1/fabric``."""
    limiter = rate_limiter or DistributedRateLimiter()
    root = Path(default_repo_root).resolve() if default_repo_root is not None else Path.cwd()
    router = APIRouter(prefix="/api/v1/fabric", tags=["ai-fabric-evolution"])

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

    _register_retrospective_routes(
        router,
        retrospective_store=retrospective_store,
        mission_store=mission_store,
        shadow_store=shadow_store,
        skill_registry_store=skill_registry_store,
        audit_logger=audit_logger,
        repo_root=root,
        require_fn=_require,
    )
    _register_sre_and_harness_routes(
        router,
        sre_store=sre_store,
        context_graph=context_graph,
        delivery_store=delivery_store,
        audit_logger=audit_logger,
        repo_root=root,
        require_fn=_require,
    )
    _register_live_connector_routes(
        router,
        sre_store=sre_store,
        shadow_store=shadow_store,
        audit_logger=audit_logger,
        require_fn=_require,
    )
    _register_chatops_routes(
        router,
        sre_store=sre_store,
        retrospective_store=retrospective_store,
        audit_logger=audit_logger,
        require_fn=_require,
    )
    return router


__all__ = ["create_evolution_router"]
