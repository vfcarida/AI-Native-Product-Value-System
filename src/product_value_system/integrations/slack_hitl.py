"""
Interactive Slack Block Kit HITL Approval Bot & Cryptographic Request
Verification (EVO-P3-17).

Features:
- Slack ``v0`` HMAC-SHA256 signature verification in constant time
  (``hmac.compare_digest``) with 5-minute replay-attack window
- Rich Slack Block Kit approval card builder for ``decision_gate`` pauses
- ``SlackHITLHandler`` resolving approvals directly in ``DurableRunStore``
  and writing immutable HMAC-signed audit records to ``AuditLogger``
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import UTC, datetime
from typing import Any

from product_value_system.compliance.audit_logger import (
    AuditEvent,
    AuditEventType,
    AuditLogger,
)
from product_value_system.persistence.run_store import DurableRunRecord, DurableRunStore


def sign_slack_request(body: bytes, timestamp: str, signing_secret: str) -> str:
    """Compute Slack ``v0=<hex>`` HMAC-SHA256 request signature."""
    basestring = f"v0:{timestamp}:".encode() + body
    digest = hmac.new(signing_secret.encode("utf-8"), basestring, hashlib.sha256).hexdigest()
    return f"v0={digest}"


def verify_slack_signature(
    body: bytes,
    timestamp_header: str | None,
    signature_header: str | None,
    signing_secret: str,
    *,
    max_skew_seconds: int = 300,
    now_ts: float | None = None,
) -> bool:
    """Verify Slack ``X-Slack-Signature`` and timestamp replay window in constant time."""
    if not signing_secret or not timestamp_header or not signature_header:
        return False
    if not signature_header.startswith("v0="):
        return False
    try:
        req_ts = float(timestamp_header)
    except ValueError:
        return False

    ref_now = time.time() if now_ts is None else float(now_ts)
    if abs(ref_now - req_ts) > max_skew_seconds:
        return False

    expected = sign_slack_request(body, timestamp_header.strip(), signing_secret)
    return hmac.compare_digest(signature_header.strip(), expected)


def build_approval_block_kit(
    run: DurableRunRecord,
    *,
    quorum: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generate an interactive Slack Block Kit message for a pending HITL approval gate."""
    title = str(run.problem_payload.get("title", run.problem_id))
    action_value = json.dumps({"run_id": run.run_id, "tenant_id": run.tenant_id})
    repo_policy = run.problem_payload.get("repository_policy") or {}
    tier = str(repo_policy.get("tier") or "standard")
    req_approvals = int(
        (quorum or {}).get("required_approvals")
        or repo_policy.get("required_approvals")
        or 1
    )
    received = int((quorum or {}).get("approvals_received") or 0)
    missing_roles = list(
        (quorum or {}).get("missing_roles") or repo_policy.get("required_roles") or []
    )
    quorum_text = (
        f"*Quorum ({tier}):* `{received}/{req_approvals}`"
        + (f" — Missing roles: `{', '.join(missing_roles)}`" if missing_roles else " — Ready")
    )
    return {
        "text": f"PVS HITL Approval Required: {title} ({run.run_id}) [{received}/{req_approvals}]",
        "blocks": [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": f"PVS Decision Gate — {run.problem_id} ({tier})",
                },
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Run ID:*\n`{run.run_id}`"},
                    {"type": "mrkdwn", "text": f"*Squad:*\n`{run.tenant_id}`"},
                    {"type": "mrkdwn", "text": f"*Stage:*\n`{run.current_stage}`"},
                    {"type": "mrkdwn", "text": f"*Requested By:*\n`{run.created_by}`"},
                ],
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Problem:* {title}\n{quorum_text}"},
            },
            {
                "type": "actions",
                "block_id": f"pvs_hitl_{run.run_id}",
                "elements": [
                    {
                        "type": "button",
                        "action_id": "pvs_approve_run",
                        "style": "primary",
                        "text": {"type": "plain_text", "text": "Approve & Resume"},
                        "value": action_value,
                    },
                    {
                        "type": "button",
                        "action_id": "pvs_reject_run",
                        "style": "danger",
                        "text": {"type": "plain_text", "text": "Reject & Cancel"},
                        "value": action_value,
                    },
                ],
            },
        ],
    }


