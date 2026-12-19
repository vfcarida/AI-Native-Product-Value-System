"""Wave 11.3 + 11.4 (v5.2.0) — Spec Studio, Delivery Board, Outcomes & Governance Posture Tests.

Validates:
1. Executable Spec CRUD + live 0–100 completeness scoring & tenant isolation
2. 4-Agent Independent Spec Review + automatic ADR creation + ADR lifecycle transitions
3. 1-click Spec-to-Board decomposition creating traceable ``spec_ready`` cards
4. Product Delivery Board CRUD, column moves, autonomous agent assignment (live
   ``DurableRunRecord`` + Context Graph Blast Radius), and Linear/Jira/GitHub sync
5. Post-launch Outcomes (DiD causal lift, 95% CI, Portfolio ROI, Twin-vs-Reality
   calibration) with automatic Memory Inbox ``pending_review`` learning loop
6. Governance Posture (OWASP LLM 10/10) + live Cedar ``PolicyEngine`` simulator
7. Co-Pilot AG-UI intents for ``spec``, ``board``, and ``outcomes``
8. Frontend routes (`/specs`, `/board`, `/outcomes`, enhanced `/governance`) & BFF allowlist
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from product_value_system.api.app_factory import ProductionSettings, create_production_app
from product_value_system.api.auth import DEFAULT_ROLE_PERMISSIONS, TenantContext

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_app(tmp_path: Path) -> Any:
    settings = ProductionSettings(
        database_url=f"sqlite:///{tmp_path / 'wave12.db'}",
        enable_tracing=False,
        enable_worker=False,
        repo_root=str(REPO_ROOT),
        api_keys={
            "key-pm": TenantContext(
                tenant_id="finflow",
                user_id="pm-clara",
                role="platform_admin",
                permissions=DEFAULT_ROLE_PERMISSIONS["platform_admin"],
            ),
            "key-other": TenantContext(
                tenant_id="other-squad",
                user_id="pm-dan",
                role="platform_admin",
                permissions=DEFAULT_ROLE_PERMISSIONS["platform_admin"],
            ),
        },
    )
    return create_production_app(settings)


@pytest.mark.unit
def test_w11_3_spec_studio_completeness_four_agent_review_adrs_and_decompose(
    tmp_path: Path,
) -> None:
    """Spec Studio scores 0–100 completeness, runs 4-Agent Review, creates ADRs & Board cards."""
    app = _make_app(tmp_path)
    with TestClient(app) as tc:
        h = {"X-API-Key": "key-pm"}
        h_other = {"X-API-Key": "key-other"}

        # 1. Create an Initiative first
        init_res = tc.post(
            "/api/v1/initiatives",
            headers=h,
            json={
                "product_name": "FinFlow Pix",
                "title": "Cobrança Recorrente Pix",
                "target_outcome": "Reduzir inadimplência em 25%",
            },
        )
        assert init_res.status_code == 201
        init_id = init_res.json()["initiative_id"]

        # 2. Create an incomplete Spec and verify partial score + issues
        spec_res = tc.post(
            "/api/v1/specs",
            headers=h,
            json={
                "title": "Pix Recorrente",
                "initiative_id": init_id,
                "problem_statement": "Curto",
                "acceptance_criteria": [],
                "ux_states": [],
            },
        )
        assert spec_res.status_code == 201
        spec = spec_res.json()
        assert spec["completeness_score"] < 50.0
        assert len(spec["validation_issues"]) >= 3
        spec_id = spec["spec_id"]

        # Tenant isolation check
        assert tc.get("/api/v1/specs", headers=h_other).json()["count"] == 0

        # 3. Co-edit Spec to reach 100/100 completeness
        patched = tc.patch(
            f"/api/v1/specs/{spec_id}",
            headers=h,
            json={
                "problem_statement": (
                    "PMEs sofrem 18% de atraso por esquecimento no boleto manual; "
                    "queremos cobrança recorrente via Pix com confirmação instantânea."
                ),
                "acceptance_criteria": [
                    "Gerar QR Code Pix recorrente com idempotency key auditável",
                    "Notificar pagador via WhatsApp/e-mail 24h antes do vencimento",
                    "Registrar falha de liquidação com retry exponencial e alerta no portal",
                ],
                "ux_prototype_url": "https://figma.com/file/finflow-pix-v1",
                "ux_states": ["loading", "empty", "error", "accessibility"],
            },
        )
        assert patched.status_code == 200
        assert patched.json()["completeness_score"] == 100.0
        assert patched.json()["validation_issues"] == []

        # 4. Run 4-Agent Independent Review with auto-ADR generation
        rev_res = tc.post(f"/api/v1/specs/{spec_id}/review?auto_create_adr=true", headers=h)
        assert rev_res.status_code == 200
        rev_data = rev_res.json()
        assert len(rev_data["review"]["perspectives"]) == 4
        # Pix/payment surface triggers security approve_with_conditions
        assert rev_data["review"]["overall_recommendation"] == "approve_with_conditions"
        assert rev_data["spec"]["status"] == "in_review"
        assert rev_data["adr"] is not None
        adr_id = rev_data["adr"]["adr_id"]

        # 5. Accept the proposed ADR + verify list_adrs
        adr_patch = tc.patch(
            f"/api/v1/adrs/{adr_id}",
            headers=h,
            json={"status": "accepted"},
        )
        assert adr_patch.status_code == 200
        assert adr_patch.json()["status"] == "accepted"

        adrs_list = tc.get(f"/api/v1/adrs?spec_id={spec_id}", headers=h)
        assert adrs_list.status_code == 200
        assert adrs_list.json()["count"] == 1

        # 6. Decompose Spec into Product Delivery Board cards
        dec_res = tc.post(f"/api/v1/specs/{spec_id}/decompose", headers=h)
        assert dec_res.status_code == 201
        dec_data = dec_res.json()
        assert dec_data["created_count"] == 3
        assert all(i["column_name"] == "spec_ready" for i in dec_data["items"])
        assert all(i["spec_id"] == spec_id for i in dec_data["items"])


@pytest.mark.unit
def test_w11_3_delivery_board_dnd_agent_assignment_and_external_sync(tmp_path: Path) -> None:
    """Delivery Board supports moves, autonomous agent runs + blast radius, and tracker sync."""
    app = _make_app(tmp_path)
    with TestClient(app) as tc:
        h = {"X-API-Key": "key-pm"}

        # Seed a mini file in the Context Graph via /fabric/context/index so blast radius runs
        tc.post(
            "/api/v1/fabric/context/index",
            headers=h,
            json={"changed_files": ["src/product_value_system/api/routes/runs.py"]},
        )

        # Create card
        created = tc.post(
            "/api/v1/board/items",
            headers=h,
            json={
                "title": "Adicionar idempotency key no endpoint de cobrança",
                "description": "Garantir segurança em retries de pagamento",
                "column_name": "queued",
                "target_paths": ["src/product_value_system/api/routes/runs.py"],
            },
        )
        assert created.status_code == 201
        item_id = created.json()["item_id"]

        # Move column via PATCH (drag-and-drop move)
        moved = tc.patch(
            f"/api/v1/board/items/{item_id}",
            headers=h,
            json={"column_name": "ci_review"},
        )
        assert moved.status_code == 200
        assert moved.json()["column_name"] == "ci_review"

        # Assign to autonomous agent -> creates DurableRunRecord + Blast Radius + moves in_progress
        assigned = tc.post(
            f"/api/v1/board/items/{item_id}/assign-agent",
            headers=h,
            json={
                "agent_id": "@pvs-blueprint-agent",
                "budget_tier": "$$",
                "target_paths": ["src/product_value_system/api/routes/runs.py"],
                "require_human_approval": True,
            },
        )
        assert assigned.status_code == 200
        assign_data = assigned.json()
        assert assign_data["item"]["assignee_type"] == "agent"
        assert assign_data["item"]["assignee_id"] == "@pvs-blueprint-agent"
        assert assign_data["item"]["column_name"] == "in_progress"
        run_id = assign_data["run_id"]
        assert assign_data["item"]["run_id"] == run_id
        assert assign_data["blast_radius"] is not None
        assert "risk_tier" in assign_data["blast_radius"]

        # Verify the real DurableRunRecord exists in the Control Plane
        run_get = tc.get(f"/api/v1/runs/{run_id}", headers=h)
        assert run_get.status_code == 200
        assert run_get.json()["run_id"] == run_id

        # Sync with Linear, Jira, and GitHub Issues
        lin = tc.post(
            f"/api/v1/board/items/{item_id}/sync-external",
            headers=h,
            json={"provider": "linear", "project_key": "FIN"},
        )
        assert lin.status_code == 200
        assert lin.json()["external_ref"].startswith("LIN-FIN-")

        jira = tc.post(
            f"/api/v1/board/items/{item_id}/sync-external",
            headers=h,
            json={"provider": "jira", "project_key": "PAY"},
        )
        assert jira.status_code == 200
        assert jira.json()["external_ref"].startswith("PAY-")

        gh = tc.post(
            f"/api/v1/board/items/{item_id}/sync-external",
            headers=h,
            json={"provider": "github_issues", "project_key": "finflow/core"},
        )
        assert gh.status_code == 200
        assert gh.json()["external_ref"].startswith("finflow/core#")

        # List board items confirms 8 lifecycle columns
        listed = tc.get("/api/v1/board/items", headers=h)
        assert listed.status_code == 200
        assert len(listed.json()["columns"]) == 8
        assert listed.json()["count"] == 1

        # Delete card
        deleted = tc.delete(f"/api/v1/board/items/{item_id}", headers=h)
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True


@pytest.mark.unit
def test_w11_4_outcomes_causal_roi_memory_feedback_and_governance_posture(tmp_path: Path) -> None:
    """Outcomes compute DiD causal ROI & calibrate Twins -> Memory; Governance simulates Cedar."""
    app = _make_app(tmp_path)
    with TestClient(app) as tc:
        h = {"X-API-Key": "key-pm"}

        # Record a post-launch outcome
        out_res = tc.post(
            "/api/v1/outcomes",
            headers=h,
            json={
                "metric_name": "Ativação Pix D7",
                "baseline_value": 20.0,
                "actual_value": 25.0,
                "control_delta_pct": 5.0,
                "twin_predicted_delta_pct": 18.0,
                "attribution_method": "did",
                "ai_cost_usd": 200.0,
                "estimated_value_usd": 12000.0,
                "propose_memory": True,
            },
        )
        assert out_res.status_code == 201
        payload = out_res.json()
        outcome = payload["outcome"]
        # actual_delta = (25 - 20) / 20 * 100 = +25.0%; causal DiD = 25 - 5 = +20.0%
        assert outcome["actual_delta_pct"] == 25.0
        assert outcome["causal_lift_pct"] == 20.0
        assert outcome["roi_multiple"] == 60.0
        assert len(outcome["confidence_interval"]) == 2
        assert "Well-calibrated" in outcome["calibration_note"]

        # Verify automatic Memory Inbox learning proposal
        mem_prop = payload["memory_proposal"]
        assert mem_prop is not None
        assert mem_prop["status"] == "pending_review"
        assert "Ativação Pix D7" in mem_prop["content"]

        mem_list = tc.get("/api/v1/memory?status=pending_review", headers=h).json()
        assert any(m["memory_id"] == mem_prop["memory_id"] for m in mem_list["memories"])

        # Aggregated portfolio summary
        listed = tc.get("/api/v1/outcomes", headers=h).json()
        assert listed["count"] == 1
        assert listed["summary"]["portfolio_roi_multiple"] == 60.0
        assert listed["summary"]["twin_calibration_score"] >= 90.0

        # Governance OWASP LLM 10/10 Posture
        posture = tc.get("/api/v1/governance/posture", headers=h)
        assert posture.status_code == 200
        pdata = posture.json()
        assert pdata["owasp_llm_coverage"] == "10/10"
        assert len(pdata["controls"]) == 10

        # Interactive Cedar Policy Simulator: permitted read in sandbox
        sim_allow = tc.post(
            "/api/v1/governance/policy/simulate",
            headers=h,
            json={
                "principal_name": "discovery",
                "principal_role": "discovery",
                "trust_level": "high",
                "action": "call",
                "resource": "knowledge_base",
                "environment": "sandbox",
                "has_human_approval": False,
                "iteration_count": 1,
                "estimated_cost": 0.5,
            },
        )
        assert sim_allow.status_code == 200
        assert "allowed" in sim_allow.json()
        assert "decision" in sim_allow.json()

        # Interactive Cedar Policy Simulator: production deploy without approval -> denied
        sim_deny = tc.post(
            "/api/v1/governance/policy/simulate",
            headers=h,
            json={
                "principal_name": "untrusted-bot",
                "principal_role": "guest",
                "trust_level": "low",
                "action": "deploy",
                "resource": "production_db",
                "environment": "production",
                "has_human_approval": False,
                "iteration_count": 10,
                "estimated_cost": 999.0,
            },
        )
        assert sim_deny.status_code == 200
        assert sim_deny.json()["allowed"] is False


@pytest.mark.unit
def test_w11_3_4_copilot_new_intents_and_frontend_assets(tmp_path: Path) -> None:
    """Co-Pilot emits GenUI cards for spec, board & outcomes; frontend workbenches exist."""
    app = _make_app(tmp_path)
    with TestClient(app) as tc:
        h = {"X-API-Key": "key-pm"}
        sess = tc.post(
            "/api/v1/copilot/sessions",
            headers=h,
            json={"active_route": "/specs"},
        ).json()
        sid = sess["session_id"]

        for prompt, expected_route in (
            ("Ajude a revisar os critérios de aceitação da Spec e gerar ADR", "/specs"),
            ("Quero organizar o Kanban do Board e sincronizar com Linear", "/board"),
            ("Calcular ROI causal pós-lançamento e calibração de outcome", "/outcomes"),
        ):
            res = tc.post(
                f"/api/v1/copilot/sessions/{sid}/messages",
                headers=h,
                json={"message": prompt},
            )
            assert res.status_code == 200
            assert expected_route in res.text

    for rel in (
        "web/src/app/specs/page.tsx",
        "web/src/app/board/page.tsx",
        "web/src/app/outcomes/page.tsx",
        "web/src/app/governance/page.tsx",
    ):
        assert (REPO_ROOT / rel).exists(), f"Missing frontend workbench: {rel}"
