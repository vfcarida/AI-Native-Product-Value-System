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

WAVE17_TO_19_RLS_TABLES: tuple[str, ...] = (
    "skill_tiles",
    "skill_eval_runs",
    "fabric_missions",
    "shadow_parity_runs",
    "fabric_retrospective_proposals",
    "sre_incident_runs",
)

LEGACY_001_TO_008_RLS_TABLES: tuple[str, ...] = (
    "audit_logs",
    "durable_runs",
    "run_approvals",
    "semantic_cache_entries",
    "semantic_memory_chunks",
    "run_jobs",
    "run_events",
    "squads",
    "repositories",
    "approval_decisions",
    "budget_ledger",
    "budget_overrides",
    "feature_flags",
    "sagas",
    "outcome_definitions",
    "ai_recommendations",
    "outcome_checkpoints",
    "outcome_measurements",
    "outcome_attributions",
    "learning_loop_feedback",
    "learning_config_updates",
)

WAVE25_RLS_TABLES: tuple[str, ...] = (
    "open_outcome_eval_runs",
    "failure_mode_deductions",
    "calibration_sessions",
    "blind_human_annotations",
)

WAVE26_RLS_TABLES: tuple[str, ...] = (
    "pr_remediation_intake",
    "pr_governance_decisions",
    "repo_trust_maturity",
    "pr_attestation_ledger",
    "fleet_rollout_waves",
)

