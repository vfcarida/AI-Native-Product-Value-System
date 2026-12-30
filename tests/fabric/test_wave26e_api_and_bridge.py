"""End-to-end API tests for Wave 26E PR Governance Control Plane & Wave 25 Calibration Bridge."""

from __future__ import annotations

from fastapi.testclient import TestClient

from product_value_system.api.app_factory import ProductionSettings, create_production_app
from product_value_system.api.auth import TenantContext


def _build_client() -> tuple[TestClient, dict[str, str]]:
    token = "wave26-test-token-001"
    cfg = ProductionSettings(
        database_url=":memory:",
        api_keys={
            token: TenantContext(
                tenant_id="bank-prod",
                user_id="appsec-reviewer@bank.com",
                role="admin",
                permissions=frozenset({"*", "admin", "read", "write"}),
            )
        },
        allow_anonymous_dev=False,
        enable_product_platform=True,
    )
    app = create_production_app(cfg)
    return TestClient(app), {"Authorization": f"Bearer {token}"}


def test_pr_governance_full_lifecycle_sod_attestation_aca_and_calibration_bridge() -> None:
    """Exercises Gates 0-6 via FastAPI: intake, shield, eval, SoD 4-eyes, att, ACA & Wave 25."""
    client, headers = _build_client()

    # 1. Overview seeds realistic banking data + 6 executive outcome KPIs
    ov = client.get("/api/v1/pr-governance/overview", headers=headers)
    assert ov.status_code == 200
    body = ov.json()
    assert body["tenant_id"] == "bank-prod"
    assert len(body["decisions"]) >= 2
    assert len(body["trust_ladder"]) >= 3
    assert "pov_validated_rate_tier23_pct" in body["kpis"]

    # 2. Gate 1 intake triage filters unreachable noise & stages runtime shield for KEV
    tr = client.post(
        "/api/v1/pr-governance/intake/triage",
        headers=headers,
        json={
            "findings": [
                {
                    "finding_id": "f-noise-1",
                    "repo": "bank/internal-report",
                    "team": "bi",
                    "campaign_id": "camp-26e",
                    "campaign_owner": "secops@bank.com",
                    "severity": "high",
                    "epss_score": 0.01,
                    "reachability_state": "unreachable",
                },
                {
                    "finding_id": "f-kev-1",
                    "repo": "bank/pix-router",
                    "team": "pix",
                    "campaign_id": "camp-26e",
                    "campaign_owner": "secops@bank.com",
                    "severity": "critical",
                    "cwe_id": "CWE-89",
                    "epss_score": 0.96,
                    "in_cisa_kev": True,
                    "internet_exposed": True,
                    "static_reachable": True,
                    "runtime_ebpf_loaded": True,
                    "reachability_state": "reachable",
                },
            ],
            "auto_stage_runtime_shields": True,
        },
    )
    assert tr.status_code == 200
    tr_data = tr.json()
    assert tr_data["tier0_deferred_count"] == 1
    assert tr_data["admitted_count"] == 1
    assert len(tr_data["staged_runtime_shields"]) == 1

    # Promote shield log_and_pass -> enforce
    shield_id = tr_data["staged_runtime_shields"][0]["shield_id"]
    enforced = client.post(
        f"/api/v1/pr-governance/runtime-shields/{shield_id}/transition",
        headers=headers,
        json={"target_stage": "enforce"},
    )
    assert enforced.status_code == 200
    assert enforced.json()["stage"] == "enforce"

    # 3. Evaluate a Tier-3 Pix PR (mandatory Four-Eyes even with low LLM score)
    ev = client.post(
        "/api/v1/pr-governance/prs/evaluate",
        headers=headers,
        json={
            "repo": "bank/pix-gateway",
            "pr_number": 999,
            "commit_sha": "abcdef123456",
            "title": "fix(pix): harden SQL input validation",
            "finding_id": "f-kev-1",
            "requester_id": "requester@bank.com",
            "implementer_agent_id": "spiffe://pvs/agent/mythos-01",
            "changed_files": ["src/pix/validator.py"],
            "changed_lines": 22,
            "cwe_ids": ["CWE-89"],
            "llm_risk_score": 0.01,
        },
    )
    assert ev.status_code == 200
    ev_data = ev.json()
    did = ev_data["decision_id"]
    assert ev_data["classification"]["final_tier"] == 3
    assert ev_data["classification"]["requires_four_eyes"] is True

    # Self-approval by requester MUST be rejected with HTTP 409
    bad_app = client.post(
        f"/api/v1/pr-governance/prs/{did}/approve",
        headers=headers,
        json={
            "approver_id": "requester@bank.com",
            "role": "code_owner",
            "commit_sha": "abcdef123456",
        },
    )
    assert bad_app.status_code == 409

    # 1st independent human (Code Owner) -> still awaiting Four-Eyes
    app1 = client.post(
        f"/api/v1/pr-governance/prs/{did}/approve",
        headers=headers,
        json={
            "approver_id": "owner-pix@bank.com",
            "role": "code_owner",
            "commit_sha": "abcdef123456",
            "comment": "Code & PoV verified.",
        },
    )
    assert app1.status_code == 200
    assert app1.json()["approval_status"] == "awaiting_four_eyes"

    # 2nd independent human (AppSec) -> satisfies Four-Eyes & emits signed 5-link attestation
    app2 = client.post(
        f"/api/v1/pr-governance/prs/{did}/approve",
        headers=headers,
        json={
            "approver_id": "appsec-lead@bank.com",
            "role": "appsec",
            "commit_sha": "abcdef123456",
            "comment": "Four-Eyes AppSec sign-off.",
        },
    )
    assert app2.status_code == 200
    app2_data = app2.json()
    assert app2_data["approval_status"] == "approved_merged"
    att_id = app2_data["attestation_id"]
    assert att_id

    # Verify cryptographic 5-link attestation bundle (BACEN 5-year retention)
    att = client.get(f"/api/v1/pr-governance/attestations/{att_id}", headers=headers)
    assert att.status_code == 200
    assert att.json()["cryptographic_verified"] is True
    assert att.json()["retention_years"] == 5

    # 4. Run Mann-Whitney/Welch ACA on seeded pilot wave -> promote
    wave_id = body["waves"][0]["wave_id"]
    aca = client.post(
        f"/api/v1/pr-governance/waves/{wave_id}/aca",
        headers=headers,
        json={
            "baseline_latency_ms": [40.0, 41.0, 42.0, 43.0, 40.0, 41.0, 42.0, 43.0],
            "canary_latency_ms": [40.0, 41.0, 41.0, 42.0, 40.0, 42.0, 41.0, 42.0],
            "baseline_error_rates": [0.001] * 8,
            "canary_error_rates": [0.001] * 8,
        },
    )
    assert aca.status_code == 200
    assert aca.json()["status"] == "promoted"

    # 5. Bridge merged PRs into Wave 25 blind /calibration workbench
    bridge = client.post(
        "/api/v1/pr-governance/audit-sample/sync-calibration", headers=headers
    )
    assert bridge.status_code == 200
    bdata = bridge.json()
    assert bdata["synced_to_calibration"] is True
    assert bdata["sampled_pr_count"] >= 2

    # Confirm the newly created blind session hides AI verdicts until human review!
    cal = client.get(
        f"/api/v1/calibration/sessions/{bdata['session_id']}", headers=headers
    )
    assert cal.status_code == 200
    assert cal.json()["judge_unlocked"] is False
    assert cal.json()["items"][0]["ai_rating"] is None
