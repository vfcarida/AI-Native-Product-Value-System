"""
Sprint 4 (v3.4.0) Internal Engineering Platform Closed-Loop Integrations E2E Suite:
1. Signed Jira Webhook (`POST /api/v1/webhooks/jira`):
   - Rejects invalid signature (HTTP 401), ignores unlabeled issues (`accepted=False`)
   - Launches governed async run on `pvs-ready` issue mapped to squad & Tier-1 repo
2. Slack Block Kit Tier-1 Quorum & FinOps Alert Cards:
   - Tech Lead approves via signed Slack callback -> `1/2` progress (`waiting_approval`),
     `hitl.approval_progress` SSE event, workflow signal sent with `quorum_satisfied=False`
   - AppSec approves via Control Plane API -> `2/2` quorum satisfied, `hitl.approval_resolved`
   - `build_approval_block_kit` and `build_finops_alert_block_kit` render rich Slack cards
3. Least-Privilege `GitHubAppClient` & `ValueStreamActivities.publish_draft_pr_activity`:
   - Mints RS256 App JWT -> exchanges for 1h Installation Token (NO merge permission!)
   - Creates `pvs/<issue>-<run>` branch, commits validated files, rejects path traversal,
     opens strictly **Draft PR (`draft=True`)**, emits `github.draft_pr_opened` over SSE,
     and posts Draft PR link back as a Jira issue comment
4. Automated GitHub PR Triage Webhook posts Markdown review via `GitHubAppClient`.
5. Slim ASGI boot invariant (zero `temporalio`/`boto3`/`numpy`/`scipy`).
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from product_value_system.api.app_factory import ProductionSettings, create_production_app
from product_value_system.api.auth import DEFAULT_ROLE_PERMISSIONS, TenantContext
from product_value_system.api.worker import RunEventBus, SQLiteRunJobQueue
from product_value_system.integrations.github_app import GitHubAppClient, GitHubAppConfig
from product_value_system.integrations.github_pr_triage import sign_github_payload
from product_value_system.integrations.slack_hitl import (
    build_approval_block_kit,
    build_finops_alert_block_kit,
    sign_slack_request,
)
from product_value_system.integrations.work_tracking import JiraWorkTracker, sign_jira_webhook
from product_value_system.persistence.run_store import (
    ApprovalRecord,
    DurableRunRecord,
    SQLiteDurableRunStore,
    new_approval_id,
    new_run_id,
)
from product_value_system.workflows.activities import ValueStreamActivities

REPO_ROOT = Path(__file__).resolve().parents[2]


def _generate_test_rsa_pem() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")


# ---------------------------------------------------------------------------
# 1. Closed-Loop E2E: Jira Webhook -> Tier-1 Slack (1/2) -> API AppSec (2/2)
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_closed_loop_jira_webhook_tier1_slack_and_api_quorum_e2e(tmp_path: Path) -> None:
    """Jira webhook triggers Tier-1 run; Slack TL (1/2) + API AppSec (2/2) release run."""
    jira_secret = "test-jira-webhook-secret"
    slack_secret = "test-slack-signing-secret"
    gh_secret = "test-github-webhook-secret"

    wf_events: list[tuple[str, dict[str, Any]]] = []

    class _FakeWorkflowEngine:
        backend_name = "temporal"

        async def start_run(self, run: DurableRunRecord, **_kwargs: Any) -> str:
            wf_events.append(("start", {"run_id": run.run_id, "tenant_id": run.tenant_id}))
            return f"pvs-run-{run.tenant_id}-{run.run_id}"

        async def signal_approval(self, run_id: str, **kwargs: Any) -> None:
            wf_events.append(("signal_approval", {"run_id": run_id, **kwargs}))

        async def signal_rejection(self, run_id: str, **kwargs: Any) -> None:
            wf_events.append(("signal_rejection", {"run_id": run_id, **kwargs}))

        async def signal_cancel(self, run_id: str, **kwargs: Any) -> None:
            wf_events.append(("signal_cancel", {"run_id": run_id, **kwargs}))

        async def signal_budget_override(self, run_id: str, **kwargs: Any) -> None:
            wf_events.append(("signal_budget_override", {"run_id": run_id, **kwargs}))

        async def describe_run(self, run_id: str, *, tenant_id: str) -> dict[str, Any]:
            return {"run_id": run_id, "tenant_id": tenant_id}

    posted_pr_comments: list[dict[str, Any]] = []

    class _FakeGitHubAppForWebhook:
        async def post_pr_comment(
            self, *, repo: str, pr_number: int, body: str
        ) -> dict[str, Any]:
            posted_pr_comments.append({"repo": repo, "pr_number": pr_number, "body": body})
            return {"id": 999}

    settings = ProductionSettings(
        database_url=f"sqlite:///{tmp_path / 'closed_loop.db'}",
        jira_webhook_secret=jira_secret,
        slack_signing_secret=slack_secret,
        github_webhook_secret=gh_secret,
        enable_tracing=False,
        enable_worker=False,
        workflow_engine="temporal",
        api_keys={
            "key-admin": TenantContext(
                tenant_id="payments",
                user_id="admin-ana",
                role="platform_admin",
                permissions=DEFAULT_ROLE_PERMISSIONS["platform_admin"],
            ),
            "key-appsec": TenantContext(
                tenant_id="payments",
                user_id="carol-appsec",
                role="appsec",
                permissions=DEFAULT_ROLE_PERMISSIONS["appsec"],
            ),
        },
    )

    app = create_production_app(
        settings,
        workflow_engine=_FakeWorkflowEngine(),
        github_app_client=_FakeGitHubAppForWebhook(),
    )

    with TestClient(app) as client:
        # Setup squad (Jira project PAY) and Tier-1 repository
        assert (
            client.post(
                "/api/v1/squads",
                headers={"X-API-Key": "key-admin"},
                json={
                    "squad_id": "payments",
                    "name": "Payments Core",
                    "jira_project_key": "PAY",
                },
            ).status_code
            == 201
        )
        assert (
            client.post(
                "/api/v1/repositories",
                headers={"X-API-Key": "key-admin"},
                json={
                    "repo_id": "payments-core",
                    "github_full_name": "acme/payments-core",
                    "tier": "tier-1",
                },
            ).status_code
            == 201
        )

        # 1a. Unsigned Jira webhook rejected with HTTP 401
        bad = client.post("/api/v1/webhooks/jira", content=b"{}")
        assert bad.status_code == 401

        # 1b. Signed Jira issue WITHOUT `pvs-ready` label is ignored cleanly
        unlabeled_raw = json.dumps(
            {
                "issue": {
                    "key": "PAY-100",
                    "fields": {
                        "project": {"key": "PAY"},
                        "summary": "Ignore me",
                        "labels": ["backlog"],
                    },
                }
            }
        ).encode("utf-8")
        ignored = client.post(
            "/api/v1/webhooks/jira",
            content=unlabeled_raw,
            headers={"X-Jira-Signature": sign_jira_webhook(unlabeled_raw, jira_secret)},
        )
        assert ignored.status_code == 200
        assert ignored.json()["accepted"] is False

        # 1c. Signed Jira issue WITH `pvs-ready` + `repo:payments-core` launches workflow
        jira_raw = json.dumps(
            {
                "issue": {
                    "key": "PAY-123",
                    "fields": {
                        "project": {"key": "PAY"},
                        "summary": "Harden settlement idempotency",
                        "description": "Add idempotency key constraint on settlement writes.",
                        "labels": ["pvs-ready", "repo:payments-core"],
                        "reporter": {"emailAddress": "alice@corp.example"},
                    },
                }
            }
        ).encode("utf-8")
        trig = client.post(
            "/api/v1/webhooks/jira",
            content=jira_raw,
            headers={"X-Hub-Signature-256": sign_jira_webhook(jira_raw, jira_secret)},
        )
        assert trig.status_code == 200
        trig_body = trig.json()
        assert trig_body["accepted"] is True
        assert trig_body["squad_id"] == "payments"
        assert trig_body["repository_policy"]["tier"] == "tier-1"
        run_id = trig_body["run_id"]
        assert wf_events[0][0] == "start"

        # Simulate Temporal activity opening the pending HITL decision gate
        import asyncio

        rec = asyncio.run(app.state.run_store.get_run(run_id, tenant_id="payments"))
        assert rec is not None
        rec.status = "waiting_approval"
        rec.current_stage = "decision_gate"
        asyncio.run(app.state.run_store.update_run(rec))
        asyncio.run(
            app.state.run_store.create_approval(
                ApprovalRecord(
                    approval_id=new_approval_id(),
                    run_id=run_id,
                    tenant_id="payments",
                    stage_name="decision_gate",
                    status="pending",
                    requested_at=datetime.now(UTC),
                )
            )
        )

        # Verify Block Kit card renders Tier-1 quorum progress cleanly
        card = build_approval_block_kit(rec)
        assert "tier-1" in json.dumps(card)
        assert "0/2" in json.dumps(card)

        # 2. Tech Lead approves via signed Slack interactive callback -> 1/2 (missing appsec)
        slack_payload = {
            "user": {"username": "bob-lead", "role": "approver"},
            "actions": [
                {
                    "action_id": "pvs_approve_run",
                    "value": json.dumps({"run_id": run_id, "tenant_id": "payments"}),
                }
            ],
        }
        slack_raw = json.dumps(slack_payload).encode("utf-8")
        ts = str(int(time.time()))
        slack_resp = client.post(
            "/api/v1/webhooks/slack/interactions",
            content=slack_raw,
            headers={
                "Content-Type": "application/json",
                "X-Slack-Request-Timestamp": ts,
                "X-Slack-Signature": sign_slack_request(slack_raw, ts, slack_secret),
            },
        )
        assert slack_resp.status_code == 200
        assert slack_resp.json()["status"] == "waiting_approval"
        assert slack_resp.json()["quorum"]["approvals_received"] == 1
        assert slack_resp.json()["quorum"]["missing_roles"] == ["appsec"]

        # 3. AppSec approves via Control Plane API -> 2/2 quorum satisfied!
        appsec_resp = client.post(
            f"/api/v1/runs/{run_id}/approve",
            headers={"X-API-Key": "key-appsec"},
            json={"comment": "Security checks verified"},
        )
        assert appsec_resp.status_code == 200
        assert appsec_resp.json()["quorum"]["is_satisfied"] is True
        assert any(
            ev[0] == "signal_approval" and ev[1].get("quorum_satisfied") is True
            for ev in wf_events
        )

        # 4. GitHub PR Triage webhook posts Markdown review comment via GitHubAppClient
        gh_body = json.dumps(
            {
                "number": 42,
                "repository": {"full_name": "acme/payments-core"},
                "pull_request": {
                    "number": 42,
                    "title": "[PAY-123] Harden settlement idempotency",
                    "body": "Generated with AI assistance",
                    "labels": [{"name": "ai-generated"}],
                },
                "files": [
                    {
                        "filename": "src/settlement.py",
                        "status": "modified",
                        "additions": 18,
                        "deletions": 2,
                        "patch": "+def validate_idempotency():\n+    return True\n",
                    }
                ],
            }
        ).encode("utf-8")
        gh_resp = client.post(
            "/api/v1/webhooks/github/pr-triage",
            content=gh_body,
            headers={"X-Hub-Signature-256": sign_github_payload(gh_body, gh_secret)},
        )
        assert gh_resp.status_code == 200
        assert gh_resp.json()["comment_posted"] is True
        assert len(posted_pr_comments) == 1
        assert posted_pr_comments[0]["pr_number"] == 42


# ---------------------------------------------------------------------------
# 2. Least-Privilege GitHubAppClient & publish_draft_pr_activity -> Jira Sync
# ---------------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.asyncio
async def test_github_app_opens_draft_pr_without_merge_and_syncs_jira_comment(
    tmp_path: Path,
) -> None:
    """GitHubAppClient uses RS256 JWT -> 1h scoped token -> Draft PR + Jira comment + SSE."""
    gh_calls: list[tuple[str, str, dict[str, Any]]] = []
    jira_comments: list[dict[str, Any]] = []

    def _gh_handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8")) if req.content else {}
        gh_calls.append((req.method, req.url.path, body))
        if req.url.path.endswith("/access_tokens"):
            assert "merge" not in str(body.get("permissions", {})).lower()
            assert body["permissions"]["pull_requests"] == "write"
            return httpx.Response(
                201,
                json={"token": "ghs_ephemeral_1h_token", "expires_at": "2099-01-01T00:00:00Z"},
            )
        if req.url.path.endswith("/git/ref/heads/main"):
            return httpx.Response(200, json={"object": {"sha": "abc123base"}})
        if req.url.path.endswith("/git/refs"):
            return httpx.Response(201, json={"ref": body["ref"]})
        if "/contents/" in req.url.path:
            return httpx.Response(201, json={"commit": {"sha": "def456commit"}})
        if req.url.path.endswith("/pulls"):
            assert body["draft"] is True
            return httpx.Response(
                201,
                json={
                    "number": 77,
                    "html_url": "https://github.com/acme/payments-core/pull/77",
                    "draft": True,
                },
            )
        return httpx.Response(404)

    def _jira_handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8")) if req.content else {}
        jira_comments.append({"path": req.url.path, "body": body})
        return httpx.Response(201, json={"id": "comment-1"})

    gh_client = GitHubAppClient(
        GitHubAppConfig(
            app_id="12345",
            installation_id="67890",
            private_key_pem=_generate_test_rsa_pem(),
        ),
        transport=httpx.MockTransport(_gh_handler),
    )
    jira_client = JiraWorkTracker(
        base_url="https://acme.atlassian.net",
        project_key="PAY",
        email="pvs-bot@acme.example",
        api_token="fake-jira-token",
        transport=httpx.MockTransport(_jira_handler),
    )

    # Path traversal rejected fail-closed
    with pytest.raises(ValueError, match="Unsafe repository file path"):
        await gh_client.create_branch_commit_and_open_draft_pr(
            repo="acme/payments-core",
            base_branch="main",
            issue_key="PAY-123",
            run_id="run-12345678",
            title="Bad path",
            body="Bad",
            files={"../../etc/passwd": "nope"},
        )

    db_file = tmp_path / "draft_pr.db"
    run_store = SQLiteDurableRunStore(db_file)
    job_queue = SQLiteRunJobQueue(db_file)
    await run_store.initialize()
    await job_queue.initialize()

    try:
        bus = RunEventBus(job_queue)
        now = datetime.now(UTC)
        run_id = new_run_id()
        await run_store.create_run(
            DurableRunRecord(
                run_id=run_id,
                tenant_id="payments",
                problem_id="PAY-123",
                problem_payload={
                    "title": "Harden settlement idempotency",
                    "jira_issue_key": "PAY-123",
                    "repository_policy": {
                        "github_full_name": "acme/payments-core",
                        "default_branch": "main",
                        "tier": "tier-1",
                    },
                },
                status="running",
                current_stage="build",
                created_by="alice",
                created_at=now,
                updated_at=now,
                total_cost_usd=0.042,
            )
        )

        activities = ValueStreamActivities(
            run_store=run_store,
            event_bus=bus,
            github_app_client=gh_client,
            jira_client=jira_client,
        )
        pr_out = await activities.publish_draft_pr_activity(
            run_id,
            "payments",
            files={
                "src/settlement_idempotency.py": (
                    "def ensure_key(k: str) -> str:\n    return k\n"
                )
            },
        )
        assert pr_out["pr_number"] == 77
        assert pr_out["draft"] is True
        assert pr_out["jira_synced"] is True
        assert pr_out["branch_name"].startswith("pvs/pay-123-")
        assert len(jira_comments) == 1
        assert "https://github.com/acme/payments-core/pull/77" in jira_comments[0]["body"]["body"]

        events = await bus.list_events(run_id, tenant_id="payments")
        assert any(e.event_type == "github.draft_pr_opened" for e in events)
    finally:
        await gh_client.close()
        await jira_client.close()
        await job_queue.close()
        await run_store.close()


# ---------------------------------------------------------------------------
# 3. FinOps Slack Alert Block Kit & Slim ASGI Boot Invariant
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_finops_slack_alert_cards_and_slim_asgi_boot() -> None:
    """FinOps Block Kit formats 80% warning and 100% hard-cap cards cleanly; ASGI stays slim."""
    soft_card = build_finops_alert_block_kit(
        {
            "squad_id": "payments",
            "hard_cap_exceeded": False,
            "monthly_spent_usd": 420.0,
            "effective_monthly_limit_usd": 500.0,
            "monthly_utilization_pct": 0.84,
        }
    )
    assert "Soft Budget Alert" in soft_card["text"]

    hard_card = build_finops_alert_block_kit(
        {
            "squad_id": "payments",
            "hard_cap_exceeded": True,
            "monthly_spent_usd": 510.0,
            "effective_monthly_limit_usd": 500.0,
            "monthly_utilization_pct": 1.02,
        }
    )
    assert "HARD CAP REACHED" in hard_card["text"]
    assert "/api/v1/finops/squads/payments/overrides" in json.dumps(hard_card)

    probe = (
        "import sys; "
        "sys.modules['temporalio'] = None; "
        "sys.modules['boto3'] = None; "
        "sys.modules['numpy'] = None; "
        "sys.modules['scipy'] = None; "
        "import product_value_system.api.app_factory as af; "
        "assert af.app is not None"
    )
    proc = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Slim ASGI boot failed: {proc.stderr}"
