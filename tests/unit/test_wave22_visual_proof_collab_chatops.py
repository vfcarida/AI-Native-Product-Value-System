"""Wave 21 (v6.2.0) Visual Proof Evidence Bundle, Mission Collaboration & ChatOps HITL tests:
- VisualEvidenceBundler: SHA-256 visual/PNG/SVG proof bundles & PR Evidence Markdown
- MissionCollaborationHub: multiplayer reviewer presence, worker logs & SSE broadcast
- ChatOps HITL Bridge: Slack Block Kit, MS Teams Adaptive Cards, GitHub PR `/pvs` commands,
  constant-time HMAC verification (Slack v0 / GitHub sha256 / Teams), and SSRF protection
- Control Plane APIs: /missions/{id}/milestones/{mid}/visual-proof, /presence, /logs, /stream,
  and /fabric/chatops/{notify,decision}
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from product_value_system.api.app_factory import ProductionSettings, create_production_app
from product_value_system.api.auth import DEFAULT_ROLE_PERMISSIONS, TenantContext
from product_value_system.fabric.chatops_hitl import (
    build_chatops_hitl_card,
    dispatch_chatops_notification,
    parse_chatops_command,
    verify_chatops_signature,
)
from product_value_system.fabric.mission_collab import MissionCollaborationHub
from product_value_system.fabric.visual_proof import VisualEvidenceBundler


def _make_app_and_headers() -> tuple[object, dict[str, str]]:
    api_key = "w21-test-key"
    settings = ProductionSettings(
        database_url=":memory:",
        enable_tracing=False,
        enable_worker=False,
        allow_anonymous_dev=False,
        api_keys={
            api_key: TenantContext(
                tenant_id="tenant-w21",
                user_id="w21-lead",
                role="platform_admin",
                permissions=DEFAULT_ROLE_PERMISSIONS["platform_admin"],
            )
        },
    )
    return create_production_app(settings), {"X-API-Key": api_key}


def test_visual_evidence_bundler_generates_sha256_svg_and_png_pr_evidence() -> None:
    """VisualEvidenceBundler produces deterministic SHA-256 bundles for both SVG and PNG proofs."""
    bundler = VisualEvidenceBundler()
    ok_bundle = bundler.capture_bundle(
        mission_id="msn_demo1",
        milestone_id="ms_2",
        route_tested="/missions",
        viewport="1440x900",
    )
    assert ok_bundle.status == "passed"
    assert ok_bundle.capture_mode == "synthetic_preview"
    assert ok_bundle.to_dict()["capture_mode"] == "synthetic_preview"
    assert ok_bundle.preview_data_uri.startswith("data:image/svg+xml;base64,")
    assert len(ok_bundle.sha256) == 24
    assert "Visual Proof Evidence" in ok_bundle.evidence_markdown
    assert "synthetic_preview" in ok_bundle.evidence_markdown
    assert ok_bundle.to_dict()["console_error_count"] == 0

    fail_bundle = bundler.capture_bundle(
        mission_id="msn_demo1",
        milestone_id="ms_2",
        route_tested="/fabric",
        console_errors=("Uncaught TypeError: undefined",),
        screenshot_png_bytes=b"\x89PNG\r\n\x1a\nfake",
    )
    assert fail_bundle.status == "failed"
    assert fail_bundle.capture_mode == "live_playwright_png"
    assert fail_bundle.to_dict()["capture_mode"] == "live_playwright_png"
    assert fail_bundle.preview_data_uri.startswith("data:image/png;base64,")


def test_mission_collaboration_hub_presence_logs_and_tenant_isolation() -> None:
    """MissionCollaborationHub tracks presence, worker logs, and isolates tenants cleanly."""
    hub = MissionCollaborationHub(presence_ttl_seconds=60.0)
    q = hub.subscribe(tenant_id="t-a", mission_id="m-1")
    hub.upsert_presence(
        tenant_id="t-a",
        mission_id="m-1",
        user_id="alice",
        role="staff_eng",
        active_milestone_id="ms_1",
        cursor_line=18,
    )
    hub.append_log(
        tenant_id="t-a",
        mission_id="m-1",
        milestone_id="ms_1",
        message="AST Verification Guard passed",
        actor="@pvs-agent",
    )
    assert len(hub.list_presence(tenant_id="t-a", mission_id="m-1")) == 1
    assert hub.list_presence(tenant_id="t-b", mission_id="m-1") == []
    assert len(hub.list_logs(tenant_id="t-a", mission_id="m-1")) == 1
    evt1 = q.get_nowait()
    evt2 = q.get_nowait()
    assert evt1.event_type == "presence.updated"
    assert evt2.event_type == "worker.log"
    hub.unsubscribe(tenant_id="t-a", mission_id="m-1", queue=q)


@pytest.mark.asyncio
async def test_chatops_cards_hmac_verification_commands_and_ssrf_guard() -> None:
    """ChatOps HITL supports Slack/Teams/GitHub cards, HMAC verify, command parsing & SSRF."""
    slack_card = build_chatops_hitl_card(
        "slack",
        target_kind="sre_run",
        target_id="sre_cve_seeded_01",
        title="CVE cryptography upgrade",
        summary="Upgrade cryptography to 44.0.3",
    )
    assert "blocks" in slack_card
    teams_card = build_chatops_hitl_card(
        "teams",
        target_kind="sre_run",
        target_id="sre_cve_seeded_01",
        title="CVE cryptography upgrade",
        summary="Upgrade cryptography to 44.0.3",
    )
    assert teams_card["type"] == "AdaptiveCard"
    gh_card = build_chatops_hitl_card(
        "github",
        target_kind="retrospective_proposal",
        target_id="ret_unicode_parity_01",
        title="UTF-8 Parity Rule",
        summary="Preserve ensure_ascii=False",
    )
    assert "/pvs approve ret_unicode_parity_01" in gh_card["body"]

    # Slack v0 HMAC signature check (fresh timestamp within 300s replay window)
    secret = "chatops-signing-secret"
    raw_body = b'{"command_text":"/pvs approve sre_cve_seeded_01"}'
    ts = str(int(time.time()))
    slack_base = f"v0:{ts}:".encode() + raw_body
    slack_sig = "v0=" + hmac.new(secret.encode(), slack_base, hashlib.sha256).hexdigest()
    assert verify_chatops_signature(
        "slack",
        raw_body,
        {"X-Slack-Request-Timestamp": ts, "X-Slack-Signature": slack_sig},
        secret,
    )
    assert not verify_chatops_signature(
        "slack",
        raw_body,
        {"X-Slack-Request-Timestamp": ts, "X-Slack-Signature": "v0=deadbeef"},
        secret,
    )

    # Command parser
    evt = parse_chatops_command(
        "github", {"command_text": "/pvs approve ret_unicode_parity_01 looks great", "actor": "bob"}
    )
    assert evt.target_kind == "retrospective_proposal"
    assert evt.target_id == "ret_unicode_parity_01"
    assert evt.decision == "approve"
    assert evt.actor == "bob"

    # SSRF block vs successful MockTransport webhook dispatch
    blocked = await dispatch_chatops_notification(
        provider="slack",
        target_kind="sre_run",
        target_id="sre_1",
        title="Test",
        summary="Test",
        webhook_url="http://169.254.169.254/latest/meta-data/",
    )
    assert blocked.status == "blocked"

    def _ok_hook(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True})

    sent = await dispatch_chatops_notification(
        provider="slack",
        target_kind="sre_run",
        target_id="sre_1",
        title="Test",
        summary="Test",
        webhook_url="https://hooks.slack.acme.example/services/T0/B0/XX",
        signing_secret=secret,
        allowed_hosts=("hooks.slack.acme.example",),
        transport=httpx.MockTransport(_ok_hook),
    )
    assert sent.status == "dispatched"


def test_wave21_control_plane_visual_proof_presence_sse_and_chatops_endpoints() -> None:
    """ASGI TestClient validates Visual Proof, Presence, Worker Logs, SSE stream & ChatOps HITL."""
    app, headers = _make_app_and_headers()
    with TestClient(app) as client:  # type: ignore[arg-type]
        missions = client.get("/api/v1/missions", headers=headers).json()["missions"]
        m_id = missions[0]["mission_id"]
        ms_id = missions[0]["milestones"][1]["milestone_id"]

        # 1. Presence & worker log
        pres = client.post(
            f"/api/v1/missions/{m_id}/presence",
            headers=headers,
            json={"active_milestone_id": ms_id, "cursor_line": 14},
        )
        assert pres.status_code == 200
        assert pres.json()["active_count"] >= 1

        log_res = client.post(
            f"/api/v1/missions/{m_id}/logs",
            headers=headers,
            json={"milestone_id": ms_id, "message": "Playwright smoke passed", "level": "info"},
        )
        assert log_res.status_code == 201

        # 2. Visual Proof capture attaches SHA-256 artifact
        vp = client.post(
            f"/api/v1/missions/{m_id}/milestones/{ms_id}/visual-proof",
            headers=headers,
            json={"route_tested": "/missions", "viewport": "1440x900"},
        )
        assert vp.status_code == 201
        assert vp.json()["visual_proof"]["status"] == "passed"
        assert vp.json()["visual_proof"]["proof_id"].startswith("vpf_")

        # 3. Mission SSE stream yields initial mission.connected frame with presence & logs
        sse = client.get(
            f"/api/v1/missions/{m_id}/stream?max_events=1&timeout_seconds=0.5",
            headers=headers,
        )
        assert sse.status_code == 200
        assert "event: mission.connected" in sse.text
        data_line = [ln for ln in sse.text.splitlines() if ln.startswith("data: ")][0]
        payload = json.loads(data_line.removeprefix("data: "))
        assert payload["mission_id"] == m_id
        assert len(payload["recent_logs"]) >= 2

        # 4. ChatOps notify + slash command decision updates SRE & Retrospective stores
        notify = client.post(
            "/api/v1/fabric/chatops/notify",
            headers=headers,
            json={
                "provider": "slack",
                "target_kind": "sre_run",
                "target_id": "sre_cve_seeded_01",
            },
        )
        assert notify.status_code == 200
        assert notify.json()["receipt"]["status"] == "preview_ready"

        dec = client.post(
            "/api/v1/fabric/chatops/decision",
            headers=headers,
            json={
                "provider": "github",
                "command_text": "/pvs approve sre_cve_seeded_01",
                "actor": "sec-reviewer",
            },
        )
        assert dec.status_code == 200
        assert dec.json()["reviewed_by"] == "chatops:github:sec-reviewer"
        assert dec.json()["record"]["hitl_status"] == "approved"
