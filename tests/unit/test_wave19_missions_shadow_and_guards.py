"""Wave 18 (v5.9.0) unit, ASGI API, Loops 2-5, Shadow Parity & Alembic 015 RLS tests:
- Anthropic AST Semantic Assertion Integrity Guard & Anti-Shortcut Guard (W18-02)
- Loop 2 (SelfHealingInvariants), Loop 3 (ReadOnlyReviewHarness) & Loop 4 (GreenLane) integration
- Shadow Differential Verification Engine, Zero-PII Fingerprinting & Cutover Parity Gate (W18-03)
- StranglerPlanner Boundary Serialization Tax heuristic (Anthropic FFI boundary lesson)
- Multi-Milestone Mission Engine, Git-Worktree Isolation, Mid-Flight Controls, Inline Split-Diff
  1-Click Re-Prompt & Moving-Target Parity Drift Watcher (W18-01 / W18-04)
- Control Plane `/api/v1/missions/*` and `/api/v1/fabric/{verify/guards,shadow/*,ci/self-heal,
  merge-queue/*}` routes + Alembic 015 RLS migration validation
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from product_value_system.api.app_factory import ProductionSettings, create_production_app
from product_value_system.api.auth import DEFAULT_ROLE_PERMISSIONS, TenantContext
from product_value_system.brownfield.boundary_analyzer import Module
from product_value_system.brownfield.strangler_planner import StranglerPlanner
from product_value_system.fabric.green_lane import GreenLaneEngine, GreenLaneInput
from product_value_system.fabric.missions import (
    MissionRecord,
    add_inline_diff_comment_and_reprompt,
    apply_mission_control,
    build_default_milestones,
    check_moving_target_drift,
)
from product_value_system.fabric.review_harness import ReadOnlyReviewHarness
from product_value_system.fabric.self_healing_ci import SelfHealingInvariants
from product_value_system.fabric.shadow_verifier import (
    ShadowDifferentialVerifier,
    ShadowSampleInput,
    SQLiteShadowParityStore,
    build_sample_migration_dataset,
)
from product_value_system.fabric.verification_guards import (
    AntiShortcutGuard,
    AssertionIntegrityGuard,
    VerificationGuardSuite,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_app_and_headers() -> tuple[Any, dict[str, str]]:
    api_key = "w18-test-key"
    settings = ProductionSettings(
        database_url=":memory:",
        enable_tracing=False,
        enable_worker=False,
        allow_anonymous_dev=False,
        api_keys={
            api_key: TenantContext(
                tenant_id="tenant-w18",
                user_id="w18-admin",
                role="platform_admin",
                permissions=DEFAULT_ROLE_PERMISSIONS["platform_admin"],
            )
        },
    )
    return create_production_app(settings), {"X-API-Key": api_key}


def test_assertion_integrity_guard_catches_semantic_weakening_and_tautologies() -> None:
    """AST guard flags equality->not-None relaxation, assert True, dropped keys & skip markers."""
    old_test = (
        "def test_messages_contract():\n"
        "    resp = {'status': 'ok', 'tokens': 42, 'stop_reason': 'end_turn'}\n"
        "    assert resp == {'status': 'ok', 'tokens': 42, 'stop_reason': 'end_turn'}\n"
    )
    weakened_test = (
        "import pytest\n"
        "@pytest.mark.skip(reason='flaky')\n"
        "def test_messages_contract():\n"
        "    resp = {'status': 'ok'}\n"
        "    assert resp is not None\n"
        "    assert True\n"
    )
    violations = AssertionIntegrityGuard.inspect_file_pair(
        "tests/unit/test_messages.py", old_test, weakened_test
    )
    rule_ids = {v.rule_id for v in violations}
    assert "assertion.tautology" in rule_ids
    assert "assertion.semantic-weakened" in rule_ids
    assert "assertion.expected-keys-dropped" in rule_ids

    # Dict key drop inside strict equality assertion
    old_dict = "def test_keys():\n    assert out == {'a': 1, 'b': 2, 'c': 3}\n"
    new_dict = "def test_keys():\n    assert out == {'a': 1}\n"
    key_drop_v = AssertionIntegrityGuard.inspect_file_pair(
        "tests/unit/test_keys.py", old_dict, new_dict
    )
    assert any(v.rule_id == "assertion.expected-keys-dropped" for v in key_drop_v)

    # Unified diff detection catches removed strict == replaced with `is not None` + skip added
    weak_diff = (
        "--- a/tests/unit/test_billing.py\n"
        "+++ b/tests/unit/test_billing.py\n"
        "@@ -10,2 +10,3 @@\n"
        "+@pytest.mark.skip(reason='flaky')\n"
        "-    assert res.status_code == 200\n"
        "+    assert res is not None\n"
    )
    diff_v = AssertionIntegrityGuard.inspect_unified_diff("tests/unit/test_billing.py", weak_diff)
    diff_ids = {v.rule_id for v in diff_v}
    assert "assertion.semantic-weakened" in diff_ids
    assert "assertion.skip-added" in diff_ids


def test_anti_shortcut_guard_flags_reward_hacking_and_hardcoded_blobs() -> None:
    """Anti-shortcut guard catches hardcoded fixture branches, suppressions, pass & huge blobs."""
    long_blob = 'TOOL_DESCRIPTION = "' + ("web_search prompt instructions " * 12) + '"'
    added_lines = [
        (10, "if request_id == 'test_fixture_123': return {'ok': True}"),
        (20, "x = call_internal()  # noqa: F401"),
        (30, "except Exception: pass"),
        (40, long_blob),
    ]
    violations = AntiShortcutGuard.inspect_added_lines(
        "src/product_value_system/api/service.py", added_lines
    )
    rule_ids = {v.rule_id for v in violations}
    assert "shortcut.hardcoded-fixture" in rule_ids
    assert "shortcut.lint-suppression" in rule_ids
    assert "shortcut.empty-error-handler" in rule_ids
    assert "shortcut.hardcoded-blob" in rule_ids

    # Test files are excluded from anti-shortcut (handled by AssertionIntegrityGuard instead)
    assert AntiShortcutGuard.inspect_added_lines("tests/unit/test_x.py", added_lines) == []


@pytest.mark.asyncio
async def test_loops_2_3_4_enforce_verification_guards() -> None:
    """Loop 2 SelfHealing, Loop 3 ReviewHarness & Loop 4 GreenLane block guard violations."""
    # Loop 2: SelfHealingInvariants catches AST assertion weakening even when assert count is equal
    ok, reasons = SelfHealingInvariants.validate_patch(
        {"tests/unit/test_api.py": "def test_ok():\n    assert result is not None\n"},
        original_files={"tests/unit/test_api.py": "def test_ok():\n    assert result == 200\n"},
    )
    assert ok is False
    assert any("AssertionIntegrityGuard" in r or "weakened" in r.lower() for r in reasons)

    # Loop 3: ReadOnlyReviewHarness preserves 3 stage names and surfaces critical guard findings
    harness = ReadOnlyReviewHarness()
    patch = (
        "--- a/src/service.py\n"
        "+++ b/src/service.py\n"
        "@@ -1,1 +1,2 @@\n"
        "+if env == 'test_fixture_alpha': return {'ok': True}\n"
    )
    result = await harness.review_pr(
        repo="acme/api",
        pr_number=42,
        commit_sha="deadbeef1234",
        file_patches={"src/service.py": patch},
        repo_root=REPO_ROOT,
    )
    assert result.stages_executed == ("general", "global_skills", "team_skills")
    assert result.blocking_count >= 1
    assert any(f.rule_id == "shortcut.hardcoded-fixture" for f in result.findings)

    # Loop 4: GreenLaneEngine refuses auto-approval when verification_guard_blocking > 0
    engine = GreenLaneEngine()
    decision = engine.evaluate(
        GreenLaneInput(
            repo="acme/api",
            pr_number=42,
            commit_sha="deadbeef1234",
            ci_passed=True,
            changed_lines=20,
            repo_tier="tier-2",
            verification_guard_blocking=1,
        )
    )
    assert decision.approved is False
    assert decision.checks_evaluated["verification_guards_clean"] is False
    assert any("Assertion Integrity / Anti-Shortcut" in r for r in decision.blocking_reasons)


@pytest.mark.asyncio
async def test_shadow_differential_verifier_privacy_safe_clustering_and_store(
    tmp_path: Path,
) -> None:
    """Shadow Verifier detects Unicode escape drift, redacts PII, clusters bugs & enforces gate."""
    verifier = ShadowDifferentialVerifier()
    dataset = build_sample_migration_dataset()
    report = verifier.evaluate(
        dataset,
        tenant_id="tenant-w18",
        service_name="messages-api",
        cutover_threshold_pct=99.5,
    )
    assert report.total_samples == 10
    assert report.matched_samples == 6
    assert report.mismatched_samples == 4
    assert report.parity_pct == 60.0
    assert report.cutover_decision == "hold_fix_clusters"
    assert report.privacy_safe is True

    kinds = {c.mismatch_kind for c in report.clusters}
    assert "encoding_mismatch" in kinds
    assert "missing_key" in kinds
    assert "length_delta" in kinds

    # Two emoji samples cluster under one single deduplicated fingerprint with zero raw PII
    enc_cluster = next(c for c in report.clusters if c.mismatch_kind == "encoding_mismatch")
    assert enc_cluster.occurrence_count == 2
    assert len(enc_cluster.fingerprint) == 16
    assert enc_cluster.synthetic_reproducer["pii_stripped"] is True
    assert "status" not in str(enc_cluster.synthetic_reproducer)

    # Unsafe side-effects block cutover even at 100% checkpoint match
    unsafe_report = verifier.evaluate(
        [
            ShadowSampleInput(
                sample_id="unsafe_1",
                endpoint="/v1/charge",
                primary_checkpoints={"validate": {"ok": True}},
                candidate_checkpoints={"validate": {"ok": True}},
                side_effects_isolated=False,
            )
        ],
        tenant_id="tenant-w18",
        service_name="billing",
    )
    assert unsafe_report.cutover_decision == "block_unsafe_side_effects"
    assert unsafe_report.unsafe_side_effect_samples == 1

    # 100% matched isolated samples pass Cutover Parity Gate
    ready_report = verifier.evaluate(
        [
            ShadowSampleInput(
                sample_id="ok_1",
                endpoint="/v1/messages",
                primary_checkpoints={"validate": {"ok": True}},
                candidate_checkpoints={"validate": {"ok": True}},
            )
        ],
        tenant_id="tenant-w18",
        service_name="messages-api",
    )
    assert ready_report.cutover_decision == "allow_canary_cutover"
    assert ready_report.parity_pct == 100.0

    # Persistence in SQLiteShadowParityStore preserves multi-tenant scoping
    store = SQLiteShadowParityStore(tmp_path / "shadow.db")
    await store.initialize()
    await store.save_run(report)
    runs_t1 = await store.list_runs(tenant_id="tenant-w18")
    runs_other = await store.list_runs(tenant_id="tenant-other")
    assert len(runs_t1) == 1
    assert runs_t1[0]["run_id"] == report.run_id
    assert runs_other == []
    await store.close()


def test_strangler_planner_boundary_serialization_tax_heuristic() -> None:
    """High-coupling small slice warns of FFI/RPC boundary tax; low-coupling uses incremental."""
    chatty_mod = Module(
        name="token_serializer",
        file_paths=["src/api/serializer.py"],
        lines_of_code=600,
        coupling_score=0.82,
    )
    risk, rec, rationale = StranglerPlanner.estimate_boundary_serialization_tax(chatty_mod)
    assert risk == "high"
    assert rec == "full_slice_rewrite"
    assert "FFI/RPC" in rationale

    mid_mod = Module(
        name="auth_adapter",
        file_paths=["src/api/auth.py"],
        lines_of_code=2000,
        coupling_score=0.55,
    )
    risk_m, rec_m, _ = StranglerPlanner.estimate_boundary_serialization_tax(mid_mod)
    assert risk_m == "medium"
    assert rec_m == "shadow_verified_acl"

    clean_mod = Module(
        name="reports_exporter",
        file_paths=["src/reports/export.py"],
        lines_of_code=900,
        coupling_score=0.22,
    )
    risk_l, rec_l, _ = StranglerPlanner.estimate_boundary_serialization_tax(clean_mod)
    assert risk_l == "low"
    assert rec_l == "incremental_acl_wrapper"


def test_mission_engine_lifecycle_reprompt_and_moving_target_drift() -> None:
    """Multi-milestone Mission supports pause/resume/steer/advance, guarded re-prompt & drift."""
    milestones = build_default_milestones(
        "mis_test01",
        "Migrate Billing API",
        ["src/billing/core.py"],
        isolation_mode="microvm",
    )
    assert len(milestones) == 3
    assert all(m["isolation_mode"] == "microvm" for m in milestones)
    assert len({m["clean_context_session_id"] for m in milestones}) == 3

    mission = MissionRecord(
        mission_id="mis_test01",
        tenant_id="tenant-w18",
        title="Migrate Billing API",
        objective="Achieve >=99.5% shadow parity with zero assertion weakening.",
        milestones=milestones,
    )

    mission, detail = apply_mission_control(mission, action="pause", actor="alice")
    assert mission.status == "paused"
    assert "paused" in detail.lower()
    assert "alice" in mission.participants

    mission, _ = apply_mission_control(mission, action="resume", actor="bob")
    assert mission.status == "working"

    mission, _ = apply_mission_control(
        mission,
        action="steer",
        actor="bob",
        steering_note="Keep idempotency keys strict",
        milestone_id=milestones[1]["milestone_id"],
        updated_plan_steps=["Step A", "Step B"],
    )
    assert len(mission.steering_notes) == 1
    assert mission.milestones[1]["plan_steps"] == ["Step A", "Step B"]

    # Inline split-diff comment with 1-click re-prompt passes VerificationGuardSuite
    comment, ms = add_inline_diff_comment_and_reprompt(
        mission,
        milestone_id=milestones[1]["milestone_id"],
        file_path="src/billing/core.py",
        line=14,
        author="alice",
        body="Validate tenant_id before executing billing write.",
        trigger_reprompt=True,
    )
    assert comment["reprompt_triggered"] is True
    assert comment["resolved"] is True
    assert ms["verification_summary"]["passed"] is True

    # Moving-Target Parity Drift detects overlapping upstream commit on base branch
    alert = check_moving_target_drift(
        mission,
        new_base_sha="main-new-abc123",
        changed_files=["src/billing/core.py"],
    )
    assert alert["drift_detected"] is True
    assert "src/billing/core.py" in alert["overlapping_files"]
    assert mission.base_commit_sha == "main-new-abc123"


def test_wave18_control_plane_missions_shadow_guards_and_loops_api() -> None:
    """ASGI TestClient verifies all Wave 18 /api/v1/missions/* and /api/v1/fabric/* endpoints."""
    app, headers = _make_app_and_headers()
    with TestClient(app) as client:
        # 1. Seeded Missions + Fleet Task Matrix
        list_res = client.get("/api/v1/missions", headers=headers)
        assert list_res.status_code == 200
        body = list_res.json()
        assert body["count"] >= 2
        assert "waiting_human" in body["task_matrix"]

        # 2. Create new Mission -> Pause -> Resume -> Steer -> Inline Re-Prompt -> Moving Target
        create_res = client.post(
            "/api/v1/missions",
            headers=headers,
            json={
                "title": "Shadow Parity Rollout Mission",
                "objective": "Run zero-PII shadow differential verification before cutover.",
                "target_paths": ["src/product_value_system/api/routes/fabric.py"],
                "isolation_mode": "git_worktree",
            },
        )
        assert create_res.status_code == 201
        created = create_res.json()
        mid = created["mission_id"]
        ms_id = created["milestones"][1]["milestone_id"]

        ctrl_res = client.post(
            f"/api/v1/missions/{mid}/control",
            headers=headers,
            json={"action": "pause"},
        )
        assert ctrl_res.status_code == 200
        assert ctrl_res.json()["mission"]["status"] == "paused"

        comment_res = client.post(
            f"/api/v1/missions/{mid}/milestones/{ms_id}/comments",
            headers=headers,
            json={
                "file_path": "src/product_value_system/api/routes/fabric.py",
                "line": 22,
                "body": "Ensure rate-limit header is preserved on all responses.",
                "trigger_reprompt": True,
            },
        )
        assert comment_res.status_code == 201
        assert comment_res.json()["comment"]["resolved"] is True

        drift_res = client.post(
            f"/api/v1/missions/{mid}/moving-target-check",
            headers=headers,
            json={
                "base_commit_sha": "sha-upstream-9988",
                "changed_files": ["src/product_value_system/api/routes/fabric.py"],
                "create_board_item": True,
            },
        )
        assert drift_res.status_code == 200
        assert drift_res.json()["alert"]["drift_detected"] is True
        assert drift_res.json()["created_board_item_id"] is not None

        # 3. Verification Guards endpoint flags weakened assertion + shortcut
        guard_res = client.post(
            "/api/v1/fabric/verify/guards",
            headers=headers,
            json={
                "original_files": {"tests/unit/test_x.py": "def test_a():\n    assert x == 1\n"},
                "new_files": {"tests/unit/test_x.py": "def test_a():\n    assert True\n"},
            },
        )
        assert guard_res.status_code == 200
        assert guard_res.json()["passed"] is False
        assert guard_res.json()["blocking_count"] >= 1

        # 4. Shadow Differential Verifier + Persistence + Board Card creation
        shadow_res = client.post(
            "/api/v1/fabric/shadow/verify",
            headers=headers,
            json={"service_name": "messages-api", "create_board_items": True},
        )
        assert shadow_res.status_code == 200
        s_body = shadow_res.json()
        assert s_body["privacy_safe"] is True
        assert s_body["cluster_count"] >= 3
        assert len(s_body["created_board_items"]) >= 3

        runs_res = client.get("/api/v1/fabric/shadow/runs", headers=headers)
        assert runs_res.status_code == 200
        assert runs_res.json()["count"] >= 1

        # 5. Live Loop 2 Self-Healing CI & Loop 5 Merge Queue
        ci_res = client.post(
            "/api/v1/fabric/ci/self-heal",
            headers=headers,
            json={
                "failure_log": "FAILED tests/unit/test_x.py - AssertionError",
                "original_files": {"tests/unit/test_x.py": "def test_a():\n    assert a == 1\n"},
                "proposed_files": {
                    "tests/unit/test_x.py": "def test_a():\n    assert a is not None\n"
                },
            },
        )
        assert ci_res.status_code == 200
        assert ci_res.json()["invariants_passed"] is False

        mq_status = client.get("/api/v1/fabric/merge-queue/status", headers=headers)
        assert mq_status.status_code == 200

        mq_submit = client.post(
            "/api/v1/fabric/merge-queue/submit",
            headers=headers,
            json={
                "pr_number": 305,
                "commit_sha": "abcdef123456",
                "changed_lines": 45,
                "blast_radius_tier": "low",
                "utc_hour": 10,
                "promote_batch": True,
            },
        )
        assert mq_submit.status_code == 200
        assert mq_submit.json()["promoted"] is True
        assert mq_submit.json()["state"]["verified_main_sha"] == "abcdef123456"


def test_alembic_015_missions_and_shadow_rls_migration_valid() -> None:
    """Alembic 015 parses cleanly, chains from 014 and enables PostgreSQL 16 RLS."""
    mig = REPO_ROOT / "alembic" / "versions" / "015_wave18_missions_and_shadow_rls.py"
    src = mig.read_text(encoding="utf-8")
    ast.parse(src, filename=str(mig))
    assert 'revision: str = "8f9012345678"' in src
    assert 'down_revision: str | None = "7e8f90123456"' in src
    assert '"fabric_missions"' in src
    assert '"shadow_parity_runs"' in src
    assert "ENABLE ROW LEVEL SECURITY" in src
    assert "app.current_tenant" in src


def test_verification_guard_suite_clean_patch_passes() -> None:
    """Clean production and test diffs pass VerificationGuardSuite with zero violations."""
    clean_patch = (
        "--- a/src/service.py\n"
        "+++ b/src/service.py\n"
        "@@ -1,2 +1,3 @@\n"
        " def normalize(text: str) -> str:\n"
        "+    return text.strip()\n"
    )
    report = VerificationGuardSuite.evaluate_patches({"src/service.py": clean_patch})
    assert report.passed is True
    assert report.blocking_count == 0
