"""Wave 14 / v5.5.0 Tests: Port.io Visual Builders, Reactive Automations & Real-Stack CI."""

from __future__ import annotations

from pathlib import Path

import yaml
from fastapi.testclient import TestClient

from product_value_system.api.app_factory import ProductionSettings, create_production_app
from product_value_system.api.auth import DEFAULT_ROLE_PERMISSIONS, TenantContext

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_client() -> tuple[TestClient, dict[str, str]]:
    ctx = TenantContext(
        tenant_id="payments-core",
        user_id="platform-lead",
        role="platform_admin",
        permissions=DEFAULT_ROLE_PERMISSIONS["platform_admin"],
        auth_method="api_key",
    )
    app = create_production_app(
        ProductionSettings(
            database_url=":memory:",
            enable_tracing=False,
            enable_worker=False,
            api_keys={"w14-admin-key": ctx},
        )
    )
    return TestClient(app), {"X-API-Key": "w14-admin-key"}


def test_scorecard_rules_studio_dry_run_preview_patch_and_delete() -> None:
    """Scorecard Dry-Run Preview computes live entity diffs without mutating storage."""
    client, headers = _make_client()
    with client:
        sc_list = client.get("/api/v1/idp/scorecards", headers=headers)
        assert sc_list.status_code == 200
        prod_sc = next(
            s
            for s in sc_list.json()["scorecards"]
            if s["scorecard"]["scorecard_id"] == "prod-readiness"
        )
        orig_rules = prod_sc["scorecard"]["rules"]

        # Dry-run adding a strict Gold rule that downgrades Gold entities
        draft_rules = [
            *orig_rules,
            {
                "id": "ultra_coverage",
                "title": "Coverage >= 99%",
                "level": "Gold",
                "property": "test_coverage_pct",
                "operator": "gte",
                "value": 99,
            },
        ]
        prev = client.post(
            "/api/v1/idp/scorecards/preview",
            headers=headers,
            json={
                "scorecard_id": "prod-readiness",
                "blueprint_id": "service",
                "title": prod_sc["scorecard"]["title"],
                "levels": prod_sc["scorecard"]["levels"],
                "rules": draft_rules,
            },
        )
        assert prev.status_code == 200
        pdata = prev.json()
        assert pdata["dry_run"] is True
        assert pdata["changed_count"] >= 1
        assert any(d["changed"] for d in pdata["diffs"])

        # Storage must remain unchanged after dry-run preview
        after_prev = client.get("/api/v1/idp/scorecards/prod-readiness/evaluate", headers=headers)
        assert len(after_prev.json()["scorecard"]["rules"]) == len(orig_rules)

        # Persist updated rules via PATCH
        patched = client.patch(
            "/api/v1/idp/scorecards/prod-readiness",
            headers=headers,
            json={"rules": draft_rules},
        )
        assert patched.status_code == 200
        assert len(patched.json()["scorecard"]["rules"]) == len(draft_rules)

        # Create & Delete custom scorecard lifecycle
        created = client.post(
            "/api/v1/idp/scorecards",
            headers=headers,
            json={
                "blueprint_id": "service",
                "title": "Temporary Quality Scorecard",
                "rules": [
                    {
                        "id": "has_readme_check",
                        "title": "README Present",
                        "level": "Bronze",
                        "property": "has_readme",
                        "operator": "equals",
                        "value": True,
                    }
                ],
            },
        )
        assert created.status_code == 201
        tmp_id = created.json()["scorecard"]["scorecard_id"]
        deleted = client.delete(f"/api/v1/idp/scorecards/{tmp_id}", headers=headers)
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True


def test_blueprint_patch_computed_props_and_action_builder_crud() -> None:
    """Blueprint PATCH updates schema/calculations; Action PATCH/DELETE support Form Builder."""
    client, headers = _make_client()
    with client:
        bps = client.get("/api/v1/idp/blueprints", headers=headers)
        svc_bp = next(b for b in bps.json()["blueprints"] if b["blueprint_id"] == "service")
        next_props = {
            **svc_bp["schema"]["properties"],
            "compliance_tier": {"type": "string", "sensitive": True},
        }
        next_calc = {
            **svc_bp["calculation_properties"],
            "memory_gb": {"title": "Memory GB", "expression": "memory_mb / 1024", "unit": "GB"},
        }
        patched_bp = client.patch(
            "/api/v1/idp/blueprints/service",
            headers=headers,
            json={
                "schema": {**svc_bp["schema"], "properties": next_props},
                "calculation_properties": next_calc,
            },
        )
        assert patched_bp.status_code == 200
        assert "compliance_tier" in patched_bp.json()["schema"]["properties"]

        detail = client.get("/api/v1/idp/entities/service/payments-api", headers=headers)
        assert detail.status_code == 200
        assert detail.json()["entity"]["computed_properties"]["memory_gb"]["value"] == 4.0

        # Self-Service Action Form Builder create -> patch -> delete
        created_act = client.post(
            "/api/v1/idp/actions",
            headers=headers,
            json={
                "identifier": "rotate_vault_keys",
                "title": "Rotate Vault Keys",
                "operation": "day-2",
                "blueprint_id": "service",
                "input_schema": {
                    "properties": {
                        "reason": {"type": "string", "title": "Reason", "required": True}
                    }
                },
            },
        )
        assert created_act.status_code == 201
        act_id = created_act.json()["action_id"]

        patched_act = client.patch(
            f"/api/v1/idp/actions/{act_id}",
            headers=headers,
            json={"title": "Rotate Vault Keys (HITL)", "require_approval": True},
        )
        assert patched_act.status_code == 200
        assert patched_act.json()["require_approval"] is True

        del_act = client.delete(f"/api/v1/idp/actions/{act_id}", headers=headers)
        assert del_act.status_code == 200
        assert del_act.json()["deleted"] is True


