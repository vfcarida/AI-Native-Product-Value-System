"""Live PostgreSQL 16 Row-Level Security (RLS) Integration Suite (Wave 14 / v5.5.0).

Runs against a real PostgreSQL 16 + pgvector instance (e.g. GitHub Actions
``real-infra-integration`` service container after ``alembic upgrade head``).
Automatically skips in offline/SQLite-only runs when ``DATABASE_URL`` is not PostgreSQL.

Crucially, this test creates a dedicated **non-superuser** database role
(``NOBYPASSRLS``) so PostgreSQL's kernel-level RLS policies are genuinely enforced
(superusers bypass RLS in PostgreSQL).
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from urllib.parse import urlparse, urlunparse

import pytest

from product_value_system.context_graph.models import EdgeType, GraphEdge, GraphNode, NodeType
from product_value_system.feature_flags.sqlite_store import DeferredPostgresFlagRepository
from product_value_system.persistence.delivery_store import (
    ProductOutcomeRecord,
    ProductSpecRecord,
    WorkItemRecord,
)
from product_value_system.persistence.idp_models import (
    AutomationRecord,
    BlueprintRecord,
    CatalogEntityRecord,
    ScorecardRecord,
    SelfServiceActionRecord,
)
from product_value_system.persistence.postgres import PostgresDatabase
from product_value_system.persistence.postgres_idp_graph_stores import (
    PostgresContextGraphStore,
    PostgresIDPStore,
)
from product_value_system.persistence.postgres_product_delivery_stores import (
    PostgresDeliveryStore,
    PostgresProductPlatformStore,
)
from product_value_system.persistence.product_store import (
    InitiativeRecord,
    ProductMemoryRecord,
)

PG_URL = os.environ.get("DATABASE_URL", "").strip()
IS_POSTGRES = PG_URL.startswith(("postgresql://", "postgres://"))

WAVE10_TO_12_RLS_TABLES: tuple[str, ...] = (
    "context_graph_nodes",
    "context_graph_edges",
    "green_lane_decisions",
    "review_finding_feedback",
    "initiatives",
    "product_memories",
    "discovery_artifacts",
    "simulation_sessions",
    "product_experiments",
    "copilot_sessions",
    "copilot_messages",
    "work_items",
    "product_specs",
    "product_adrs",
    "product_outcomes",
    "idp_blueprints",
    "idp_entities",
    "idp_scorecards",
    "idp_campaigns",
    "idp_actions",
    "idp_action_runs",
    "idp_automations",
    "idp_dashboards",
    "idp_integrations",
)

pytestmark = [
    pytest.mark.skipif(not IS_POSTGRES, reason="Requires live PostgreSQL 16 DATABASE_URL"),
]


def _build_role_dsn(admin_dsn: str, username: str, password: str) -> str:
    parsed = urlparse(admin_dsn)
    host = parsed.hostname or "localhost"
    port = f":{parsed.port}" if parsed.port else ""
    netloc = f"{username}:{password}@{host}{port}"
    return urlunparse(parsed._replace(netloc=netloc))


@pytest.mark.asyncio
async def test_postgres16_alembic013_rls_metadata_and_cross_tenant_isolation() -> None:
    """Prove kernel-level PostgreSQL 16 RLS isolation across all 24 Wave 10–12 tables."""
    admin_db = PostgresDatabase.from_env(dsn=PG_URL)
    await admin_db.initialize()
    rls_role = "pvs_rls_non_super"
    rls_pass = "pvs-rls-test-local"

    try:
        # 1. Verify pg_class.relrowsecurity=true and policy presence for all 24 tables
        cls_rows = await admin_db.fetch(
            "SELECT relname, relrowsecurity FROM pg_class "
            "WHERE relname = ANY($1::text[]) AND relkind = 'r'",
            list(WAVE10_TO_12_RLS_TABLES),
        )
        rls_flags = {str(r["relname"]): bool(r["relrowsecurity"]) for r in cls_rows}
        for tbl in WAVE10_TO_12_RLS_TABLES:
            assert rls_flags.get(tbl) is True, f"Table {tbl} missing ENABLE ROW LEVEL SECURITY"

        pol_rows = await admin_db.fetch(
            "SELECT tablename, policyname FROM pg_policies WHERE tablename = ANY($1::text[])",
            list(WAVE10_TO_12_RLS_TABLES),
        )
        pol_map = {str(r["tablename"]): str(r["policyname"]) for r in pol_rows}
        for tbl in WAVE10_TO_12_RLS_TABLES:
            assert pol_map.get(tbl) == f"{tbl}_tenant_isolation"

        # 2. Provision a non-superuser role (NOBYPASSRLS) to enforce real RLS
        await admin_db.execute(
            f"""
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{rls_role}') THEN
                    CREATE ROLE {rls_role} LOGIN PASSWORD '{rls_pass}' NOSUPERUSER NOBYPASSRLS;
                END IF;
            END$$;
            """
        )
        await admin_db.execute(f"GRANT USAGE ON SCHEMA public TO {rls_role}")
        await admin_db.execute(
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {rls_role}"
        )
        await admin_db.execute(
            f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {rls_role}"
        )
    finally:
        await admin_db.close()

    # 3. Connect as non-superuser and prove Tenant B cannot read or mutate Tenant A rows
    app_dsn = _build_role_dsn(PG_URL, rls_role, rls_pass)
    app_db = PostgresDatabase.from_env(dsn=app_dsn)
    await app_db.initialize()
    try:
        prod = PostgresProductPlatformStore(app_db)
        deliv = PostgresDeliveryStore(app_db)
        idp = PostgresIDPStore(app_db)
        graph = PostgresContextGraphStore(app_db)

        await prod.upsert_initiative(
            InitiativeRecord(
                initiative_id="rls_init_a",
                tenant_id="tenant_a",
                product_name="AlphaPay",
                title="Secret Alpha Roadmap",
            )
        )
        await prod.upsert_memory(
            ProductMemoryRecord(
                memory_id="rls_mem_a",
                tenant_id="tenant_a",
                content="Alpha exclusive pricing insight",
                status="approved",
            )
        )
        await deliv.upsert_spec(
            ProductSpecRecord(spec_id="rls_spec_a", tenant_id="tenant_a", title="Alpha Spec")
        )
        await deliv.upsert_work_item(
            WorkItemRecord(item_id="rls_wi_a", tenant_id="tenant_a", title="Alpha Task")
        )
        await deliv.save_outcome(
            ProductOutcomeRecord(
                outcome_id="rls_out_a", tenant_id="tenant_a", metric_name="Alpha Lift"
            )
        )
        await idp.upsert_blueprint(
            BlueprintRecord(blueprint_id="rls_bp_a", tenant_id="tenant_a", title="Alpha Service")
        )
        await idp.upsert_entity(
            CatalogEntityRecord(
                entity_id="tenant_a:rls_bp_a:alpha-svc",
                tenant_id="tenant_a",
                blueprint_id="rls_bp_a",
                identifier="alpha-svc",
                title="Alpha Core",
            )
        )
        await idp.upsert_scorecard(
            ScorecardRecord(
                scorecard_id="rls_sc_a",
                tenant_id="tenant_a",
                blueprint_id="rls_bp_a",
                title="Alpha Readiness",
            )
        )
        await idp.upsert_action(
            SelfServiceActionRecord(
                action_id="rls_act_a",
                tenant_id="tenant_a",
                identifier="alpha_scale",
                title="Alpha Scale",
            )
        )
        await idp.upsert_automation(
            AutomationRecord(automation_id="rls_auto_a", tenant_id="tenant_a", title="Alpha Auto")
        )
        await graph.upsert_nodes(
            [
                GraphNode(
                    node_id="rls_node_a",
                    tenant_id="tenant_a",
                    node_type=NodeType.MODULE,
                    name="alpha.py",
                    path="src/alpha.py",
                    updated_at=datetime.now(UTC),
                )
            ]
        )
        await graph.upsert_edges(
            [
                GraphEdge(
                    edge_id="rls_edge_a",
                    tenant_id="tenant_a",
                    source_id="rls_node_a",
                    target_id="rls_node_a",
                    edge_type=EdgeType.IMPORTS,
                )
            ]
        )

        # Unfiltered SELECT under Tenant B session MUST return zero Tenant A rows!
        for tbl in (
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
            "context_graph_nodes",
            "context_graph_edges",
        ):
            leaked = await app_db.fetch_for_tenant(
                "tenant_b", f"SELECT * FROM {tbl} WHERE tenant_id = 'tenant_a'"
            )
            assert leaked == [], f"RLS leakage detected on {tbl} for tenant_b!"

        # Cross-tenant DELETE from Tenant B must affect 0 rows
        await app_db.execute_for_tenant(
            "tenant_b", "DELETE FROM initiatives WHERE initiative_id = $1", "rls_init_a"
        )
        still_present = await prod.get_initiative("rls_init_a", tenant_id="tenant_a")
        assert still_present is not None
        assert still_present.title == "Secret Alpha Roadmap"

        # Verify DeferredPostgresFlagRepository works against live PostgreSQL 16
        flag_repo = DeferredPostgresFlagRepository(app_db)
        await flag_repo.initialize()
        assert await flag_repo.ping() is True
    finally:
        await app_db.close()