def build_finops_alert_block_kit(status: Any) -> dict[str, Any]:
    """Generate a Slack Block Kit alert card for 80% FinOps soft alert or 100% hard cap."""
    data = status.to_dict() if hasattr(status, "to_dict") else dict(status)
    squad_id = str(data.get("squad_id", "unknown"))
    hard_cap = bool(data.get("hard_cap_exceeded", False))
    monthly_spent = float(data.get("monthly_spent_usd", 0.0))
    monthly_limit = float(data.get("effective_monthly_limit_usd", 0.0))
    util_pct = float(data.get("monthly_utilization_pct", 0.0)) * 100.0
    severity = "HARD CAP REACHED (100%)" if hard_cap else "Soft Budget Alert (>= 80%)"
    guidance = (
        "New runs are paused. A `platform_admin` can grant a temporary audited override via "
        f"`POST /api/v1/finops/squads/{squad_id}/overrides`."
        if hard_cap
        else "Monitor squad spend or request a proactive budget review before hitting 100%."
    )
    return {
        "text": (
            f"PVS FinOps {severity}: squad={squad_id} "
            f"(${monthly_spent:.2f}/${monthly_limit:.2f})"
        ),
        "blocks": [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": f"FinOps {severity} — {squad_id}",
                },
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Squad:*\n`{squad_id}`"},
                    {"type": "mrkdwn", "text": f"*Utilization:*\n`{util_pct:.1f}%`"},
                    {
                        "type": "mrkdwn",
                        "text": f"*Monthly Spend:*\n`${monthly_spent:.2f} / ${monthly_limit:.2f}`",
                    },
                ],
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": guidance},
            },
        ],
    }


