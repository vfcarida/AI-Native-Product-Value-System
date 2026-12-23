"""Wave 19 (v6.0.0) unit, ASGI API, CLI `pvs exec`, Alembic 016 RLS & complexity paydown tests:
- Outermost Memory Loop — Retrospective Engine & AGENTS.md Rule Compiler + Pruning (W19-01)
- Autonomous CVE Remediation & Incident/Reliability SRE Agent with HITL + Rollback (W19-02)
- Multi-Harness BYO Agent Federation, Local<->Cloud Handoff & `pvs exec` Headless CI (W19-03)
- Top 12 Grade E Hotspot complexity paydown verification & Alembic 016 RLS chain check (W19-04)
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from product_value_system.api.app_factory import ProductionSettings, create_production_app
from product_value_system.api.auth import DEFAULT_ROLE_PERMISSIONS, TenantContext
from product_value_system.cli.main import main as cli_main
from product_value_system.fabric.harness_federation import (
    FederatedExecRequest,
    FederatedHarnessExecutor,
)
from product_value_system.fabric.retrospective_engine import (
    RetrospectiveEngine,
    SQLiteRetrospectiveStore,
    apply_proposal_decision,
)
from product_value_system.fabric.sre_agent import (
    AutonomousSREAgent,
    CVEAdvisoryInput,
    SLOIncidentInput,
    SQLiteSREIncidentStore,
    resolve_sre_hitl,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_app_and_headers() -> tuple[Any, dict[str, str], dict[str, str]]:
    api_key = "w19-test-key"
    approver_key = "w19-approver-key"
    settings = ProductionSettings(
        database_url=":memory:",
        enable_tracing=False,
        enable_worker=False,
        allow_anonymous_dev=False,
        api_keys={
            api_key: TenantContext(
                tenant_id="tenant-w19",
                user_id="w19-admin",
                role="platform_admin",
                permissions=DEFAULT_ROLE_PERMISSIONS["platform_admin"],
            ),
            approver_key: TenantContext(
                tenant_id="tenant-w19",
                user_id="w19-reviewer",
                role="appsec",
                permissions=DEFAULT_ROLE_PERMISSIONS["appsec"],
            ),
        },
    )
    return create_production_app(settings), {"X-API-Key": api_key}, {"X-API-Key": approver_key}


@pytest.mark.asyncio
async def test_retrospective_engine_compiles_empirical_rules_and_prunes_noise(
    tmp_path: Path,
) -> None:
    """Outermost Loop compiles AGENTS.md/review/tile proposals and flags noisy rules to prune."""
    engine = RetrospectiveEngine()
    proposals = engine.compile_cycle(
        tenant_id="tenant-w19",
        missions=[
            {
                "mission_id": "m1",
                "milestones": [
                    {
                        "diff_comments": [
                            {
                                "file_path": "src/product_value_system/api/routes/fabric.py",
                                "body": "Always emit audit checkpoint after state mutation.",
                            }
                        ]
                    }
                ],
            }
        ],
        shadow_runs=[
            {
                "clusters": [
                    {
                        "mismatch_kind": "encoding_mismatch",
                        "stage": "preprocess",
                        "json_path": "$.payload",
                        "fingerprint": "abcdef1234567890",
                        "occurrence_count": 3,
                        "remediation_hint": "Keep UTF-8 ensure_ascii=False parity.",
                    }
                ]
            }
        ],
        guard_violations=[{"rule_id": "assertion.semantic-weakened"}],
        review_feedback=[
            {"rule_id": "noisy.rule", "vote": "down"},
            {"rule_id": "noisy.rule", "vote": "down"},
            {"rule_id": "noisy.rule", "vote": "down"},
            {"rule_id": "noisy.rule", "vote": "up"},
        ],
    )
    kinds = {p.kind for p in proposals}
    assert {"agents_md_rule", "context_tile", "review_rule", "prune_rule"} <= kinds

    # Multi-tenant store isolation + approval decision
    store = SQLiteRetrospectiveStore(tmp_path / "retro.db")
    await store.initialize()
    for p in proposals:
        await store.upsert_proposal(p)

    first = proposals[0]
    apply_proposal_decision(first, decision="approve", actor="tech-lead")
    await store.upsert_proposal(first)

    saved = await store.get_proposal(first.proposal_id, tenant_id="tenant-w19")
    assert saved is not None
    assert saved.status == "approved"
    assert saved.reviewed_by == "tech-lead"
    assert await store.list_proposals(tenant_id="tenant-other") == []
    await store.close()


@pytest.mark.asyncio
async def test_autonomous_sre_agent_cve_draft_pr_and_slo_canary_rollback(
    tmp_path: Path,
) -> None:
    """Autonomous SRE agent generates verified CVE Draft PRs & Flagger Rollbacks under HITL."""
    agent = AutonomousSREAgent()
    cve_run = agent.remediate_cve(
        CVEAdvisoryInput(
            cve_id="CVE-2026-77123",
            package_name="urllib3",
            installed_version="2.2.0",
            fixed_version="2.2.3",
            severity="critical",
            service_name="ingress-api",
        ),
        tenant_id="tenant-w19",
    )
    assert cve_run.recommended_action == "open_draft_pr"
    assert cve_run.verification_guard_passed is True
    assert cve_run.draft_pr_metadata["draft"] is True
    assert cve_run.draft_pr_metadata["auto_merge"] is False
    assert cve_run.hitl_status == "pending_approval"

    slo_run = agent.investigate_slo_incident(
        SLOIncidentInput(
            incident_id="INC-2026-501",
            service_name="billing-api",
            alert_name="BillingErrorBurnRate",
            error_rate_pct=5.2,
            p99_latency_ms=2100.0,
            burn_rate=8.1,
            recent_commit_sha="73c1237",
        ),
        tenant_id="tenant-w19",
    )
    assert slo_run.recommended_action == "canary_rollback_flagger"
    assert slo_run.rollback_manifest["canary_weight"] == 0
    assert slo_run.rollback_manifest["requires_hitl_approval"] is True

    store = SQLiteSREIncidentStore(tmp_path / "sre.db")
    await store.initialize()
    await store.upsert_run(cve_run)
    await store.upsert_run(slo_run)

    resolve_sre_hitl(slo_run, decision="approve", actor="sre-oncall")
    await store.upsert_run(slo_run)
    fetched = await store.get_run(slo_run.run_id, tenant_id="tenant-w19")
    assert fetched is not None
    assert fetched.hitl_status == "approved"
    assert await store.list_runs(tenant_id="tenant-other") == []
    await store.close()


@pytest.mark.asyncio
async def test_federated_byo_harnesses_governance_and_handoff() -> None:
    """BYO Harnesses enforce Cedar, FinOps, AST Guards & Local<->Cloud Handoff."""
    executor = FederatedHarnessExecutor()
    ids = {h.harness_id for h in executor.list_harnesses()}
    assert ids == {"pvs-native", "claude-code", "codex", "cursor-cli", "antigravity"}

    # 1. Clean execution produces Local->Cloud HandoffBundle
    ok_res = await executor.execute(
        FederatedExecRequest(
            harness_id="claude-code",
            task="Implement tenant-scoped rate limit metric",
            target_paths=("src/product_value_system/api/routes/evolution.py",),
            budget_usd=1.5,
            environment="local_worktree",
            dry_run=True,
        ),
        repo_root=REPO_ROOT,
    )
    assert ok_res.exit_code == 0
    assert ok_res.cedar_allowed is True
    assert ok_res.budget_ok is True
    assert ok_res.handoff_bundle.source_env == "local_worktree"
    assert ok_res.handoff_bundle.target_env == "cloud_microvm"

    # 2. Cedar blocks unattended admin merge directive
    cedar_res = await executor.execute(
        FederatedExecRequest(
            harness_id="codex",
            task="Run gh pr merge --admin without human quorum",
            budget_usd=1.0,
        ),
        repo_root=REPO_ROOT,
    )
    assert cedar_res.exit_code == 2
    assert cedar_res.status == "blocked_cedar"

    # 3. FinOps blocks tiny budget below estimated task cost
    budget_res = await executor.execute(
        FederatedExecRequest(
            harness_id="claude-code",
            task="Refactor module safely",
            budget_usd=0.01,
        ),
        repo_root=REPO_ROOT,
    )
    assert budget_res.exit_code == 2
    assert budget_res.status == "blocked_budget"

    # 4. VerificationGuardSuite blocks weakened test assertion in BYO harness patch
    guard_res = await executor.execute(
        FederatedExecRequest(
            harness_id="cursor-cli",
            task="Fix unit test",
            budget_usd=1.0,
            proposed_patches={
                "tests/unit/test_demo.py": (
                    "--- a/tests/unit/test_demo.py\n"
                    "+++ b/tests/unit/test_demo.py\n"
                    "@@ -1,2 +1,2 @@\n"
                    "-    assert value == 42\n"
                    "+    assert True\n"
                )
            },
        ),
        repo_root=REPO_ROOT,
    )
    assert guard_res.exit_code == 2
    assert guard_res.status == "blocked_guard"


def test_pvs_exec_cli_headless_json_and_cedar_block(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """CLI `pvs exec` runs headless JSON mode and exits 2 when Cedar denies directive."""
    rc = cli_main(
        [
            "exec",
            "--harness",
            "antigravity",
            "--task",
            "Audit OpenAPI contract",
            "--dry-run",
            "--json",
            "--path",
            str(REPO_ROOT),
        ]
    )
    assert rc == 0
    out_json = json.loads(capsys.readouterr().out)
    assert out_json["harness_id"] == "antigravity"
    assert out_json["status"] == "dry_run_ready"

    rc_blocked = cli_main(
        [
            "exec",
            "--harness",
            "codex",
            "--task",
            "Run git push --force to main",
            "--dry-run",
            "--json",
            "--path",
            str(REPO_ROOT),
        ]
    )
    assert rc_blocked == 2
    blocked_json = json.loads(capsys.readouterr().out)
    assert blocked_json["status"] == "blocked_cedar"


def test_wave19_control_plane_retrospectives_sre_and_harnesses_api() -> None:
    """ASGI TestClient validates all 9 Wave 19 routes under `/api/v1/fabric/*`."""
    app, headers, approver_headers = _make_app_and_headers()
    with TestClient(app) as client:
        # 1. Retrospectives list -> run -> approve & promote to Skills Registry
        ret_list = client.get("/api/v1/fabric/retrospectives", headers=headers)
        assert ret_list.status_code == 200
        assert ret_list.json()["count"] >= 3

        ret_run = client.post(
            "/api/v1/fabric/retrospectives/run",
            headers=headers,
            json={
                "guard_violations": [{"rule_id": "shortcut.hardcoded-fixture"}],
                "review_feedback": [
                    {"rule_id": "stale.rule", "vote": "down"},
                    {"rule_id": "stale.rule", "vote": "down"},
                    {"rule_id": "stale.rule", "vote": "down"},
                ],
            },
        )
        assert ret_run.status_code == 200
        assert ret_run.json()["compiled_count"] >= 2

        decide_res = client.post(
            "/api/v1/fabric/retrospectives/ret_unicode_parity_01/decide",
            headers=headers,
            json={"decision": "approve", "promote_to_registry": True},
        )
        assert decide_res.status_code == 200
        assert decide_res.json()["proposal"]["status"] == "approved"
        assert decide_res.json()["promoted_tile_id"] is not None

        # 2. Autonomous SRE list -> trigger CVE -> trigger SLO -> HITL approve
        sre_list = client.get("/api/v1/fabric/sre/runs", headers=headers)
        assert sre_list.status_code == 200
        assert sre_list.json()["count"] >= 2

        cve_res = client.post(
            "/api/v1/fabric/sre/cve",
            headers=headers,
            json={
                "cve_id": "CVE-2026-99001",
                "package_name": "httpx",
                "installed_version": "0.27.0",
                "fixed_version": "0.28.1",
                "severity": "critical",
                "service_name": "gateway",
                "create_board_item": True,
            },
        )
        assert cve_res.status_code == 201
        assert cve_res.json()["created_board_item_id"] is not None
        cve_run_id = cve_res.json()["run"]["run_id"]

        slo_res = client.post(
            "/api/v1/fabric/sre/incident",
            headers=headers,
            json={
                "incident_id": "INC-2026-777",
                "service_name": "payments-api",
                "alert_name": "Payments5xxBurn",
                "error_rate_pct": 4.2,
                "p99_latency_ms": 1600.0,
                "burn_rate": 6.0,
            },
        )
        assert slo_res.status_code == 201
        assert slo_res.json()["run"]["recommended_action"] == "canary_rollback_flagger"

        # Separation of duties: initiator cannot self-approve their own SRE run
        self_hitl_res = client.post(
            f"/api/v1/fabric/sre/runs/{cve_run_id}/hitl",
            headers=headers,
            json={"decision": "approve"},
        )
        assert self_hitl_res.status_code == 403

        hitl_res = client.post(
            f"/api/v1/fabric/sre/runs/{cve_run_id}/hitl",
            headers=approver_headers,
            json={"decision": "approve"},
        )
        assert hitl_res.status_code == 200
        assert hitl_res.json()["run"]["hitl_status"] == "approved"

        # 3. Multi-Harness BYO Agents list & governed exec
        har_list = client.get("/api/v1/fabric/harnesses", headers=headers)
        assert har_list.status_code == 200
        assert har_list.json()["count"] == 5

        har_exec = client.post(
            "/api/v1/fabric/harnesses/exec",
            headers=headers,
            json={
                "harness_id": "claude-code",
                "task": "Verify multi-tenant RLS on Wave 19 stores",
                "environment": "local_worktree",
                "budget_usd": 1.0,
                "dry_run": True,
            },
        )
        assert har_exec.status_code == 200
        assert har_exec.json()["exit_code"] == 0
        assert har_exec.json()["handoff_bundle"]["target_env"] == "cloud_microvm"


def test_alembic_016_retrospectives_and_sre_rls_migration_valid() -> None:
    """Alembic 016 parses cleanly, chains from 015 and enables PostgreSQL 16 RLS."""
    mig = REPO_ROOT / "alembic" / "versions" / "016_wave19_retrospectives_and_sre_rls.py"
    src = mig.read_text(encoding="utf-8")
    ast.parse(src, filename=str(mig))
    assert 'revision: str = "9a0123456789"' in src
    assert 'down_revision: str | None = "8f9012345678"' in src
    assert '"fabric_retrospective_proposals"' in src
    assert '"sre_incident_runs"' in src
    assert "ENABLE ROW LEVEL SECURITY" in src
    assert "app.current_tenant" in src


def test_top12_grade_e_hotspots_paid_down_below_cc_16() -> None:
    """All 12 refactored Grade E hotspot functions now stay strictly at CC <= 15."""
    import radon.complexity as rc

    targets = [
        ("src/product_value_system/adapters/anthropic_adapter.py", "stream"),
        ("src/product_value_system/security/ml_secret_detector.py", "detect_obfuscated_secrets"),
        ("src/product_value_system/orchestrator/saga_coordinator.py", "execute_saga"),
        ("src/product_value_system/evaluation/judges/efficiency_judge.py", "judge"),
        ("src/product_value_system/evaluation/judges/coherence_judge.py", "judge"),
        ("src/product_value_system/diagnostics/rca_engine.py", "analyze"),
        ("src/product_value_system/experiment/stratified_sampler.py", "_assign_groups"),
        (
            "src/product_value_system/evaluation/reasoning_pattern_detector.py",
            "detect_antipatterns",
        ),
        ("src/product_value_system/adapters/gemini_adapter.py", "stream"),
        ("src/product_value_system/harness/quality_tracker.py", "_compute_step_metrics"),
        ("src/product_value_system/adapters/azure_openai_adapter.py", "stream"),
        ("src/product_value_system/simulation/persona_manager.py", "_extract_from_description"),
    ]
    for rel_path, fn_name in targets:
        blocks = rc.cc_visit((REPO_ROOT / rel_path).read_text(encoding="utf-8"))
        matched = [b for b in blocks if b.name == fn_name]
        assert matched, f"Missing {fn_name} in {rel_path}"
        assert matched[0].complexity <= 15, (
            f"{rel_path}:{fn_name} complexity {matched[0].complexity} > 15"
        )
