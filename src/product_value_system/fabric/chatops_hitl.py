"""Bidirectional ChatOps HITL Bridge (Slack, MS Teams & GitHub PR Comments) (Wave 21 / v6.2.0).

Enables engineers and SREs to receive rich HITL approval cards and approve/reject
Autonomous SRE remediations or Outermost Memory Loop rule proposals directly from
Slack Block Kit, Microsoft Teams Adaptive Cards, or GitHub Pull Request comments
(``/pvs approve <id>`` / ``/pvs reject <id>``) with constant-time HMAC signature
verification and SSRF-hardened outbound webhook delivery.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx

from product_value_system.idp.executors import compute_hmac_signature, validate_outbound_url

VALID_CHATOPS_PROVIDERS: frozenset[str] = frozenset({"slack", "teams", "github"})
VALID_TARGET_KINDS: frozenset[str] = frozenset({"sre_run", "retrospective_proposal"})
_CMD_RE = re.compile(
    r"/pvs\s+(approve|reject)\s+([A-Za-z0-9_.-]+)(?:\s+(.*))?", re.IGNORECASE
)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True)
class ChatOpsNotificationReceipt:
    """Receipt returned after building or dispatching a ChatOps HITL approval card."""

    receipt_id: str
    provider: str
    target_kind: str
    target_id: str
    status: str  # dispatched | preview_ready | blocked | failed
    card_payload: dict[str, Any]
    details: dict[str, Any] = field(default_factory=dict)
    sent_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize ChatOps receipt to a JSON-safe dictionary."""
        return {
            "receipt_id": self.receipt_id,
            "provider": self.provider,
            "target_kind": self.target_kind,
            "target_id": self.target_id,
            "status": self.status,
            "card_payload": dict(self.card_payload),
            "details": dict(self.details),
            "sent_at": self.sent_at,
        }


@dataclass(frozen=True)
class ChatOpsDecisionEvent:
    """Normalized inbound ChatOps HITL approval or rejection command."""

    provider: str
    target_kind: str
    target_id: str
    decision: str  # approve | reject
    actor: str
    comment: str = ""


def build_chatops_hitl_card(
    provider: str,
    *,
    target_kind: str,
    target_id: str,
    title: str,
    summary: str,
    severity: str = "high",
    blast_radius: float = 0.0,
) -> dict[str, Any]:
    """Build a native Slack Block Kit, MS Teams Adaptive Card, or GitHub PR comment card."""
    prov = provider.strip().lower()
    if prov not in VALID_CHATOPS_PROVIDERS:
        raise ValueError(f"Unsupported ChatOps provider '{provider}'")

    if prov == "slack":
        return {
            "text": f"[PVS HITL] {title} ({target_id})",
            "blocks": [
                {
                    "type": "header",
                    "text": {"type": "plain_text", "text": f"PVS HITL Gate: {title[:120]}"},
                },
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": (
                            f"*Target*: `{target_kind}:{target_id}` · "
                            f"*Severity*: `{severity.upper()}` · "
                            f"*Blast*: `{blast_radius:.1f}`\n{summary[:400]}"
                        ),
                    },
                },
                {
                    "type": "actions",
                    "elements": [
                        {
                            "type": "button",
                            "style": "primary",
                            "text": {"type": "plain_text", "text": "Approve HITL"},
                            "action_id": "pvs_hitl_approve",
                            "value": f"{target_kind}:{target_id}:approve",
                        },
                        {
                            "type": "button",
                            "style": "danger",
                            "text": {"type": "plain_text", "text": "Reject HITL"},
                            "action_id": "pvs_hitl_reject",
                            "value": f"{target_kind}:{target_id}:reject",
                        },
                    ],
                },
            ],
        }

    if prov == "teams":
        return {
            "type": "AdaptiveCard",
            "version": "1.5",
            "body": [
                {"type": "TextBlock", "text": f"PVS HITL Gate: {title}", "weight": "Bolder"},
                {
                    "type": "TextBlock",
                    "text": f"{target_kind}:{target_id} ({severity.upper()}) — {summary[:400]}",
                    "wrap": True,
                },
            ],
            "actions": [
                {
                    "type": "Action.Submit",
                    "title": "Approve HITL",
                    "data": {
                        "target_kind": target_kind,
                        "target_id": target_id,
                        "decision": "approve",
                    },
                },
                {
                    "type": "Action.Submit",
                    "title": "Reject HITL",
                    "data": {
                        "target_kind": target_kind,
                        "target_id": target_id,
                        "decision": "reject",
                    },
                },
            ],
        }

    # github PR comment markdown
    return {
        "body": (
            f"### PVS Human-in-the-Loop Gate (`{target_kind}:{target_id}`)\n\n"
            f"- **Title**: {title}\n"
            f"- **Severity**: `{severity.upper()}` · **Blast Radius**: `{blast_radius:.1f}`\n"
            f"- **Summary**: {summary[:400]}\n\n"
            f"Reply with `/pvs approve {target_id}` or `/pvs reject {target_id} <reason>`."
        )
    }


