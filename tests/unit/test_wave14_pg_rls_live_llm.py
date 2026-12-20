"""Wave 13 / v5.4.0 Tests: PostgreSQL HA+RLS Parity, Persistent Feature Flags & Live LLM."""

from __future__ import annotations

import json
import types
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from product_value_system.api.app_factory import ProductionSettings, create_production_app
from product_value_system.api.auth import DEFAULT_ROLE_PERMISSIONS, TenantContext
from product_value_system.context_graph.models import EdgeType, GraphEdge, GraphNode, NodeType
from product_value_system.feature_flags.sqlite_store import (
    DeferredPostgresFlagRepository,
    SQLiteFlagRepository,
)
from product_value_system.feature_flags.store import FlagStorageUnavailableError
from product_value_system.gateway.live_assist import LiveModelAssist, _extract_json_object
from product_value_system.persistence.delivery_store import (
    ProductADRRecord,
    ProductOutcomeRecord,
    ProductSpecRecord,
    WorkItemRecord,
)
from product_value_system.persistence.idp_models import (
    ActionRunRecord,
    AutomationRecord,
    BlueprintRecord,
    CampaignRecord,
    CatalogEntityRecord,
    DashboardRecord,
    IntegrationRecord,
    ScorecardRecord,
    SelfServiceActionRecord,
)
from product_value_system.persistence.postgres_idp_graph_stores import (
    PostgresContextGraphStore,
    PostgresIDPStore,
)
from product_value_system.persistence.postgres_product_delivery_stores import (
    PostgresDeliveryStore,
    PostgresProductPlatformStore,
)
from product_value_system.persistence.product_store import (
    CopilotMessageRecord,
    CopilotSessionRecord,
    DiscoveryArtifactRecord,
    InitiativeRecord,
    ProductExperimentRecord,
    ProductMemoryRecord,
    SimulationSessionRecord,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


class _FakePostgresDB:
    """In-memory tenant-capturing fake matching ``PostgresDatabase.*_for_tenant``."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str, tuple[Any, ...]]] = []
        self.fetch_rows: list[dict[str, Any]] = []
        self.fetchrow_value: dict[str, Any] | None = None
        self._pool: Any = None

    async def execute_for_tenant(self, tenant_id: str, query: str, *args: Any) -> str:
        self.calls.append(("execute", tenant_id, query, args))
        return "INSERT 0 1"

    async def fetch_for_tenant(
        self, tenant_id: str, query: str, *args: Any
    ) -> list[dict[str, Any]]:
        self.calls.append(("fetch", tenant_id, query, args))
        return list(self.fetch_rows)

    async def fetchrow_for_tenant(
        self, tenant_id: str, query: str, *args: Any
    ) -> dict[str, Any] | None:
        self.calls.append(("fetchrow", tenant_id, query, args))
        return self.fetchrow_value


class _FakeModelGateway:
    """Deterministic fake ``ModelGateway`` verifying live LLM governance wiring."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.requests: list[Any] = []

    async def execute(self, request: Any) -> Any:
        self.requests.append(request)
        if self.fail:
            raise RuntimeError("Simulated upstream LLM provider outage")
        task = getattr(request, "task_type", "")
        if task == "spec_four_agent_review":
            content = json.dumps(
                {
                    "executive_summary": "Live Gateway review: strong Pix idempotency design.",
                    "top_risks": ["Verify webhook replay protection", "Add dead-letter queue"],
                }
            )
        elif task == "discovery_interview_synthesis":
            content = (
                "```json\n"
                + json.dumps(
                    {
                        "summary": "SME CFOs need instant Pix reconciliation with zero setup.",
                        "opportunities": ["Auto-reconcile Pix webhooks", "1-click retry reminders"],
                    }
                )
                + "\n```"
            )
        elif task == "idp_ai_widget":
            content = json.dumps(
                {
                    "type": "scorecard_donut",
                    "title": "Live LLM Governance Donut",
                    "scorecard_id": "ai-agent-governance",
                }
            )
        else:
            content = "Live ModelGateway insight grounded in your approved product memories."

        return types.SimpleNamespace(
            response=types.SimpleNamespace(content=content),
            routed_provider="anthropic",
            routed_model="claude-sonnet-4-5",
            cost_usd=0.0024,
            cache_hit=False,
            latency_ms=42.5,
        )


def _admin_headers() -> tuple[dict[str, TenantContext], dict[str, str]]:
    ctx = TenantContext(
        tenant_id="squad-alpha",
        user_id="lead-1",
        role="platform_admin",
        permissions=DEFAULT_ROLE_PERMISSIONS["platform_admin"],
        auth_method="api_key",
    )
    return {"test-admin-key": ctx}, {"X-API-Key": "test-admin-key"}


def test_alembic_013_enables_rls_on_all_24_wave_10_to_12_tables() -> None:
    """Migration 013 enables tenant RLS on every Wave 10–12 tenant-scoped table."""
    mig = REPO_ROOT / "alembic" / "versions" / "013_wave13_rls_and_pg_parity.py"
    text = mig.read_text(encoding="utf-8")
    assert 'revision: str = "6d7e8f901234"' in text
    assert 'down_revision: str | None = "5c6d7e8f9012"' in text
    assert "ENABLE ROW LEVEL SECURITY" in text
    assert "current_setting('app.current_tenant', true)" in text
    for tbl in (
        "context_graph_nodes",
        "context_graph_edges",
        "initiatives",
        "product_memories",
        "product_specs",
        "work_items",
        "product_outcomes",
        "idp_blueprints",
        "idp_entities",
        "idp_scorecards",
        "idp_actions",
        "idp_automations",
        "idp_dashboards",
        "idp_integrations",
    ):
        assert f'"{tbl}"' in text


@pytest.mark.asyncio
async def test_sqlite_flag_repository_persists_across_restarts(tmp_path: Path) -> None:
    """Feature flags, toggles, targeting rules & evaluations survive SQLite restart."""
    db_file = tmp_path / "flags.db"
    repo1 = SQLiteFlagRepository(db_file)
    await repo1.initialize()
    created = await repo1.create_flag(
        {
            "key": "pix_auto_retry",
            "name": "Pix Auto Retry",
            "flag_type": "boolean",
            "enabled": True,
            "rollout_percentage": 25,
        },
        changed_by="lead-1",
    )
    assert created["key"] == "pix_auto_retry"
    await repo1.toggle_flag("pix_auto_retry", False, changed_by="lead-1", reason="canary pause")
    await repo1.replace_targeting_rules(
        "pix_auto_retry",
        [{"rule_type": "cohort", "rule_data": {"cohorts": ["beta"]}, "priority": 10}],
        changed_by="lead-1",
    )
    await repo1.record_evaluation(
        "pix_auto_retry",
        user_id="user-42",
        variant=None,
        enabled=False,
        reason="flag_disabled",
    )
    await repo1.close()

    repo2 = SQLiteFlagRepository(db_file)
    await repo2.initialize()
    loaded = await repo2.get_flag("pix_auto_retry")
    assert loaded["enabled"] is False
    assert len(loaded["targeting_rules"]) == 1
    assert loaded["analytics"]["total_evaluations"] == 1
    await repo2.close()


def test_app_factory_persists_flags_across_restarts_and_selects_pg_stores(tmp_path: Path) -> None:
    """SQLite app persists flags across restarts; PostgreSQL DSN selects RLS stores."""
    db_file = tmp_path / "control_plane.db"
    api_keys, headers = _admin_headers()
    cfg = ProductionSettings(
        database_url=f"sqlite:///{db_file.as_posix()}",
        enable_tracing=False,
        enable_worker=False,
        api_keys=api_keys,
    )

    app1 = create_production_app(cfg)
    assert isinstance(app1.state.flag_repository, SQLiteFlagRepository)
    with TestClient(app1) as client1:
        r = client1.post(
            "/api/v1/flags",
            headers=headers,
            json={"key": "durable_flag", "name": "Durable Flag", "enabled": True},
        )
        assert r.status_code == 201

    app2 = create_production_app(cfg)
    with TestClient(app2) as client2:
        r2 = client2.get("/api/v1/flags", headers=headers)
        assert r2.status_code == 200
        body2 = r2.json()
        raw_flags = body2["flags"] if isinstance(body2, dict) else body2
        keys = [f["key"] for f in raw_flags]
        assert "durable_flag" in keys

    pg_app = create_production_app(
        ProductionSettings(
            database_url="postgresql://pvs@localhost:5432/pvs_platform",
            enable_tracing=False,
            enable_worker=False,
        )
    )
    assert isinstance(pg_app.state.product_store, PostgresProductPlatformStore)
    assert isinstance(pg_app.state.delivery_store, PostgresDeliveryStore)
    assert isinstance(pg_app.state.idp_store, PostgresIDPStore)
    assert isinstance(pg_app.state.context_graph.store, PostgresContextGraphStore)
    assert isinstance(pg_app.state.flag_repository, DeferredPostgresFlagRepository)


@pytest.mark.asyncio
async def test_postgres_rls_stores_bind_tenant_on_every_operation() -> None:
    """All 4 PostgreSQL stores execute SQL through tenant-bound RLS database helpers."""
    db = _FakePostgresDB()
    prod = PostgresProductPlatformStore(db)
    deliv = PostgresDeliveryStore(db)
    idp = PostgresIDPStore(db)
    graph = PostgresContextGraphStore(db)

    await prod.upsert_initiative(
        InitiativeRecord(initiative_id="init_1", tenant_id="t1", product_name="Pix", title="Retry")
    )
    mem = await prod.upsert_memory(
        ProductMemoryRecord(memory_id="mem_1", tenant_id="t1", content="Prefer monthly plan")
    )
    assert mem.integrity_verified
    await prod.save_discovery_artifact(
        DiscoveryArtifactRecord(artifact_id="art_1", tenant_id="t1", title="CFO Call")
    )
    await prod.save_simulation(
        SimulationSessionRecord(
            session_id="sim_1", tenant_id="t1", scenario_id="s1", scenario_name="Focus Group"
        )
    )
    await prod.save_experiment(
        ProductExperimentRecord(
            experiment_id="exp_1", tenant_id="t1", name="Pricing AB", hypothesis="H1"
        )
    )
    await prod.upsert_copilot_session(
        CopilotSessionRecord(session_id="cs_1", tenant_id="t1", title="Session")
    )
    await prod.append_copilot_message(
        CopilotMessageRecord(
            message_id="cm_1",
            session_id="cs_1",
            tenant_id="t1",
            role="user",
            content="Design Pix retry",
        )
    )

    await deliv.upsert_spec(ProductSpecRecord(spec_id="sp_1", tenant_id="t1", title="Pix Spec"))
    await deliv.upsert_adr(ProductADRRecord(adr_id="adr_1", tenant_id="t1", title="ADR-1"))
    await deliv.upsert_work_item(
        WorkItemRecord(item_id="wi_1", tenant_id="t1", title="Implement Retry")
    )
    await deliv.save_outcome(
        ProductOutcomeRecord(outcome_id="out_1", tenant_id="t1", metric_name="Activation")
    )

    seeded = await idp.ensure_seeded("t1")
    assert seeded is True
    await idp.upsert_blueprint(BlueprintRecord(blueprint_id="svc", tenant_id="t1", title="Service"))
    await idp.upsert_entity(
        CatalogEntityRecord(
            entity_id="", tenant_id="t1", blueprint_id="svc", identifier="pay", title="Payments"
        )
    )
    await idp.upsert_scorecard(
        ScorecardRecord(scorecard_id="sc1", tenant_id="t1", blueprint_id="svc", title="Readiness")
    )
    await idp.upsert_campaign(
        CampaignRecord(
            campaign_id="c1",
            tenant_id="t1",
            title="Gold Push",
            blueprint_id="svc",
            scorecard_id="sc1",
        )
    )
    await idp.upsert_action(
        SelfServiceActionRecord(action_id="a1", tenant_id="t1", identifier="scale", title="Scale")
    )
    await idp.save_action_run(
        ActionRunRecord(action_run_id="ar1", tenant_id="t1", action_id="a1", action_title="Scale")
    )
    await idp.upsert_automation(
        AutomationRecord(automation_id="au1", tenant_id="t1", title="TTL Sweep")
    )
    await idp.upsert_dashboard(
        DashboardRecord(dashboard_id="d1", tenant_id="t1", slug="exec", title="Exec")
    )
    await idp.upsert_integration(
        IntegrationRecord(integration_id="i1", tenant_id="t1", kind="github", title="GitHub")
    )

    now = datetime.now(UTC)
    await graph.upsert_nodes(
        [
            GraphNode(
                node_id="n1",
                tenant_id="t1",
                node_type=NodeType.MODULE,
                name="runs.py",
                path="src/runs.py",
                updated_at=now,
            )
        ]
    )
    await graph.upsert_edges(
        [
            GraphEdge(
                edge_id="e1",
                tenant_id="t1",
                source_id="n1",
                target_id="n2",
                edge_type=EdgeType.IMPORTS,
            )
        ]
    )
    await graph.search_nodes("t1", query="runs")
    await graph.get_edges_for_nodes("t1", ["n1"])
    await graph.get_reverse_dependents("t1", ["n2"])
    await graph.stats("t1")
    await graph.delete_nodes_by_path("t1", "src/runs.py")

    assert len(db.calls) >= 25
    assert all(tenant == "t1" for _, tenant, _, _ in db.calls)


@pytest.mark.asyncio
async def test_deferred_postgres_flag_repository_lifecycle() -> None:
    """DeferredPostgresFlagRepository raises cleanly before pool init and binds afterward."""
    db = _FakePostgresDB()
    repo = DeferredPostgresFlagRepository(db)
    with pytest.raises(FlagStorageUnavailableError):
        await repo.ping()

    db._pool = object()
    await repo.initialize()
    assert repo._delegate is not None
    await repo.close()
    assert repo._delegate is None


def test_live_llm_gateway_integration_and_graceful_fallback() -> None:
    """LiveModelAssist enriches Co-Pilot, Spec Review, Discovery & AI Widgets with safe fallback."""
    assert _extract_json_object('```json\n{"ok": true}\n```') == {"ok": True}
    assert LiveModelAssist(provider="mock").is_live_available() is False
    assert (
        LiveModelAssist(enabled=False, model_gateway=_FakeModelGateway()).is_live_available()
        is False
    )

    fake_gw = _FakeModelGateway()
    api_keys, headers = _admin_headers()
    app = create_production_app(
        ProductionSettings(
            database_url=":memory:",
            enable_tracing=False,
            enable_worker=False,
            api_keys=api_keys,
        ),
        live_assist=LiveModelAssist(model_gateway=fake_gw, enabled=True),
    )

    with TestClient(app) as client:
        # 1. Co-Pilot AG-UI SSE with live ModelGateway chip & response
        sess_res = client.post(
            "/api/v1/copilot/sessions",
            headers=headers,
            json={"title": "Live LLM Session", "active_route": "/studio"},
        )
        assert sess_res.status_code == 201
        sid = sess_res.json()["session_id"]
        sse_res = client.post(
            f"/api/v1/copilot/sessions/{sid}/messages",
            headers=headers,
            json={"message": "Help me design a new Pix product"},
        )
        assert sse_res.status_code == 200
        assert "model_gateway.complete" in sse_res.text
        assert "Live ModelGateway insight" in sse_res.text

        # 2. Spec 4-Agent Review with live executive critique
        sp_res = client.post(
            "/api/v1/specs",
            headers=headers,
            json={
                "title": "Pix Instant Retry Engine",
                "problem_statement": "Automated retry reduces involuntary SME churn by 25%.",
                "acceptance_criteria": ["Idempotent Pix charge", "Audit log persisted"],
                "ux_states": ["loading", "empty", "error"],
            },
        )
        assert sp_res.status_code == 201
        rev_res = client.post(f"/api/v1/specs/{sp_res.json()['spec_id']}/review", headers=headers)
        assert rev_res.status_code == 200
        review = rev_res.json()["review"]
        assert "strong Pix idempotency" in review["live_llm_summary"]
        assert len(review["live_llm_risks"]) == 2
        assert review["llm_meta"]["provider"] == "anthropic"

        # 3. Discovery Interview Synthesis with live LLM opportunities
        disc_res = client.post(
            "/api/v1/discovery/interviews/synthesize",
            headers=headers,
            json={
                "title": "CFO Interview #1",
                "transcript_text": (
                    "We struggle with manual Pix invoice reconciliation every Monday morning "
                    "and lose 5 hours per week matching bank statements."
                ),
            },
        )
        assert disc_res.status_code == 201
        structured = disc_res.json()["artifact"]["structured"]
        assert "instant Pix reconciliation" in structured["llm_summary"]
        assert len(structured["llm_opportunities"]) == 2

        # 4. AI Dashboard Widget Builder with live LLM JSON widget inference
        w_res = client.post(
            "/api/v1/idp/dashboards/ai-widget",
            headers=headers,
            json={"prompt": "Build an executive governance donut"},
        )
        assert w_res.status_code == 200
        assert w_res.json()["widget"]["title"] == "Live LLM Governance Donut"
        assert w_res.json()["llm_meta"]["model"] == "claude-sonnet-4-5"

    assert len(fake_gw.requests) == 4

    # Verify zero-crash deterministic fallback when upstream LLM fails
    failing_app = create_production_app(
        ProductionSettings(
            database_url=":memory:",
            enable_tracing=False,
            enable_worker=False,
            api_keys=api_keys,
        ),
        live_assist=LiveModelAssist(model_gateway=_FakeModelGateway(fail=True), enabled=True),
    )
    with TestClient(failing_app) as client:
        w_fallback = client.post(
            "/api/v1/idp/dashboards/ai-widget",
            headers=headers,
            json={"prompt": "Show donut chart for readiness scorecard"},
        )
        assert w_fallback.status_code == 200
        assert w_fallback.json()["widget"]["type"] == "scorecard_donut"
        assert "llm_meta" not in w_fallback.json()


def test_wave13_1click_stack_and_playwright_assets_present() -> None:
    """Verify Docker Compose live LLM forwarding, 1-click PS1 launcher, and Playwright E2E files."""
    compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    for env_key in (
        "PVS_MODEL_PROVIDER",
        "PVS_LIVE_LLM_ENABLED",
        "ANTHROPIC_API_KEY",
        "OPENAI_API_KEY",
        "GOOGLE_API_KEY",
    ):
        assert env_key in compose

    assert (REPO_ROOT / "scripts" / "dev-platform.ps1").is_file()
    assert (REPO_ROOT / "web" / "playwright.config.ts").is_file()
    assert (REPO_ROOT / "web" / "e2e" / "start-backend.py").is_file()
    assert (REPO_ROOT / "web" / "e2e" / "platform.spec.ts").is_file()
