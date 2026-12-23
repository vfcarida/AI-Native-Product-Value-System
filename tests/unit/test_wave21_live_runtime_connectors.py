"""Wave 20 (v6.1.0) Live Execution Runtime & Real External Connectors test suite:
- LiveWorktreeHarnessRunner: real ephemeral ``git worktree`` + subprocess diff + AST Guard
- LiveSREConnector: HITL-gated GitHub Draft PR + HMAC-signed Flagger Rollback + SSRF block
- LiveRuleWriter: idempotent AGENTS.md / .pvs/review-rules.yaml (append & prune) / tile.json
- ShadowReplayMiddleware & invoke_live_shadow_probe: live ASGI split replay + PII redaction
- Control Plane APIs: /sre/runs/{id}/dispatch, /shadow/replay-live, workspace_apply diff
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from product_value_system.api.app_factory import ProductionSettings, create_production_app
from product_value_system.api.auth import DEFAULT_ROLE_PERMISSIONS, TenantContext
from product_value_system.fabric.harness_federation import (
    FederatedExecRequest,
    FederatedHarnessExecutor,
)
from product_value_system.fabric.live_connectors import (
    LiveRuleWriter,
    LiveSREConnector,
)
from product_value_system.fabric.retrospective_engine import (
    RuleProposalRecord,
    apply_proposal_decision,
)
from product_value_system.fabric.shadow_middleware import (
    ShadowReplayMiddleware,
    invoke_live_shadow_probe,
    redact_shadow_payload,
)
from product_value_system.fabric.shadow_verifier import SQLiteShadowParityStore
from product_value_system.fabric.sre_agent import (
    AutonomousSREAgent,
    CVEAdvisoryInput,
    SLOIncidentInput,
    resolve_sre_hitl,
)


def _init_temp_git_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "demo_repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.email", "pvs-bot@example.com"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "PVS Bot"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    (repo / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n", "utf-8")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_app.py").write_text(
        "from app import add\n\ndef test_add() -> None:\n    assert add(2, 3) == 5\n",
        "utf-8",
    )
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "init", "--no-gpg-sign"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    return repo


@pytest.mark.asyncio
async def test_live_worktree_harness_runner_captures_diff_and_enforces_ast_guards(
    tmp_path: Path,
) -> None:
    """Real git worktree executes subprocess, captures diff, validates guards, and cleans up."""
    repo = _init_temp_git_repo(tmp_path)
    executor = FederatedHarnessExecutor()

    # 1. Clean production edit passes VerificationGuardSuite
    clean_cmd = (
        sys.executable,
        "-c",
        "from pathlib import Path; "
        "p = Path('app.py'); "
        "p.write_text(p.read_text() + 'def mul(a: int, b: int) -> int:\\n    return a * b\\n')",
    )
    ok_res = await executor.execute(
        FederatedExecRequest(
            harness_id="claude-code",
            task="Add pure multiplication helper",
            budget_usd=1.0,
            environment="local_worktree",
            dry_run=False,
            live_command=clean_cmd,
        ),
        repo_root=repo,
    )
    assert ok_res.exit_code == 0
    assert ok_res.status == "completed"
    assert ok_res.verification_passed is True
    assert ok_res.live_worktree_output is not None
    assert "app.py" in ok_res.live_worktree_output["changed_files"]
    assert ok_res.live_worktree_output["worktree_cleaned"] is True
    # Main working tree remained 100% untouched!
    assert "mul" not in (repo / "app.py").read_text(encoding="utf-8")

    # 2. Subprocess weakening a test assertion is caught and blocked by AST Guard
    bad_cmd = (
        sys.executable,
        "-c",
        "from pathlib import Path; "
        "Path('tests/test_app.py').write_text("
        "'def test_add() -> None:\\n    assert True\\n')",
    )
    blocked_res = await executor.execute(
        FederatedExecRequest(
            harness_id="codex",
            task="Make tests pass",
            budget_usd=1.0,
            dry_run=False,
            live_command=bad_cmd,
        ),
        repo_root=repo,
    )
    assert blocked_res.exit_code == 2
    assert blocked_res.status == "blocked_guard"
    assert blocked_res.verification_passed is False


@pytest.mark.asyncio
async def test_live_sre_connector_enforces_hitl_ssrf_and_dispatches_draft_pr_and_flagger() -> None:
    """LiveSREConnector requires HITL approval, blocks SSRF, and signs Flagger webhooks."""
    agent = AutonomousSREAgent()
    connector = LiveSREConnector()
    cve_run = agent.remediate_cve(
        CVEAdvisoryInput(
            cve_id="CVE-2026-88001",
            package_name="urllib3",
            installed_version="2.2.0",
            fixed_version="2.2.5",
            severity="critical",
            service_name="edge-api",
        ),
        tenant_id="t-w20",
    )

    # 1. Unapproved run is strictly blocked
    blocked = await connector.dispatch_github_draft_pr(
        cve_run, repo="acme/platform", token="ghp_test_token_000"
    )
    assert blocked.status == "blocked"

    # 2. Approve HITL -> dispatch real Draft PR payload via MockTransport
    resolve_sre_hitl(cve_run, decision="approve", actor="sec-lead")
    captured_pr: dict[str, Any] = {}

    def _gh_handler(request: httpx.Request) -> httpx.Response:
        captured_pr["url"] = str(request.url)
        captured_pr["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            201, json={"number": 412, "html_url": "https://github.com/acme/platform/pull/412"}
        )

    pr_receipt = await connector.dispatch_github_draft_pr(
        cve_run,
        repo="acme/platform",
        token="ghp_test_token_000",
        transport=httpx.MockTransport(_gh_handler),
    )
    assert pr_receipt.status == "dispatched"
    assert pr_receipt.external_ref == "PR #412"
    assert captured_pr["body"]["draft"] is True

    # 3. SLO Flagger rollback: blocks metadata SSRF, signs allowed host with HMAC-SHA256
    slo_run = agent.investigate_slo_incident(
        SLOIncidentInput(
            incident_id="INC-2026-404",
            service_name="checkout-api",
            alert_name="CheckoutBurn",
            error_rate_pct=6.1,
            p99_latency_ms=2200.0,
            burn_rate=9.0,
        ),
        tenant_id="t-w20",
    )
    resolve_sre_hitl(slo_run, decision="approve", actor="sre-lead")

    ssrf_receipt = await connector.dispatch_flagger_canary_rollback(
        slo_run, webhook_url="http://169.254.169.254/latest/meta-data/"
    )
    assert ssrf_receipt.status == "blocked"

    captured_flagger: dict[str, Any] = {}

    def _flagger_handler(request: httpx.Request) -> httpx.Response:
        captured_flagger["sig"] = request.headers.get("x-pvs-signature-256", "")
        captured_flagger["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json={"accepted": True})

    flagger_receipt = await connector.dispatch_flagger_canary_rollback(
        slo_run,
        webhook_url="https://flagger.internal.acme.example/rollback",
        signing_secret="flagger-hmac-secret",
        allowed_hosts=("flagger.internal.acme.example",),
        transport=httpx.MockTransport(_flagger_handler),
    )
    assert flagger_receipt.status == "dispatched"
    assert captured_flagger["sig"].startswith("sha256=")
    assert captured_flagger["body"]["spec"]["analysis"]["maxWeight"] == 0


def test_live_rule_writer_applies_idempotently_prunes_and_blocks_traversal(
    tmp_path: Path,
) -> None:
    """LiveRuleWriter handles AGENTS.md, review-rules append/prune, tiles, and traversal guard."""
    writer = LiveRuleWriter()
    (tmp_path / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
    (tmp_path / ".pvs").mkdir()
    (tmp_path / ".pvs" / "review-rules.yaml").write_text(
        "rules:\n"
        "- rule_id: legacy.noisy\n"
        "  severity: low\n"
        "- rule_id: keep.important\n"
        "  severity: high\n",
        encoding="utf-8",
    )

    # 1. Append AGENTS.md rule idempotently
    agents_prop = RuleProposalRecord(
        proposal_id="ret_live_01",
        tenant_id="t-w20",
        kind="agents_md_rule",
        target_file="AGENTS.md",
        title="Preserve UTF-8 parity",
        rationale="Shadow cluster",
        rule_content="- Always use ensure_ascii=False in API codecs.",
    )
    apply_proposal_decision(agents_prop, decision="approve", actor="lead")
    res1 = writer.apply_proposal(agents_prop, repo_root=tmp_path, dry_run=False)
    assert res1.applied is True
    assert "<!-- pvs-rule: ret_live_01 -->" in (tmp_path / "AGENTS.md").read_text("utf-8")
    res2 = writer.apply_proposal(agents_prop, repo_root=tmp_path, dry_run=False)
    assert res2.changed is False

    # 2. Prune noisy YAML rule
    prune_prop = RuleProposalRecord(
        proposal_id="ret_prune_01",
        tenant_id="t-w20",
        kind="prune_rule",
        target_file=".pvs/review-rules.yaml",
        title="Prune legacy.noisy",
        rationale="70% downvotes",
        rule_content="# REMOVE rule_id: legacy.noisy",
        source_signals=[{"rule_id": "legacy.noisy"}],
    )
    apply_proposal_decision(prune_prop, decision="approve", actor="lead")
    prune_res = writer.apply_proposal(prune_prop, repo_root=tmp_path, dry_run=False)
    assert prune_res.applied is True
    yaml_after = (tmp_path / ".pvs" / "review-rules.yaml").read_text("utf-8")
    assert "legacy.noisy" not in yaml_after
    assert "keep.important" in yaml_after

    # 3. Path traversal is strictly blocked
    evil_prop = RuleProposalRecord(
        proposal_id="ret_evil",
        tenant_id="t-w20",
        kind="agents_md_rule",
        target_file="../outside.md",
        title="Escape",
        rationale="Bad",
        rule_content="bad",
    )
    apply_proposal_decision(evil_prop, decision="approve", actor="lead")
    with pytest.raises(ValueError, match="Path traversal|outside allowed"):
        writer.apply_proposal(evil_prop, repo_root=tmp_path, dry_run=True)


@pytest.mark.asyncio
async def test_shadow_replay_middleware_and_live_probe_redact_pii_and_guard_mutations(
    tmp_path: Path,
) -> None:
    """ASGI ShadowReplayMiddleware replays GET safely, scrubs PII, and flags unsafe POSTs."""
    scrubbed = redact_shadow_payload(
        {"authorization": "Bearer abc.123", "email": "ceo@corp.com", "note": "Ping ops@corp.com"}
    )
    assert scrubbed["authorization"] == "[REDACTED]"
    assert scrubbed["email"] == "[REDACTED]"
    assert "[REDACTED_EMAIL]" in scrubbed["note"]

    # Live ASGI middleware test
    store = SQLiteShadowParityStore(tmp_path / "shadow_live.db")
    await store.initialize()

    app = FastAPI()

    @app.get("/v1/ping")
    async def ping() -> dict[str, str]:
        return {"status": "ok", "email": "user@corp.com"}

    @app.post("/v1/charge")
    async def charge() -> dict[str, str]:
        return {"charged": "yes"}

    candidate_calls: list[str] = []

    async def fake_candidate(method: str, path: str, _meta: dict[str, Any]) -> tuple[int, Any]:
        candidate_calls.append(f"{method} {path}")
        return 200, {"status": "ok", "email": "user@corp.com"}

    app.add_middleware(
        ShadowReplayMiddleware,
        candidate_fn=fake_candidate,
        shadow_store=store,
        route_prefixes=("/v1/",),
    )

    with TestClient(app) as client:
        r_get = client.get("/v1/ping", headers={"X-Tenant-Id": "t-live"})
        assert r_get.status_code == 200
        r_post = client.post("/v1/charge", headers={"X-Tenant-Id": "t-live"})
        assert r_post.status_code == 200

    assert candidate_calls == ["GET /v1/ping"]  # POST mutation NEVER replayed!
    runs = await store.list_runs(tenant_id="t-live")
    assert len(runs) == 2
    decisions = {r["cutover_decision"] for r in runs}
    assert "allow_canary_cutover" in decisions
    assert "block_unsafe_side_effects" in decisions
    await store.close()

    # Live HTTP probe with MockTransport
    def _cand_http(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "ok"})

    probe = await invoke_live_shadow_probe(
        service_name="billing-api",
        endpoint="/v1/status",
        primary_payload={"status_code": 200, "body": {"status": "ok"}},
        candidate_url="https://canary.acme.example/v1/status",
        allowed_hosts=("canary.acme.example",),
        transport=httpx.MockTransport(_cand_http),
    )
    assert probe.parity_pct == 100.0
    assert probe.cutover_decision == "allow_canary_cutover"


def test_wave20_control_plane_live_connector_endpoints() -> None:
    """ASGI TestClient verifies Wave 20 dispatch, workspace diff preview, and live shadow probe."""
    api_key = "w20-test-key"
    settings = ProductionSettings(
        database_url=":memory:",
        enable_tracing=False,
        enable_worker=False,
        allow_anonymous_dev=False,
        api_keys={
            api_key: TenantContext(
                tenant_id="tenant-w20",
                user_id="w20-admin",
                role="platform_admin",
                permissions=DEFAULT_ROLE_PERMISSIONS["platform_admin"],
            )
        },
    )
    app = create_production_app(settings)
    headers = {"X-API-Key": api_key}

    with TestClient(app) as client:
        # 1. Retrospective approval with apply_to_workspace dry-run returns unified diff
        dec = client.post(
            "/api/v1/fabric/retrospectives/ret_unicode_parity_01/decide",
            headers=headers,
            json={
                "decision": "approve",
                "promote_to_registry": True,
                "apply_to_workspace": True,
                "apply_dry_run": True,
            },
        )
        assert dec.status_code == 200
        ws = dec.json()["workspace_apply"]
        assert ws["dry_run"] is True
        assert ws["target_path"] == "AGENTS.md"
        assert "ret_unicode_parity_01" in ws["unified_diff"]

        # 2. SRE dispatch blocked before HITL, succeeds after HITL
        pre = client.post(
            "/api/v1/fabric/sre/runs/sre_slo_seeded_02/dispatch",
            headers=headers,
            json={"connector": "auto"},
        )
        assert pre.status_code == 200
        assert pre.json()["receipt"]["status"] == "blocked"

        hitl = client.post(
            "/api/v1/fabric/sre/runs/sre_slo_seeded_02/hitl",
            headers=headers,
            json={"decision": "approve"},
        )
        assert hitl.status_code == 200

        post = client.post(
            "/api/v1/fabric/sre/runs/sre_slo_seeded_02/dispatch",
            headers=headers,
            json={"connector": "auto"},
        )
        assert post.status_code == 200
        assert post.json()["receipt"]["connector"] == "flagger_canary_rollback"
        assert post.json()["receipt"]["status"] == "manifest_ready"

        # 3. Live Shadow Replay Probe persists zero-PII run
        probe = client.post(
            "/api/v1/fabric/shadow/replay-live",
            headers=headers,
            json={
                "service_name": "control-plane-api",
                "endpoint": "/api/v1/health",
                "primary_payload": {"status": "ok", "email": "secret@corp.com"},
                "candidate_payload": {"status": "ok", "email": "secret@corp.com"},
                "side_effects_isolated": True,
            },
        )
        assert probe.status_code == 200
        assert probe.json()["parity_pct"] == 100.0
        assert probe.json()["privacy_safe"] is True