def test_reactive_automation_synthesizes_dag_and_creates_board_card_on_entity_patch() -> None:
    """Creating an Automation auto-builds its DAG and fires reactively on Catalog PATCH."""
    client, headers = _make_client()
    with client:
        auto_res = client.post(
            "/api/v1/idp/automations",
            headers=headers,
            json={
                "title": "Auto-Open Board Card on Critical CVE",
                "trigger_type": "entity_updated",
                "trigger_blueprint_id": "service",
                "condition": {"property": "critical_vulns", "operator": "gte", "value": 1},
                "action_config": {"operation": "create_board_item", "column_name": "queued"},
            },
        )
        assert auto_res.status_code == 201
        auto_data = auto_res.json()
        assert len(auto_data["dag_nodes"]) == 3
        assert len(auto_data["dag_edges"]) == 2
        auto_id = auto_data["automation_id"]

        # Mutate payments-api entity with critical_vulns=2 -> automation fires automatically!
        patch_ent = client.patch(
            "/api/v1/idp/entities/service/payments-api",
            headers=headers,
            json={"properties": {"critical_vulns": 2}},
        )
        assert patch_ent.status_code == 200
        fired = patch_ent.json().get("triggered_automations") or []
        assert any(f["automation_id"] == auto_id for f in fired)
        created_card_id = next(
            f["created_board_item_id"] for f in fired if f["automation_id"] == auto_id
        )
        assert created_card_id

        # Confirm the auto-created card exists on the Product Delivery Board
        board = client.get("/api/v1/board/items", headers=headers)
        assert board.status_code == 200
        item_ids = [it["item_id"] for it in board.json()["items"]]
        assert created_card_id in item_ids

        del_auto = client.delete(f"/api/v1/idp/automations/{auto_id}", headers=headers)
        assert del_auto.status_code == 200
        assert del_auto.json()["deleted"] is True


def test_ci_real_stack_jobs_helm_live_llm_and_precommit_hardening() -> None:
    """Validate GitHub Actions PostgreSQL 16 RLS + Playwright E2E jobs, Helm & pre-commit."""
    ci_yaml = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text("utf-8"))
    jobs = ci_yaml["jobs"]

    # 1. Real PostgreSQL 16 + Alembic + live RLS integration job
    infra_job = jobs["real-infra-integration"]
    assert infra_job["services"]["postgres"]["image"] == "pgvector/pgvector:pg16"
    infra_runs = "\n".join(str(s.get("run", "")) for s in infra_job["steps"])
    assert "alembic upgrade head" in infra_runs
    assert "tests/integration/test_postgres_rls_live.py" in infra_runs

    # 2. Dedicated Real Browser Playwright E2E CI job
    pw_job = jobs["web-playwright-e2e"]
    pw_runs = "\n".join(str(s.get("run", "")) for s in pw_job["steps"])
    assert "playwright install --with-deps chromium" in pw_runs
    assert "npm --prefix web run test:e2e" in pw_runs

    # 3. Real PostgreSQL RLS test uses non-superuser NOBYPASSRLS role across all 24 tables
    rls_test = (REPO_ROOT / "tests" / "integration" / "test_postgres_rls_live.py").read_text(
        encoding="utf-8"
    )
    assert "NOSUPERUSER NOBYPASSRLS" in rls_test
    assert "relrowsecurity" in rls_test
    assert "pg_policies" in rls_test

    # 4. Helm Chart exposes PVS_MODEL_PROVIDER & PVS_LIVE_LLM_ENABLED
    helm_values = (
        REPO_ROOT / "deploy" / "helm" / "product-value-system" / "values.yaml"
    ).read_text(encoding="utf-8")
    helm_cm = (
        REPO_ROOT / "deploy" / "helm" / "product-value-system" / "templates" / "configmap.yaml"
    ).read_text(encoding="utf-8")
    assert "liveLlmEnabled:" in helm_values
    assert "PVS_LIVE_LLM_ENABLED:" in helm_cm
    assert "PVS_MODEL_PROVIDER:" in helm_cm

    # 5. Pre-commit secret scanner uses HybridSecretDetector
    precommit_src = (REPO_ROOT / "scripts" / "pre-commit-secret-scan.py").read_text("utf-8")
    assert "HybridSecretDetector" in precommit_src
