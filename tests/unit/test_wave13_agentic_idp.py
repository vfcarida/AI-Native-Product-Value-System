"""Wave 12 (v5.3.0) — Agentic IDP & Context Lake Test Suite (Port.io Capabilities Absorbed).

Validates:
1. Extensible Blueprints, Mirror/Calculation/Aggregation computed properties,
   Blueprint Permissions Simulator & field-level sensitive property masking
2. Generic Software Catalog CRUD, Entity Detail Relation Graph & Markdown Tech Docs
3. Maturity Scorecards (Basic/Bronze/Silver/Gold + Team Matrix) & Time-Bound Campaigns
4. Self-Service Actions (Create/Day-2/Delete, TTL approval gate, HITL approve/reject,
   linked DurableRunRecord launch)
5. Event Automations (live TTL expiration cleanup sweep)
6. Customizable Dashboards & Natural-Language AI Widget Generator
7. Ocean-style Integrations (JQ/path mapping tester + live Catalog ingestion sync)
8. Global Spotlight Search, 'My Work' HITL Inbox, Context Lake MCP Tools, Co-Pilot intents
   & Next.js 15 frontend assets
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
        database_url=f"sqlite:///{tmp_path / 'wave13_idp.db'}",
        enable_tracing=False,
        enable_worker=False,
        repo_root=str(REPO_ROOT),
        api_keys={
            "key-admin": TenantContext(
                tenant_id="acme",
                user_id="taylor-platform",
                role="platform_admin",
                permissions=DEFAULT_ROLE_PERMISSIONS["platform_admin"],
            ),
            "key-dev": TenantContext(
                tenant_id="acme",
                user_id="alex-dev",
                role="developer",
                permissions=DEFAULT_ROLE_PERMISSIONS["developer"],
            ),
        },
    )
    return create_production_app(settings)


@pytest.mark.unit
def test_w12_blueprints_computed_props_rbac_masking_and_entity_graph(tmp_path: Path) -> None:
    """Blueprints evaluate computed props, mask secrets by role, and render relation graph."""
    app = _make_app(tmp_path)
    with TestClient(app) as tc:
        h_admin = {"X-API-Key": "key-admin"}
        h_dev = {"X-API-Key": "key-dev"}

        # 1. Seeded blueprints list + custom blueprint creation
        bps = tc.get("/api/v1/idp/blueprints", headers=h_admin).json()
        assert bps["count"] >= 6

        custom = tc.post(
            "/api/v1/idp/blueprints",
            headers=h_admin,
            json={
                "blueprint_id": "api_endpoint",
                "title": "API Endpoint",
                "description": "Public HTTP endpoint tracked for SLOs",
                "schema": {"properties": {"method": {"type": "string"}}, "required": ["method"]},
            },
        )
        assert custom.status_code == 201

        # 2. Field-level Blueprint Permissions Simulator (developer hides db_password, no delete)
        sim_read = tc.post(
            "/api/v1/idp/blueprints/service/simulate-permissions",
            headers=h_admin,
            json={"role": "developer", "operation": "read"},
        ).json()
        assert sim_read["allowed"] is True
        assert "db_password" in sim_read["hidden_properties"]

        sim_del = tc.post(
            "/api/v1/idp/blueprints/service/simulate-permissions",
            headers=h_admin,
            json={"role": "developer", "operation": "delete"},
        ).json()
        assert sim_del["allowed"] is False

        # 3. Entity detail: Mirror, Calculation, Aggregation props + Relation Graph + Masking
        detail_dev = tc.get("/api/v1/idp/entities/service/payments-api", headers=h_dev).json()
        ent = detail_dev["entity"]
        assert "redacted" in str(ent["properties"]["db_password"])
        comp = ent["computed_properties"]
        assert comp["env_region"]["value"] == "us-east-1"
        assert comp["memory_gb"]["value"] == 4.0
        assert comp["is_tier1_prod"]["value"] is True
        assert comp["cloud_dependencies_count"]["value"] == 2
        assert len(detail_dev["relation_graph"]["nodes"]) >= 4
        assert len(detail_dev["relation_graph"]["edges"]) >= 3

        # 4. Patch Markdown Tech Docs
        patched = tc.patch(
            "/api/v1/idp/entities/service/payments-api",
            headers=h_admin,
            json={"docs_markdown": "# Updated Runbook\nAll checks verified."},
        )
        assert patched.status_code == 200
        assert "Updated Runbook" in patched.json()["docs_markdown"]


@pytest.mark.unit
def test_w12_scorecards_campaigns_self_service_and_ttl_automation(tmp_path: Path) -> None:
    """Scorecards, Campaigns, Self-Service Actions (HITL + TTL), and TTL Automation work E2E."""
    app = _make_app(tmp_path)
    with TestClient(app) as tc:
        h = {"X-API-Key": "key-admin"}

        # 1. Scorecards & Team Matrix
        scs = tc.get("/api/v1/idp/scorecards", headers=h).json()
        assert scs["count"] >= 2
        prod_sc = next(
            s for s in scs["scorecards"] if s["scorecard"]["scorecard_id"] == "prod-readiness"
        )
        assert prod_sc["entity_count"] >= 3
        assert len(prod_sc["rule_results_by_team"]) >= 2
        assert prod_sc["level_distribution"]["Gold"] >= 1

        # 2. Engineering Campaigns & Team Leaderboard
        camps = tc.get("/api/v1/idp/campaigns", headers=h).json()
        assert camps["count"] >= 2
        gold_camp = camps["campaigns"][0]
        assert len(gold_camp["leaderboard"]) >= 1

        # 3. Self-Service Day-2 Action (immediate execution updates replicas)
        scale_res = tc.post(
            "/api/v1/idp/actions/act-scale-replicas/execute",
            headers=h,
            json={
                "entity_identifier": "payments-api",
                "inputs": {
                    "entity_identifier": "payments-api",
                    "replicas": 9,
                    "reason": "Black Friday load prep",
                },
            },
        )
        assert scale_res.status_code == 201
        assert scale_res.json()["status"] == "succeeded"
        assert scale_res.json()["outputs"]["entity"]["properties"]["replicas"] == 9

        # 4. Self-Service Create Action with TTL > 72h pauses for HITL approval -> then Approve
        eph_res = tc.post(
            "/api/v1/idp/actions/act-ephemeral-env/execute",
            headers=h,
            json={
                "inputs": {
                    "identifier": "ephemeral-pr-999",
                    "title": "PR #999 Long Preview",
                    "region": "us-east-1",
                    "ttl_hours": 120,
                }
            },
        )
        assert eph_res.status_code == 201
        assert eph_res.json()["status"] == "pending_approval"
        arun_id = eph_res.json()["action_run_id"]

        approved = tc.post(
            f"/api/v1/idp/action-runs/{arun_id}/approve",
            headers=h,
            json={"comment": "Approved for load test"},
        )
        assert approved.status_code == 200
        assert approved.json()["status"] == "succeeded"
        assert approved.json()["outputs"]["entity"]["identifier"] == "ephemeral-pr-999"

        # 5. Self-Service Scaffold launches a real DurableRunRecord
        scaf = tc.post(
            "/api/v1/idp/actions/act-scaffold-service/execute",
            headers=h,
            json={
                "inputs": {
                    "identifier": "ledger-sync-svc",
                    "title": "Ledger Sync Service",
                    "team": "payments-core",
                    "language": "python",
                    "tier": "tier-2",
                }
            },
        )
        assert scaf.status_code == 201
        linked_run_id = scaf.json()["linked_run_id"]
        assert linked_run_id is not None
        assert tc.get(f"/api/v1/runs/{linked_run_id}", headers=h).status_code == 200

        # 6. Event Automation live TTL cleanup removes seeded stale ephemeral env
        trig = tc.post("/api/v1/idp/automations/auto-ttl-cleanup/trigger", headers=h)
        assert trig.status_code == 200
        assert "ephemeral-pr-389-stale" in trig.json()["affected_entities"]
        assert trig.json()["automation"]["run_count"] == 1


@pytest.mark.unit
def test_w12_dashboards_ai_widget_integrations_spotlight_my_work_and_mcp(tmp_path: Path) -> None:
    """Dashboards AI widget, Ocean JQ mapping sync, Spotlight, My Work & MCP tools work E2E."""
    app = _make_app(tmp_path)
    with TestClient(app) as tc:
        h = {"X-API-Key": "key-admin"}

        # 1. AI Natural-Language Widget Builder attaches new widget to dashboard
        dashes = tc.get("/api/v1/idp/dashboards", headers=h).json()
        assert dashes["count"] >= 3
        dash_id = dashes["dashboards"][0]["dashboard_id"]
        before_count = len(dashes["dashboards"][0]["widgets"])

        ai_w = tc.post(
            "/api/v1/idp/dashboards/ai-widget",
            headers=h,
            json={
                "prompt": "Show donut chart of AI Agent Governance scorecard",
                "dashboard_id": dash_id,
            },
        )
        assert ai_w.status_code == 200
        assert ai_w.json()["widget"]["type"] == "scorecard_donut"
        assert len(ai_w.json()["dashboard"]["widgets"]) == before_count + 1

        # 2. Ocean-Style Integration Mapping Test & Live Sync into Catalog
        test_map = tc.post(
            "/api/v1/idp/integrations/int-k8s-ocean/test-mapping",
            headers=h,
            json={},
        ).json()
        assert test_map["valid"] is True
        assert test_map["entities"][0]["identifier"] == "notification-dispatcher"

        synced = tc.post("/api/v1/idp/integrations/int-k8s-ocean/sync", headers=h)
        assert synced.status_code == 200
        assert "notification-dispatcher" in synced.json()["synced_identifiers"]
        assert (
            tc.get("/api/v1/idp/entities/service/notification-dispatcher", headers=h).status_code
            == 200
        )

        # 3. Global Spotlight Search & 'My Work' HITL Inbox
        spot = tc.get("/api/v1/idp/spotlight?q=payments", headers=h).json()
        assert spot["total"] >= 1
        assert len(spot["groups"]["Entities"]) >= 1

        my_work = tc.get("/api/v1/idp/my-work", headers=h).json()
        assert my_work["counts"]["catalog_services"] >= 3
        assert my_work["counts"]["expired_ttls"] >= 1

        # 4. Context Lake MCP Tools registered on MCPGateway
        mcp_tools = tc.post(
            "/api/v1/mcp",
            headers=h,
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        ).json()
        tool_names = [t["name"] for t in mcp_tools["result"]["tools"]]
        assert "catalog.search_entities" in tool_names
        assert "catalog.get_scorecards" in tool_names

        # 5. Co-Pilot intents for Catalog, Scorecards, Self-Service & Automations
        sess = tc.post(
            "/api/v1/copilot/sessions", headers=h, json={"active_route": "/software-catalog"}
        ).json()
        sid = sess["session_id"]
        for msg, route in (
            ("Mostre os blueprints do Context Lake", "/software-catalog"),
            ("Como atingir Gold no Scorecard?", "/scorecards"),
            ("Criar ambiente efêmero self-service com TTL", "/self-service"),
            ("Configurar automação e exporter Ocean JQ", "/automations"),
        ):
            r = tc.post(
                f"/api/v1/copilot/sessions/{sid}/messages", headers=h, json={"message": msg}
            )
            assert r.status_code == 200
            assert route in r.text

    for rel in (
        "web/src/components/SpotlightModal.tsx",
        "web/src/app/software-catalog/page.tsx",
        "web/src/app/software-catalog/[blueprint]/[identifier]/page.tsx",
        "web/src/app/blueprints/page.tsx",
        "web/src/app/scorecards/page.tsx",
        "web/src/app/self-service/page.tsx",
        "web/src/app/automations/page.tsx",
        "web/src/app/integrations/page.tsx",
        "web/src/app/dashboards/page.tsx",
    ):
        assert (REPO_ROOT / rel).exists(), f"Missing frontend IDP screen: {rel}"
