"""
Signed Enterprise Webhook Routes for the Production ASGI Control Plane:
- ``POST /api/v1/webhooks/github/pr-triage`` (HMAC-SHA256 ``X-Hub-Signature-256``)
- ``POST /api/v1/webhooks/github/ci-autofix`` (Loop 2 Self-Healing CI webhook)
- ``POST /api/v1/webhooks/slack/interactions`` (Slack ``v0`` HMAC-SHA256 + replay check)
- ``POST /api/v1/webhooks/jira`` (Signed Jira ``pvs-ready`` trigger)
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
from product_value_system.fabric.self_healing_ci import SelfHealingCIController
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


def _parse_signed_github_json(
    raw_body: bytes, sig: str | None, secret: str
) -> dict[str, Any]:
    """Verify GitHub HMAC-SHA256 signature and parse JSON object payload."""
    if not verify_github_signature(raw_body, sig, secret):
        raise HTTPException(status_code=401, detail="Invalid GitHub webhook signature")
    try:
        body = json.loads(raw_body.decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Malformed JSON webhook payload") from exc
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Webhook payload must be a JSON object")
    return body


def _extract_pr_files(body: dict[str, Any], pr: dict[str, Any]) -> list[PRFileChange]:
    """Extract validated ``PRFileChange`` entries from a GitHub PR webhook payload."""
    files_raw = body.get("files") or pr.get("files") or []
    if not isinstance(files_raw, list):
        raise HTTPException(status_code=400, detail="Invalid 'files' list in webhook payload")
    return [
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


async def _resolve_jira_squad_and_repo(
    platform_store: Any | None,
    trigger: Any,
) -> tuple[str, dict[str, Any] | None]:
    """Resolve squad ID and repository tier policy from the Platform Catalog."""
    squad_id = trigger.squad_id or trigger.project_key.lower()
    if platform_store is None:
        return squad_id, None
    if not trigger.squad_id:
        for sq in await platform_store.list_squads():
            if sq.jira_project_key.upper() == trigger.project_key.upper():
                squad_id = sq.squad_id
                break
    repo_policy: dict[str, Any] | None = None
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
    return squad_id, repo_policy


def create_integrations_router(
    *,
    run_store: DurableRunStore,
    devx_tracker: DevXTracker | None = None,
    audit_logger: AuditLogger | None = None,
    github_webhook_secret: str = "",
    slack_signing_secret: str = "",
    jira_webhook_secret: str = "",
    ocean_webhook_secret: str = "",
    jira_trigger_label: str = "pvs-ready",
    job_queue: Any | None = None,
    event_bus: Any | None = None,
    worker: Any | None = None,
    platform_store: Any | None = None,
    finops_budget: Any | None = None,
    workflow_engine: Any | None = None,
    github_app_client: Any | None = None,
    ci_autofix_controller: SelfHealingCIController | None = None,
    idp_store: Any | None = None,
    idp_event_bus: Any | None = None,
    pr_governance_store: Any | None = None,
) -> APIRouter:
    """Create cryptographically verified webhook router for GitHub, Slack HITL & Jira."""
    router = APIRouter(prefix="/api/v1/webhooks", tags=["integrations"])
    triage_engine = PreHumanPRTriageEngine()
    autofix_controller = ci_autofix_controller or SelfHealingCIController()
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
        body = _parse_signed_github_json(
            raw_body, request.headers.get("x-hub-signature-256"), github_webhook_secret
        )

        pr = body.get("pull_request")
        if pr is not None and not isinstance(pr, dict):
            raise HTTPException(status_code=400, detail="Invalid 'pull_request' object")
        pr = pr or {}
        repo_obj = body.get("repository")
        repo_dict = repo_obj if isinstance(repo_obj, dict) else {}
        repo = str(repo_dict.get("full_name", "unknown/repo"))
        pr_number = _safe_int(body.get("number") or pr.get("number"), 0)
        labels = [
            str(lbl.get("name", ""))
            for lbl in (pr.get("labels") or [])
            if isinstance(lbl, dict)
        ]
        files = _extract_pr_files(body, pr)

        report = triage_engine.triage_pr(
            repo=repo,
            pr_number=pr_number,
            pr_title=str(pr.get("title", "")),
            files=files,
            labels=labels,
            pr_body=str(pr.get("body") or ""),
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

    @router.post("/github/pr-governance")
    async def github_pr_governance_webhook(request: Request) -> dict[str, Any]:
        """Signed GitHub ``pull_request`` / ``pull_request_review`` Wave 26 governance gate."""
        from product_value_system.integrations.github_pr_governance import (
            process_pull_request_event,
            process_pull_request_review_event,
        )

        if pr_governance_store is None:
            raise HTTPException(
                status_code=503, detail="PR Governance store is not initialized"
            )
        raw_body = await _read_bounded_webhook_body(request)
        body = _parse_signed_github_json(
            raw_body, request.headers.get("x-hub-signature-256"), github_webhook_secret
        )
        tenant_id = (request.headers.get("x-tenant-id") or "default").strip() or "default"
        event_type = (request.headers.get("x-github-event") or "pull_request").strip().lower()
        action = str(body.get("action") or "").strip().lower()

        if event_type == "pull_request_review" or ("review" in body and action == "submitted"):
            result = await process_pull_request_review_event(
                payload=body,
                pr_governance_store=pr_governance_store,
                tenant_id=tenant_id,
                github_app_client=github_app_client,
            )
        elif action in {"", "opened", "synchronize", "reopened", "ready_for_review"}:
            result = await process_pull_request_event(
                payload=body,
                pr_governance_store=pr_governance_store,
                tenant_id=tenant_id,
                github_app_client=github_app_client,
            )
        else:
            return {"accepted": False, "reason": f"Ignored pull_request action '{action}'"}

        if audit_logger is not None and result.get("accepted"):
            dec = result.get("decision") or {}
            await audit_logger.log(
                AuditEvent(
                    event_type=AuditEventType.AGENT_COMPLETED,
                    timestamp=datetime.now(UTC),
                    user_id="github-pr-governance-webhook",
                    subject_id=None,
                    action=f"Wave 26 PR governance ({event_type}:{action or 'evaluate'})",
                    resource_type="github_pr",
                    resource_id=f"{dec.get('repo', 'unknown')}#{dec.get('pr_number', 0)}",
                    result="success",
                    metadata={
                        "decision_id": dec.get("decision_id"),
                        "final_tier": (dec.get("classification") or {}).get("final_tier"),
                        "approval_status": dec.get("approval_status"),
                        "check_run_published": result.get("check_run_published", False),
                    },
                )
            )
        return result

    @router.post("/github/ci-autofix")
    async def github_ci_autofix_webhook(request: Request) -> dict[str, Any]:
        """Signed GitHub ``check_run``/``workflow_run`` failure webhook for Loop 2."""
        raw_body = await _read_bounded_webhook_body(request)
        body = _parse_signed_github_json(
            raw_body, request.headers.get("x-hub-signature-256"), github_webhook_secret
        )

        check_run = body.get("check_run") or body.get("workflow_run") or {}
        if not isinstance(check_run, dict):
            raise HTTPException(status_code=400, detail="Invalid 'check_run'/'workflow_run' object")

        conclusion = str(check_run.get("conclusion") or body.get("conclusion") or "failure").lower()
        if conclusion in {"success", "neutral", "skipped"}:
            return {"accepted": False, "reason": f"Ignored non-failing conclusion '{conclusion}'"}

        repo_obj = body.get("repository")
        repo_dict = repo_obj if isinstance(repo_obj, dict) else {}
        repo = str(repo_dict.get("full_name") or body.get("repo") or "unknown/repo")
        prs = check_run.get("pull_requests") or []
        first_pr = prs[0] if isinstance(prs, list) and prs and isinstance(prs[0], dict) else {}
        pr_number = _safe_int(body.get("pr_number") or first_pr.get("number"), 0)
        head_sha = str(check_run.get("head_sha") or body.get("head_sha") or "")
        check_name = str(check_run.get("name") or body.get("check_name") or "")
        raw_output = check_run.get("output")
        output_obj: dict[str, Any] = raw_output if isinstance(raw_output, dict) else {}
        log_text = str(
            body.get("log_text")
            or output_obj.get("text")
            or output_obj.get("summary")
            or ""
        )
        raw_humans = body.get("human_commit_authors") or []
        human_authors = [str(a) for a in raw_humans] if isinstance(raw_humans, list) else []
        latest_author = str(body.get("latest_commit_author") or "")

        result = await autofix_controller.heal(
            repo=repo,
            pr_number=pr_number,
            head_sha=head_sha,
            log_text=log_text,
            check_name=check_name,
            human_commit_authors=human_authors,
            latest_commit_author=latest_author,
        )
        if audit_logger is not None:
            await audit_logger.log(
                AuditEvent(
                    event_type=AuditEventType.AGENT_COMPLETED,
                    timestamp=datetime.now(UTC),
                    user_id="github-ci-autofix",
                    subject_id=None,
                    action=f"Loop 2 CI auto-fix {repo}#{pr_number} ({result.category.value})",
                    resource_type="github_ci",
                    resource_id=f"{repo}@{head_sha[:12]}",
                    result="success" if result.healed else "failure",
                    metadata={
                        "category": result.category.value,
                        "healed": result.healed,
                        "pushed": result.pushed,
                        "escalated_to_human": result.escalated_to_human,
                        "skipped_reason": result.skipped_reason,
                    },
                )
            )
        return {"accepted": True, "result": result.to_dict()}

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

        squad_id, repo_policy = await _resolve_jira_squad_and_repo(platform_store, trigger)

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

    @router.post("/ocean/{integration_id}")
    async def ocean_webhook_ingest(integration_id: str, request: Request) -> dict[str, Any]:
        """Ingest HMAC-SHA256 signed live Ocean exporter payloads directly into the Catalog."""
        from product_value_system.idp.executors import verify_hmac_signature
        from product_value_system.idp.ocean_ingestor import ingest_mapped_payloads

        if idp_store is None:
            raise HTTPException(status_code=503, detail="IDP catalog store is not initialized")
        effective_secret = ocean_webhook_secret or github_webhook_secret
        if not effective_secret:
            raise HTTPException(status_code=503, detail="Ocean webhook secret is not configured")

        raw_body = await _read_bounded_webhook_body(request)
        sig = request.headers.get("x-pvs-signature-256") or request.headers.get(
            "x-hub-signature-256"
        )
        if not verify_hmac_signature(raw_body, sig, effective_secret):
            raise HTTPException(status_code=401, detail="Invalid Ocean webhook HMAC signature")

        try:
            parsed = json.loads(raw_body.decode("utf-8"))
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Malformed Ocean JSON payload") from exc

        payloads = (
            [p for p in parsed if isinstance(p, dict)]
            if isinstance(parsed, list)
            else ([parsed] if isinstance(parsed, dict) else [])
        )
        if not payloads:
            raise HTTPException(status_code=400, detail="Webhook body must be a JSON object/array")

        tenant_id = (request.headers.get("x-tenant-id") or "default").strip() or "default"
        await idp_store.ensure_seeded(tenant_id)
        rec = await idp_store.get_integration(integration_id, tenant_id=tenant_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Ocean integration not found")

        try:
            synced_ids, saved_int = await ingest_mapped_payloads(
                idp_store=idp_store,
                integration=rec,
                tenant_id=tenant_id,
                payloads=payloads,
                source_label="webhook",
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if idp_event_bus is not None:
            idp_event_bus.publish(
                tenant_id,
                "integration.synced",
                {
                    "integration_id": integration_id,
                    "source": "webhook",
                    "synced_identifiers": synced_ids,
                },
            )
        return {
            "ingested": True,
            "tenant_id": tenant_id,
            "integration_id": integration_id,
            "synced_identifiers": synced_ids,
            "integration": saved_int.to_dict(),
        }

    return router