class SlackHITLHandler:
    """
    Handles verified Slack Block Kit approve/reject callbacks against
    ``DurableRunStore``, ``PlatformCatalogStore`` (Tier-1 dual-approval quorum),
    and ``WorkflowEngine`` (Temporal signals).
    """

    def __init__(
        self,
        run_store: DurableRunStore,
        *,
        audit_logger: AuditLogger | None = None,
        job_queue: Any | None = None,
        event_bus: Any | None = None,
        worker: Any | None = None,
        platform_store: Any | None = None,
        workflow_engine: Any | None = None,
        user_roles: dict[str, str] | None = None,
    ) -> None:
        self.run_store = run_store
        self.audit_logger = audit_logger
        self.job_queue = job_queue
        self.event_bus = event_bus
        self.worker = worker
        self.platform_store = platform_store
        self.workflow_engine = workflow_engine
        self.user_roles: dict[str, str] = dict(user_roles or {})

    def _parse_interaction_payload(
        self,
        payload: dict[str, Any],
    ) -> tuple[str, str, str, str, str]:
        """Validate and extract ``(decision, run_id, tenant_id, slack_user, actor_role)``."""
        actions = payload.get("actions") or []
        if not isinstance(actions, list) or not actions:
            raise ValueError("Slack interaction payload missing 'actions'")

        action = actions[0]
        action_id = str(action.get("action_id", ""))
        if action_id not in {"pvs_approve_run", "pvs_reject_run"}:
            raise ValueError(f"Unsupported Slack action_id: {action_id!r}")

        raw_val = action.get("value", "{}")
        meta = json.loads(raw_val) if isinstance(raw_val, str) else dict(raw_val)
        run_id = str(meta.get("run_id", "")).strip()
        tenant_id = str(meta.get("tenant_id", "")).strip()
        if not run_id or not tenant_id:
            raise ValueError("Slack action value must contain 'run_id' and 'tenant_id'")

        user_info = payload.get("user") or {}
        slack_user = str(user_info.get("username") or user_info.get("id") or "slack-approver")
        actor_role = (
            str(user_info.get("role") or self.user_roles.get(slack_user) or "approver")
            .strip()
            .lower()
        )
        decision = "approved" if action_id == "pvs_approve_run" else "rejected"
        return decision, run_id, tenant_id, slack_user, actor_role

    async def _handle_partial_quorum_progress(
        self,
        record: Any,
        *,
        pending_approval_id: str,
        run_id: str,
        tenant_id: str,
        slack_user: str,
        actor_role: str,
        comment: str,
        quorum: Any,
        quorum_payload: dict[str, Any],
        is_async: bool,
    ) -> dict[str, Any]:
        """Persist and broadcast partial quorum progress when additional approvers are required."""
        gate = dict(record.stages.get("decision_gate") or {})
        gate.update(
            {
                "status": "waiting_approval",
                "updated_at": datetime.now(UTC).isoformat(),
                "quorum": quorum_payload,
            }
        )
        record.stages["decision_gate"] = gate
        await self.run_store.update_run(record)
        if self.event_bus is not None:
            await self.event_bus.publish(
                run_id=run_id,
                tenant_id=tenant_id,
                event_type="hitl.approval_progress",
                stage_name="decision_gate",
                payload={
                    "approval_id": pending_approval_id,
                    "actor_user_id": f"slack:{slack_user}",
                    "actor_role": actor_role,
                    "approvals_received": quorum.approvals_received,
                    "required_approvals": quorum.required_approvals,
                    "missing_roles": list(quorum.missing_roles),
                },
            )
        if is_async and self.workflow_engine is not None:
            await self.workflow_engine.signal_approval(
                run_id,
                tenant_id=tenant_id,
                actor_user_id=f"slack:{slack_user}",
                actor_role=actor_role,
                comment=comment,
                quorum_satisfied=False,
            )
        return {
            "replace_original": False,
            "text": (
                f"Recorded approval `{quorum.approvals_received}/"
                f"{quorum.required_approvals}` for run `{run_id}` by `{slack_user}` "
                f"(missing roles: {', '.join(quorum.missing_roles)})."
            ),
            "run_id": run_id,
            "status": "waiting_approval",
            "quorum": quorum_payload,
        }

    async def _process_tier1_quorum(
        self,
        record: Any,
        *,
        run_id: str,
        tenant_id: str,
        slack_user: str,
        actor_role: str,
        comment: str,
        is_async: bool,
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """Record a multi-approver quorum vote; return ``(quorum_payload, early_response)``."""
        repo_policy = record.problem_payload.get("repository_policy")
        if not isinstance(repo_policy, dict) or self.platform_store is None:
            return None, None

        req_approvals = max(1, int(repo_policy.get("required_approvals", 1)))
        req_roles = tuple(str(r) for r in (repo_policy.get("required_roles") or ["approver"]))
        block_self = bool(repo_policy.get("block_self_approval", False))
        pending_apr = next((a for a in record.approvals if a.status == "pending"), None)
        if pending_apr is None or not (
            req_approvals > 1 or block_self or "appsec" in req_roles
        ):
            return None, None

        quorum = await self.platform_store.record_approval_vote(
            approval_id=pending_apr.approval_id,
            run_id=run_id,
            tenant_id=tenant_id,
            actor_user_id=f"slack:{slack_user}",
            actor_role=actor_role,
            decision="approved",
            comment=comment,
            required_approvals=req_approvals,
            required_roles=req_roles,
            run_created_by=record.created_by,
            block_self_approval=block_self,
        )
        quorum_payload = quorum.to_dict()
        if quorum.is_satisfied:
            return quorum_payload, None

        early_response = await self._handle_partial_quorum_progress(
            record,
            pending_approval_id=pending_apr.approval_id,
            run_id=run_id,
            tenant_id=tenant_id,
            slack_user=slack_user,
            actor_role=actor_role,
            comment=comment,
            quorum=quorum,
            quorum_payload=quorum_payload,
            is_async=is_async,
        )
        return quorum_payload, early_response

    def _apply_decision_to_record(
        self,
        record: Any,
        *,
        decision: str,
        slack_user: str,
        quorum_payload: dict[str, Any] | None,
        is_async: bool,
        now: datetime,
    ) -> None:
        """Mutate run stage metadata and status according to the HITL decision."""
        if decision == "approved":
            gate_done: dict[str, Any] = {
                "status": "completed",
                "approved_by": f"slack:{slack_user}",
                "completed_at": now.isoformat(),
            }
            if quorum_payload is not None:
                gate_done["quorum"] = quorum_payload
            record.stages["decision_gate"] = gate_done
            if is_async and (self.workflow_engine is not None or self.job_queue is not None):
                record.status = "running"
                record.current_stage = "build"
                record.completed_at = None
            else:
                record.stages["specification"] = {
                    "status": "completed",
                    "completed_at": now.isoformat(),
                }
                record.status = "completed"
                record.current_stage = "completed"
                record.completed_at = now
        else:
            record.stages["decision_gate"] = {
                "status": "rejected",
                "rejected_by": f"slack:{slack_user}",
                "completed_at": now.isoformat(),
            }
            record.status = "cancelled"
            record.current_stage = "decision_gate"
            record.completed_at = now

    async def _publish_resolution_events(
        self,
        *,
        run_id: str,
        tenant_id: str,
        decision: str,
        slack_user: str,
        approval_id: str,
        quorum_payload: dict[str, Any] | None,
        comment: str,
        is_async: bool,
    ) -> None:
        """Publish HITL resolution and lifecycle events to ``event_bus`` when configured."""
        if self.event_bus is None:
            return
        await self.event_bus.publish(
            run_id=run_id,
            tenant_id=tenant_id,
            event_type="hitl.approval_resolved",
            stage_name="decision_gate",
            payload={
                "decision": decision,
                "decided_by": f"slack:{slack_user}",
                "approval_id": approval_id,
                **({"quorum": quorum_payload} if quorum_payload is not None else {}),
            },
        )
        if decision == "rejected":
            await self.event_bus.publish(
                run_id=run_id,
                tenant_id=tenant_id,
                event_type="run.cancelled",
                stage_name="decision_gate",
                payload={"reason": comment},
            )
        elif not (is_async and (self.workflow_engine is not None or self.job_queue is not None)):
            await self.event_bus.publish(
                run_id=run_id,
                tenant_id=tenant_id,
                event_type="run.completed",
                stage_name="completed",
                payload={"approved_via": "slack"},
            )

    async def _dispatch_async_signal(
        self,
        *,
        run_id: str,
        tenant_id: str,
        decision: str,
        slack_user: str,
        actor_role: str,
        comment: str,
    ) -> None:
        """Signal the durable workflow engine or enqueue worker resume job."""
        if decision == "approved":
            if self.workflow_engine is not None:
                await self.workflow_engine.signal_approval(
                    run_id,
                    tenant_id=tenant_id,
                    actor_user_id=f"slack:{slack_user}",
                    actor_role=actor_role,
                    comment=comment,
                    quorum_satisfied=True,
                )
            elif self.job_queue is not None:
                await self.job_queue.enqueue(
                    run_id=run_id,
                    tenant_id=tenant_id,
                    job_type="resume",
                    payload={"approved_by": f"slack:{slack_user}"},
                )
                if self.worker is not None:
                    self.worker.notify()
        elif self.workflow_engine is not None:
            await self.workflow_engine.signal_rejection(
                run_id,
                tenant_id=tenant_id,
                actor_user_id=f"slack:{slack_user}",
                comment=comment,
            )

    async def _log_hitl_audit(
        self,
        *,
        now: datetime,
        run_id: str,
        tenant_id: str,
        decision: str,
        slack_user: str,
        approval_id: str,
    ) -> None:
        """Write an immutable audit event for the resolved Slack HITL action."""
        if self.audit_logger is None:
            return
        await self.audit_logger.log(
            AuditEvent(
                event_type=(
                    AuditEventType.AGENT_COMPLETED
                    if decision == "approved"
                    else AuditEventType.AGENT_FAILED
                ),
                timestamp=now,
                user_id=f"slack:{slack_user}",
                subject_id=None,
                action=f"Slack HITL {decision} run {run_id}",
                resource_type="value_stream_run",
                resource_id=run_id,
                result="success" if decision == "approved" else "denied",
                metadata={
                    "tenant_id": tenant_id,
                    "channel": "slack_block_kit",
                    "approval_id": approval_id,
                },
            )
        )

    async def handle_interaction(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Resolve a Slack ``block_actions`` approval click and return Block Kit confirmation."""
        decision, run_id, tenant_id, slack_user, actor_role = self._parse_interaction_payload(
            payload
        )
        comment = f"Decided via Slack interactive HITL by {slack_user}"

        record = await self.run_store.get_run(run_id, tenant_id=tenant_id)
        if record is None:
            raise LookupError(f"Run '{run_id}' not found for tenant '{tenant_id}'")
        if record.status != "waiting_approval":
            return {
                "replace_original": False,
                "text": f"Run `{run_id}` is already `{record.status}` (no change applied).",
            }

        is_async = record.problem_payload.get("execution_mode") == "async_worker"
        quorum_payload: dict[str, Any] | None = None
        if decision == "approved":
            quorum_payload, early_response = await self._process_tier1_quorum(
                record,
                run_id=run_id,
                tenant_id=tenant_id,
                slack_user=slack_user,
                actor_role=actor_role,
                comment=comment,
                is_async=is_async,
            )
            if early_response is not None:
                return early_response

        resolved = await self.run_store.resolve_approval(
            run_id=run_id,
            tenant_id=tenant_id,
            decision=decision,
            decided_by=f"slack:{slack_user}",
            comment=comment,
        )
        if resolved is None:
            return {
                "replace_original": False,
                "text": f"No pending approval gate found for run `{run_id}`.",
            }

        now = datetime.now(UTC)
        self._apply_decision_to_record(
            record,
            decision=decision,
            slack_user=slack_user,
            quorum_payload=quorum_payload,
            is_async=is_async,
            now=now,
        )
        await self.run_store.update_run(record)

        await self._publish_resolution_events(
            run_id=run_id,
            tenant_id=tenant_id,
            decision=decision,
            slack_user=slack_user,
            approval_id=resolved.approval_id,
            quorum_payload=quorum_payload,
            comment=comment,
            is_async=is_async,
        )
        if is_async:
            await self._dispatch_async_signal(
                run_id=run_id,
                tenant_id=tenant_id,
                decision=decision,
                slack_user=slack_user,
                actor_role=actor_role,
                comment=comment,
            )
        await self._log_hitl_audit(
            now=now,
            run_id=run_id,
            tenant_id=tenant_id,
            decision=decision,
            slack_user=slack_user,
            approval_id=resolved.approval_id,
        )

        verb = "Approved & Resumed" if decision == "approved" else "Rejected & Cancelled"
        return {
            "replace_original": True,
            "response_type": "in_channel",
            "text": f"PVS Run `{run_id}` {verb} by @{slack_user} (status: `{record.status}`).",
            "run_id": run_id,
            "status": record.status,
            "decision": decision,
        }