def verify_chatops_signature(
    provider: str,
    raw_body: bytes,
    headers: dict[str, str],
    secret: str,
    *,
    max_skew_seconds: int = 300,
    now: float | None = None,
) -> bool:
    """Verify Slack ``v0=`` (with 300s replay check), GitHub ``sha256=``, or Teams HMAC."""
    if not secret:
        return False
    norm = {k.lower(): v.strip() for k, v in headers.items()}
    prov = provider.strip().lower()

    if prov == "slack":
        ts = norm.get("x-slack-request-timestamp", "")
        sig = norm.get("x-slack-signature", "")
        if not ts or not sig.startswith("v0="):
            return False
        try:
            ts_int = int(ts)
        except ValueError:
            return False
        current = time.time() if now is None else float(now)
        if abs(current - ts_int) > max(1, int(max_skew_seconds)):
            return False
        basestring = f"v0:{ts}:".encode() + raw_body
        expected = "v0=" + hmac.new(secret.encode("utf-8"), basestring, hashlib.sha256).hexdigest()
        return hmac.compare_digest(sig, expected)

    header_key = "x-hub-signature-256" if prov == "github" else "x-pvs-signature-256"
    provided = norm.get(header_key, "")
    if not provided.startswith("sha256="):
        return False
    expected_hex = compute_hmac_signature(raw_body, secret)
    return hmac.compare_digest(provided, expected_hex)


def _parse_slash_command(
    prov: str, comment_text: str, payload: dict[str, Any]
) -> ChatOpsDecisionEvent:
    """Parse a ``/pvs approve|reject <target_id>`` slash command string."""
    match = _CMD_RE.search(comment_text)
    if not match:
        raise ValueError(
            "ChatOps command must follow '/pvs approve <target_id>' or '/pvs reject <id>'"
        )
    decision = match.group(1).lower()
    target_id = match.group(2).strip()
    note = (match.group(3) or "").strip()
    default_kind = "retrospective_proposal" if target_id.startswith("ret_") else "sre_run"
    inferred_kind = str(payload.get("target_kind") or default_kind)
    return ChatOpsDecisionEvent(
        provider=prov,
        target_kind=inferred_kind,
        target_id=target_id,
        decision=decision,
        actor=str(payload.get("actor") or f"{prov}-operator"),
        comment=note,
    )


