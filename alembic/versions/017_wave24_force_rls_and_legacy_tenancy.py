"""Wave 24 (v7.0.0) — Enforce FORCE ROW LEVEL SECURITY & fail-closed tenancy across all tables.

Revision ID: ab1234567890
Revises: 9a0123456789
Create Date: 2026-12-23
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "ab1234567890"
down_revision: str | None = "9a0123456789"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# 10 legacy tables (Migrations 001, 006, 007, 008) receiving an explicit tenant_id column
_LEGACY_ADD_TENANT_COLUMN_TABLES: tuple[str, ...] = (
    "audit_logs",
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

# 21 newly RLS-hardened tables (Migrations 001-008) tracked by scripts/day2-ops-verify.py
_WAVE24_RLS_TABLES: tuple[str, ...] = (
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

# Tables in Migration 005 whose tenant partition key is squad_id rather than tenant_id
_SQUAD_KEYED_TABLES: frozenset[str] = frozenset(
    {"squads", "repositories", "budget_ledger", "budget_overrides"}
)

# Existing 30 tables from Migrations 013-016 upgraded to FORCE RLS + fail-closed NULLIF policy
_UPGRADED_EXISTING_TABLES: tuple[str, ...] = (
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
    "skill_tiles",
    "skill_eval_runs",
    "fabric_missions",
    "shadow_parity_runs",
    "fabric_retrospective_proposals",
    "sre_incident_runs",
)

# Tables that did NOT have RLS enabled prior to Migration 017 (disabled on downgrade)
_NEWLY_ENABLED_RLS_TABLES: tuple[str, ...] = (
    "audit_logs",
    "durable_runs",
    "run_approvals",
    "semantic_cache_entries",
    "semantic_memory_chunks",
    "squads",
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


def _apply_fail_closed_force_rls(table_name: str, column_name: str) -> None:
    """Enable & FORCE PostgreSQL Row-Level Security with a fail-closed NULLIF tenant policy."""
    op.execute(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS {table_name}_tenant_isolation ON {table_name}")
    op.execute(
        f"CREATE POLICY {table_name}_tenant_isolation ON {table_name} "
        f"USING ({column_name} = NULLIF(current_setting('app.current_tenant', true), '')) "
        f"WITH CHECK ({column_name} = NULLIF(current_setting('app.current_tenant', true), ''))"
    )


def upgrade() -> None:
    """Add missing tenant_id columns and enforce fail-closed FORCE RLS on all 51 tables."""
    for tbl in _LEGACY_ADD_TENANT_COLUMN_TABLES:
        op.add_column(
            tbl,
            sa.Column("tenant_id", sa.Text(), nullable=False, server_default="default"),
        )

    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    for tbl in _WAVE24_RLS_TABLES:
        col = "squad_id" if tbl in _SQUAD_KEYED_TABLES else "tenant_id"
        _apply_fail_closed_force_rls(tbl, col)

    for tbl in _UPGRADED_EXISTING_TABLES:
        _apply_fail_closed_force_rls(tbl, "tenant_id")


def downgrade() -> None:
    """Revert Migration 017 FORCE RLS hardening and drop added legacy tenant_id columns."""
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for tbl in reversed(_NEWLY_ENABLED_RLS_TABLES):
            op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl}")
            op.execute(f"ALTER TABLE {tbl} NO FORCE ROW LEVEL SECURITY")
            op.execute(f"ALTER TABLE {tbl} DISABLE ROW LEVEL SECURITY")

        for tbl in reversed(
            ("run_jobs", "run_events", "repositories", "approval_decisions", "budget_ledger",
             "budget_overrides", *_UPGRADED_EXISTING_TABLES)
        ):
            op.execute(f"ALTER TABLE {tbl} NO FORCE ROW LEVEL SECURITY")

    for tbl in reversed(_LEGACY_ADD_TENANT_COLUMN_TABLES):
        op.drop_column(tbl, "tenant_id")