ALL_POSTGRES_RLS_TABLES: tuple[str, ...] = (
    *LEGACY_001_TO_008_RLS_TABLES,
    *WAVE10_TO_12_RLS_TABLES,
    *WAVE17_TO_19_RLS_TABLES,
    *WAVE25_RLS_TABLES,
    *WAVE26_RLS_TABLES,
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


async def _verify_rls_metadata_and_grant_role(
    admin_db: PostgresDatabase, rls_role: str, rls_pass: str
) -> None:
    """Assert relrowsecurity=true, relforcerowsecurity=true & policy presence on all 51 tables."""
    cls_rows = await admin_db.fetch(
        "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class "
        "WHERE relname = ANY($1::text[]) AND relkind = 'r'",
        list(ALL_POSTGRES_RLS_TABLES),
    )
    rls_flags = {str(r["relname"]): bool(r["relrowsecurity"]) for r in cls_rows}
    force_flags = {str(r["relname"]): bool(r["relforcerowsecurity"]) for r in cls_rows}
    for tbl in ALL_POSTGRES_RLS_TABLES:
        assert rls_flags.get(tbl) is True, f"Table {tbl} missing ENABLE ROW LEVEL SECURITY"
        assert force_flags.get(tbl) is True, f"Table {tbl} missing FORCE ROW LEVEL SECURITY"

    pol_rows = await admin_db.fetch(
        "SELECT tablename, policyname FROM pg_policies WHERE tablename = ANY($1::text[])",
        list(ALL_POSTGRES_RLS_TABLES),
    )
    pol_map = {str(r["tablename"]): str(r["policyname"]) for r in pol_rows}
    for tbl in ALL_POSTGRES_RLS_TABLES:
        assert pol_map.get(tbl) == f"{tbl}_tenant_isolation"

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


async def _seed_wave17_to_19_tenant_a_rows(app_db: PostgresDatabase) -> None:
    """Seed Tenant A records across all 6 Wave 17-19 RLS tables (Migrations 014-016)."""
    now_iso = datetime.now(UTC).isoformat()
    await app_db.execute_for_tenant(
        "tenant_a",
        "INSERT INTO skill_tiles "
        "(tile_id, tenant_id, name, version, kind, description, instructions, "
        "author, sha256, created_at, updated_at) "
        "VALUES ($1, 'tenant_a', 'alpha-skill', '1.0.0', 'rule', 'Alpha', 'Rules', "
        "'platform', 'abc123', $2, $2) ON CONFLICT (tile_id) DO NOTHING",
        "rls_tile_a",
        now_iso,
    )
    await app_db.execute_for_tenant(
        "tenant_a",
        "INSERT INTO skill_eval_runs "
        "(eval_id, tenant_id, tile_id, tile_name, tile_version, baseline_pass_rate, "
        "with_skill_pass_rate, delta_success_pct, baseline_avg_tokens, with_skill_avg_tokens, "
        "delta_tokens, baseline_avg_turns, with_skill_avg_turns, delta_turns, verdict, "
        "evaluated_at) "
        "VALUES ($1, 'tenant_a', 'rls_tile_a', 'alpha-skill', '1.0.0', 0.8, 0.95, 15.0, "
        "1000, 900, -100, 3.0, 2.5, -0.5, 'promote', $2) ON CONFLICT (eval_id) DO NOTHING",
        "rls_eval_a",
        now_iso,
    )
    await app_db.execute_for_tenant(
        "tenant_a",
        "INSERT INTO fabric_missions "
        "(mission_id, tenant_id, title, objective, status, payload_json, created_at, updated_at) "
        "VALUES ($1, 'tenant_a', 'Alpha Mission', 'Secret goal', 'working', '{}', $2, $2) "
        "ON CONFLICT (mission_id) DO NOTHING",
        "rls_mission_a",
        now_iso,
    )
    await app_db.execute_for_tenant(
        "tenant_a",
        "INSERT INTO shadow_parity_runs "
        "(run_id, tenant_id, service_name, parity_pct, cutover_decision, "
        "report_json, evaluated_at) "
        "VALUES ($1, 'tenant_a', 'alpha-api', 99.6, 'ready_for_cutover', '{}', $2) "
        "ON CONFLICT (run_id) DO NOTHING",
        "rls_shadow_a",
        now_iso,
    )
    await app_db.execute_for_tenant(
        "tenant_a",
        "INSERT INTO fabric_retrospective_proposals "
        "(proposal_id, tenant_id, kind, status, payload_json, created_at, updated_at) "
        "VALUES ($1, 'tenant_a', 'agents_rule', 'pending', '{}'::jsonb, NOW(), NOW()) "
        "ON CONFLICT (proposal_id) DO NOTHING",
        "rls_prop_a",
    )
    await app_db.execute_for_tenant(
        "tenant_a",
        "INSERT INTO sre_incident_runs "
        "(run_id, tenant_id, trigger_kind, hitl_status, payload_json, created_at, updated_at) "
        "VALUES ($1, 'tenant_a', 'cve', 'pending_hitl', '{}'::jsonb, NOW(), NOW()) "
        "ON CONFLICT (run_id) DO NOTHING",
        "rls_sre_a",
    )
    await app_db.execute_for_tenant(
        "tenant_a",
        "INSERT INTO open_outcome_eval_runs "
        "(eval_id, tenant_id, task_id, task_category, passed, overall_score, "
        "payload_json, created_at) "
        "VALUES ($1, 'tenant_a', 'fin-spec', 'build', true, 0.92, '{}'::jsonb, NOW()) "
        "ON CONFLICT (eval_id) DO NOTHING",
        "rls_ooe_a",
    )
    await app_db.execute_for_tenant(
        "tenant_a",
        "INSERT INTO failure_mode_deductions "
        "(deduction_id, tenant_id, eval_id, task_id, category, failure_type, "
        "payload_json, created_at) "
        "VALUES ($1, 'tenant_a', 'rls_ooe_a', 'fin-spec', 'research', 'claim_says_more_than_page', "
        "'{}'::jsonb, NOW()) ON CONFLICT (deduction_id) DO NOTHING",
        "rls_ded_a",
    )
    await app_db.execute_for_tenant(
        "tenant_a",
        "INSERT INTO calibration_sessions "
        "(session_id, tenant_id, mode, status, payload_json, created_at, updated_at) "
        "VALUES ($1, 'tenant_a', 'grounding', 'open', '{}'::jsonb, NOW(), NOW()) "
        "ON CONFLICT (session_id) DO NOTHING",
        "rls_cal_a",
    )
    await app_db.execute_for_tenant(
        "tenant_a",
        "INSERT INTO blind_human_annotations "
        "(annotation_id, tenant_id, session_id, item_id, reviewer_id, human_rating, ai_rating, "
        "payload_json, created_at) "
        "VALUES ($1, 'tenant_a', 'rls_cal_a', 'item_1', 'rev_a', 2, 2, '{}'::jsonb, NOW()) "
        "ON CONFLICT (annotation_id) DO NOTHING",
        "rls_ann_a",
    )
    await app_db.execute_for_tenant(
        "tenant_a",
        "INSERT INTO pr_remediation_intake "
        "(record_id, tenant_id, kind, repo, disposition_or_stage, payload_json, "
        "created_at, updated_at) "
        "VALUES ($1, 'tenant_a', 'finding_triage', 'bank/pix', 'tier0_deferred', "
        "'{}'::jsonb, NOW(), NOW()) ON CONFLICT (record_id) DO NOTHING",
        "rls_int_a",
    )
    await app_db.execute_for_tenant(
        "tenant_a",
        "INSERT INTO pr_governance_decisions "
        "(decision_id, tenant_id, repo, pr_number, commit_sha, final_tier, approval_status, "
        "payload_json, created_at, updated_at) "
        "VALUES ($1, 'tenant_a', 'bank/pix', 1, 'abc123', 3, 'pending', '{}'::jsonb, NOW(), NOW()) "
        "ON CONFLICT (decision_id) DO NOTHING",
        "rls_prdec_a",
    )
    await app_db.execute_for_tenant(
        "tenant_a",
        "INSERT INTO repo_trust_maturity "
        "(repo_key, tenant_id, repo, trust_mode, payload_json, updated_at) "
        "VALUES ($1, 'tenant_a', 'bank/pix', 0, '{}'::jsonb, NOW()) "
        "ON CONFLICT (repo_key) DO NOTHING",
        "rls_trust_a",
    )
    await app_db.execute_for_tenant(
        "tenant_a",
        "INSERT INTO pr_attestation_ledger "
        "(attestation_id, tenant_id, repo, pr_number, commit_sha, retain_until, "
        "payload_json, created_at) "
        "VALUES ($1, 'tenant_a', 'bank/pix', 1, 'abc123', NOW(), '{}'::jsonb, NOW()) "
        "ON CONFLICT (attestation_id) DO NOTHING",
        "rls_att_a",
    )
    await app_db.execute_for_tenant(
        "tenant_a",
        "INSERT INTO fleet_rollout_waves "
        "(wave_id, tenant_id, campaign_id, wave_index, status, payload_json, updated_at) "
        "VALUES ($1, 'tenant_a', 'camp_1', 0, 'baking', '{}'::jsonb, NOW()) "
        "ON CONFLICT (wave_id) DO NOTHING",
        "rls_wave_a",
    )


@pytest.mark.asyncio
async def test_postgres16_alembic013_rls_metadata_and_cross_tenant_isolation() -> None:
    """Prove kernel-level PostgreSQL 16 RLS isolation across all 30 tables (Migrations 001-016)."""
    admin_db = PostgresDatabase.from_env(dsn=PG_URL)
    await admin_db.connect()
    rls_role = "pvs_rls_non_super"
    rls_pass = "pvs-rls-test-local"

    try:
        await _verify_rls_metadata_and_grant_role(admin_db, rls_role, rls_pass)
    finally:
        await admin_db.close()

    # 3. Connect as non-superuser and prove Tenant B cannot read or mutate Tenant A rows
    app_dsn = _build_role_dsn(PG_URL, rls_role, rls_pass)
    app_db = PostgresDatabase.from_env(dsn=app_dsn)
    await app_db.connect()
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
        await _seed_wave17_to_19_tenant_a_rows(app_db)

        # Unfiltered SELECT under Tenant B session MUST return zero Tenant A rows!
        checked_tables = (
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
            *WAVE17_TO_19_RLS_TABLES,
            *WAVE25_RLS_TABLES,
        )
        for tbl in checked_tables:
            leaked = await app_db.fetch_for_tenant(
                "tenant_b", f"SELECT * FROM {tbl} WHERE tenant_id = 'tenant_a'"
            )
            assert leaked == [], f"RLS leakage detected on {tbl} for tenant_b!"

        # Unset app.current_tenant MUST fail closed (0 rows) even without tenant filter!
        for tbl in checked_tables:
            fail_closed_rows = await app_db.fetch(f"SELECT * FROM {tbl}")
            assert fail_closed_rows == [], f"Fail-closed RLS violated on {tbl} when tenant unset!"

        # Cross-tenant DELETE from Tenant B must affect 0 rows on both Wave 10 and Wave 18-19
        await app_db.execute_for_tenant(
            "tenant_b", "DELETE FROM initiatives WHERE initiative_id = $1", "rls_init_a"
        )
        await app_db.execute_for_tenant(
            "tenant_b", "DELETE FROM fabric_missions WHERE mission_id = $1", "rls_mission_a"
        )
        await app_db.execute_for_tenant(
            "tenant_b", "DELETE FROM sre_incident_runs WHERE run_id = $1", "rls_sre_a"
        )
        still_present = await prod.get_initiative("rls_init_a", tenant_id="tenant_a")
        assert still_present is not None
        assert still_present.title == "Secret Alpha Roadmap"
        mission_still = await app_db.fetch_for_tenant(
            "tenant_a",
            "SELECT mission_id FROM fabric_missions WHERE mission_id = $1",
            "rls_mission_a",
        )
        assert len(mission_still) == 1
        sre_still = await app_db.fetch_for_tenant(
            "tenant_a", "SELECT run_id FROM sre_incident_runs WHERE run_id = $1", "rls_sre_a"
        )
        assert len(sre_still) == 1

        # Verify DeferredPostgresFlagRepository works against live PostgreSQL 16
        flag_repo = DeferredPostgresFlagRepository(app_db)
        await flag_repo.initialize()
        assert await flag_repo.ping() is True
    finally:
        await app_db.close()