def parse_chatops_command(
    provider: str,
    payload: dict[str, Any],
) -> ChatOpsDecisionEvent:
    """Normalize a Slack action, Teams submit, or GitHub ``/pvs`` PR comment into a decision."""
    prov = provider.strip().lower()
    if prov not in VALID_CHATOPS_PROVIDERS:
        raise ValueError(f"Unsupported ChatOps provider '{provider}'")

    comment_text = str(payload.get("command_text") or payload.get("body") or "").strip()
    if comment_text:
        return _parse_slash_command(prov, comment_text, payload)

    target_kind = str(payload.get("target_kind") or "sre_run")
    target_id = str(payload.get("target_id") or "").strip()
    decision = str(payload.get("decision") or "").strip().lower()
    if target_kind not in VALID_TARGET_KINDS:
        raise ValueError(f"Unsupported target_kind '{target_kind}'")
    if not target_id or decision not in {"approve", "reject"}:
        raise ValueError("Both target_id and decision ('approve'|'reject') are required")
    return ChatOpsDecisionEvent(
        provider=prov,
        target_kind=target_kind,
        target_id=target_id,
        decision=decision,
        actor=str(payload.get("actor") or f"{prov}-operator"),
        comment=str(payload.get("comment") or "").strip(),
    )


async def dispatch_chatops_notification(
    *,
    provider: str,
    target_kind: str,
    target_id: str,
    title: str,
    summary: str,
    severity: str = "high",
    blast_radius: float = 0.0,
    webhook_url: str = "",
    signing_secret: str = "",
    allowed_hosts: tuple[str, ...] = (),
    transport: httpx.AsyncBaseTransport | None = None,
) -> ChatOpsNotificationReceipt:
    """Build and optionally POST an SSRF-guarded, HMAC-signed ChatOps HITL approval card."""
    receipt_id = f"cht_{uuid.uuid4().hex[:10]}"
    card = build_chatops_hitl_card(
        provider,
        target_kind=target_kind,
        target_id=target_id,
        title=title,
        summary=summary,
        severity=severity,
        blast_radius=blast_radius,
    )
    cleaned_url = webhook_url.strip()
    if not cleaned_url:
        return ChatOpsNotificationReceipt(
            receipt_id=receipt_id,
            provider=provider.lower(),
            target_kind=target_kind,
            target_id=target_id,
            status="preview_ready",
            card_payload=card,
            details={"reason": "No webhook_url configured; returning interactive card payload"},
        )

    try:
        validated_url = validate_outbound_url(
            cleaned_url,
            allowed_hosts=allowed_hosts,
            allow_http=bool(allowed_hosts),
            resolve_dns=transport is None,
        )
    except ValueError as exc:
        return ChatOpsNotificationReceipt(
            receipt_id=receipt_id,
            provider=provider.lower(),
            target_kind=target_kind,
            target_id=target_id,
            status="blocked",
            card_payload=card,
            details={"reason": f"SSRF guard blocked ChatOps webhook URL: {exc}"},
        )

    body_bytes = json.dumps(card, sort_keys=True).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if signing_secret:
        headers["X-PVS-Signature-256"] = compute_hmac_signature(body_bytes, signing_secret)
    async with httpx.AsyncClient(
        timeout=15.0, transport=transport, follow_redirects=False
    ) as client:
        resp = await client.post(validated_url, content=body_bytes, headers=headers)
    if resp.status_code >= 300:
        return ChatOpsNotificationReceipt(
            receipt_id=receipt_id,
            provider=provider.lower(),
            target_kind=target_kind,
            target_id=target_id,
            status="failed",
            card_payload=card,
            details={"http_status": resp.status_code, "body": resp.text[:300]},
        )
    return ChatOpsNotificationReceipt(
        receipt_id=receipt_id,
        provider=provider.lower(),
        target_kind=target_kind,
        target_id=target_id,
        status="dispatched",
        card_payload=card,
        details={"http_status": resp.status_code, "url": validated_url},
    )


__all__ = [
    "ChatOpsDecisionEvent",
    "ChatOpsNotificationReceipt",
    "VALID_CHATOPS_PROVIDERS",
    "VALID_TARGET_KINDS",
    "build_chatops_hitl_card",
    "dispatch_chatops_notification",
    "parse_chatops_command",
    "verify_chatops_signature",
]
