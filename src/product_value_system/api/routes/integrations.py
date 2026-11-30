"""
Signed Enterprise Webhook Routes for the Production ASGI Control Plane:
- ``POST /api/v1/webhooks/github/pr-triage`` (HMAC-SHA256 ``X-Hub-Signature-256``)
- ``POST /api/v1/webhooks/slack/interactions`` (Slack ``v0`` HMAC-SHA256 + replay check)
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs

from fastapi import APIRouter, HTTPException, Request

from product_value_system.compliance.audit_logger import (
    AuditEvent,
    AuditEventType,
    AuditLogger,
)
from product_value_system.finops.distributed_budget import SquadBudgetExceededError
from product_value_system.integrations.github_pr_triage import (
    PreHumanPRTriageEngine,
    PRFileChange,
    verify_github_signature,
)
from product_value_system.integrations.slack_hitl import (
    SlackHITLHandler,
    verify_slack_signature,
)
from product_value_system.integrations.work_tracking import (
    parse_jira_trigger_event,
    verify_jira_signature,
)
from product_value_system.metrics.devx_tracker import DevXTracker
from product_value_system.persistence.run_store import (
    DurableRunRecord,
    DurableRunStore,
    new_run_id,
)

MAX_WEBHOOK_BODY_BYTES = 1_048_576  # 1 MiB DoS cap before signature/JSON parsing


async def _read_bounded_webhook_body(request: Request) -> bytes:
    """Stream-read request body while enforcing a hard 1 MiB ceiling (HTTP 413)."""
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > MAX_WEBHOOK_BODY_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail=(
                        f"Webhook payload exceeds maximum size of "
                        f"{MAX_WEBHOOK_BODY_BYTES} bytes"
                    ),
                )
        except ValueError:
            pass
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_WEBHOOK_BODY_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"Webhook payload exceeds maximum size of {MAX_WEBHOOK_BODY_BYTES} bytes",
            )
        chunks.append(chunk)
    return b"".join(chunks)


def _safe_int(val: Any, default: int = 0) -> int:
    if val is None or isinstance(val, bool):
        return default
    try:
        return int(val)
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=400, detail=f"Invalid numeric field value: {val!r}"
        ) from exc


def create_integrations_router(
    *,
    run_store: DurableRunStore,
    devx_tracker: DevXTracker | None = None,
    audit_logger: AuditLogger | None = None,
    github_webhook_secret: str = "",
    slack_signing_secret: str = "",
    jira_webhook_secret: str = "",
    jira_trigger_label: str = "pvs-ready",
    job_queue: Any | None = None,
    event_bus: Any | None = None,
    worker: Any | None = None,
    platform_store: Any | None = None,
    finops_budget: Any | None = None,
    workflow_engine: Any | None = None,
    github_app_client: Any | None = None,
) -> APIRouter:
    """Create cryptographically verified webhook router for GitHub, Slack HITL & Jira."""
    router = APIRouter(prefix="/api/v1/webhooks", tags=["integrations"])
    triage_engine = PreHumanPRTriageEngine()
    slack_handler = SlackHITLHandler(
        run_store=run_store,
        audit_logger=audit_logger,
        job_queue=job_queue,
        event_bus=event_bus,
        worker=worker,
        platform_store=platform_store,
        workflow_engine=workflow_engine,
    )

    @router.post("/github/pr-triage")
    async def github_pr_triage_webhook(request: Request) -> dict[str, Any]:
        raw_body = await _read_bounded_webhook_body(request)
        sig = request.headers.get("x-hub-signature-256")
        if not verify_github_signature(raw_body, sig, github_webhook_secret):
            raise HTTPException(status_code=401, detail="Invalid GitHub webhook signature")

        try:
            body = json.loads(raw_body.decode("utf-8"))
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Malformed JSON webhook payload") from exc
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="Webhook payload must be a JSON object")

        pr = body.get("pull_request")
        if pr is not None and not isinstance(pr, dict):
            raise HTTPException(status_code=400, detail="Invalid 'pull_request' object")
        pr = pr or {}
        repo_obj = body.get("repository")
        repo_dict = repo_obj if isinstance(repo_obj, dict) else {}
        repo = str(repo_dict.get("full_name", "unknown/repo"))
        pr_number = _safe_int(body.get("number") or pr.get("number"), 0)
        pr_title = str(pr.get("title", ""))
        pr_body = str(pr.get("body") or "")
        labels = [
            str(lbl.get("name", ""))
            for lbl in (pr.get("labels") or [])
            if isinstance(lbl, dict)
        ]

        files_raw = body.get("files") or pr.get("files") or []
        if not isinstance(files_raw, list):
            raise HTTPException(status_code=400, detail="Invalid 'files' list in webhook payload")
        files = [
            PRFileChange(
                filename=str(item.get("filename", "")),
                status=str(item.get("status", "modified")),
                additions=_safe_int(item.get("additions"), 0),
                deletions=_safe_int(item.get("deletions"), 0),
                patch=str(item.get("patch", "")),
            )
            for item in files_raw
            if isinstance(item, dict) and item.get("filename")
        ]

        report = triage_engine.triage_pr(
            repo=repo,
            pr_number=pr_number,
            pr_title=pr_title,
            files=files,
            labels=labels,
            pr_body=pr_body,
        )
        markdown_review = report.render_markdown_review()

        comment_posted = False
        if github_app_client is not None and pr_number > 0 and repo != "unknown/repo":
            await github_app_client.post_pr_comment(
                repo=repo,
                pr_number=pr_number,
                body=markdown_review,
            )
            comment_posted = True

        if devx_tracker is not None and devx_tracker.enabled:
            devx_tracker.record_pr_first_pass(
                report.recommended_action == "approve_candidate",
                ai_assisted=report.ai_authored,
            )

        if audit_logger is not None:
            await audit_logger.log(
                AuditEvent(
                    event_type=AuditEventType.AGENT_COMPLETED,
                    timestamp=datetime.now(UTC),
                    user_id="github-webhook",
                    subject_id=None,
                    action=f"Pre-human PR triage #{pr_number} ({report.recommended_action})",
                    resource_type="github_pr",
                    resource_id=f"{repo}#{pr_number}",
                    result="success",
                    metadata={
                        "risk_score": report.risk_score,
                        "risk_level": report.risk_level,
                        "spec_drift_detected": report.spec_drift_detected,
                        "comment_posted": comment_posted,
                    },
                )
            )

        return {
            "report": report.to_dict(),
            "markdown_review": markdown_review,
            "comment_posted": comment_posted,
        }

    @router.post("/jira")
    async def jira_issue_trigger_webhook(request: Request) -> dict[str, Any]:
        """Signed Jira webhook launching a governed Value Stream run for ``pvs-ready`` issues."""
        raw_body = await _read_bounded_webhook_body(request)
        sig = request.headers.get("x-hub-signature-256") or request.headers.get("x-jira-signature")
        if not verify_jira_signature(raw_body, sig, jira_webhook_secret):
            raise HTTPException(status_code=401, detail="Invalid Jira webhook signature")

        try:
            body = json.loads(raw_body.decode("utf-8"))
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Malformed Jira webhook JSON") from exc
        if not isinstance(body, dict):
            raise HTTPException(
                status_code=400, detail="Jira webhook payload must be a JSON object"
            )

        trigger = parse_jira_trigger_event(body, trigger_label=jira_trigger_label)
        if trigger is None:
            return {
                "accepted": False,
                "reason": f"Issue missing required trigger label '{jira_trigger_label}'",
            }

        squad_id = trigger.squad_id or trigger.project_key.lower()
        repo_policy: dict[str, Any] | None = None
        if platform_store is not None:
            if not trigger.squad_id:
                for sq in await platform_store.list_squads():
                    if sq.jira_project_key.upper() == trigger.project_key.upper():
                        squad_id = sq.squad_id
                        break
            if trigger.repo_id:
                repo_rec = await platform_store.get_repository(trigger.repo_id, squad_id=squad_id)
                if repo_rec is not None:
                    repo_policy = {
                        "repo_id": repo_rec.repo_id,
                        "github_full_name": repo_rec.github_full_name,
                        "default_branch": repo_rec.default_branch,
                        "tier": repo_rec.tier,
                        "required_approvals": int(repo_rec.required_approvals or 1),
                        "required_roles": list(repo_rec.required_roles or ("approver",)),
                        "block_self_approval": repo_rec.tier == "tier-1",
                        "sandbox_image": repo_rec.sandbox_image,
                    }

        if finops_budget is not None:
            try:
                await finops_budget.check_can_start(squad_id)
            except SquadBudgetExceededError as exc:
                raise HTTPException(
                    status_code=402,
                    detail={
                        "error_code": "budget_exceeded",
                        "message": str(exc),
                        "budget": exc.status.to_dict(),
                    },
                ) from exc

        now = datetime.now(UTC)
        run_id = new_run_id()
        record = DurableRunRecord(
            run_id=run_id,
            tenant_id=squad_id,
            problem_id=trigger.issue_key,
            problem_payload={
                "title": trigger.summary,
                "description": trigger.description,
                "jira_issue_key": trigger.issue_key,
                "jira_project_key": trigger.project_key,
                "labels": list(trigger.labels),
                "execution_mode": "async_worker",
                "require_human_approval": True,
                **({"repo_id": trigger.repo_id} if trigger.repo_id else {}),
                **({"repository_policy": repo_policy} if repo_policy is not None else {}),
            },
            status="pending",
            current_stage="queued",
            created_by=trigger.reporter,
            created_at=now,
            updated_at=now,
            stages={"queued": {"status": "pending", "queued_at": now.isoformat()}},
        )
        await run_store.create_run(record)

        wf_or_job_id = ""
        if workflow_engine is not None:
            wf_or_job_id = await workflow_engine.start_run(record, require_human_approval=True)
        elif job_queue is not None:
            job = await job_queue.enqueue(
                run_id=run_id,
                tenant_id=squad_id,
                job_type="start",
                payload={"require_human_approval": True},
            )
            wf_or_job_id = job.job_id
            if worker is not None:
                worker.notify()

        if event_bus is not None:
            await event_bus.publish(
                run_id=run_id,
                tenant_id=squad_id,
                event_type="run.queued",
                stage_name="queued",
                payload={
                    "source": "jira_webhook",
                    "jira_issue_key": trigger.issue_key,
                    "workflow_id": wf_or_job_id,
                },
            )

        if audit_logger is not None:
            await audit_logger.log(
                AuditEvent(
                    event_type=AuditEventType.AGENT_STARTED,
                    timestamp=now,
                    user_id=trigger.reporter,
                    subject_id=None,
                    action=f"Triggered run {run_id} from Jira issue {trigger.issue_key}",
                    resource_type="jira_issue",
                    resource_id=trigger.issue_key,
                    result="success",
                    metadata={
                        "tenant_id": squad_id,
                        "run_id": run_id,
                        "workflow_id": wf_or_job_id,
                    },
                )
            )

        return {
            "accepted": True,
            "run_id": run_id,
            "squad_id": squad_id,
            "jira_issue_key": trigger.issue_key,
            "workflow_id": wf_or_job_id,
            "repository_policy": repo_policy,
        }

    @router.post("/slack/interactions")
    async def slack_hitl_interaction_webhook(request: Request) -> dict[str, Any]:
        raw_body = await _read_bounded_webhook_body(request)
        ts = request.headers.get("x-slack-request-timestamp")
        sig = request.headers.get("x-slack-signature")
        if not verify_slack_signature(raw_body, ts, sig, slack_signing_secret):
            raise HTTPException(status_code=401, detail="Invalid or expired Slack signature")

        content_type = (request.headers.get("content-type") or "").lower()
        try:
            if "application/x-www-form-urlencoded" in content_type:
                parsed_form = parse_qs(raw_body.decode("utf-8"))
                payload_json = parsed_form.get("payload", [""])[0]
                payload = json.loads(payload_json)
            else:
                payload = json.loads(raw_body.decode("utf-8"))
        except Exception as exc:
            raise HTTPException(
                status_code=400, detail="Malformed Slack interaction payload"
            ) from exc

        try:
            return await slack_handler.handle_interaction(payload)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return router
