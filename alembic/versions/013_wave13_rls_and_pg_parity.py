"""Enable PostgreSQL Row-Level Security (RLS) across all Wave 10–12 tables (Wave 13 / v5.4.0).

Revision ID: 6d7e8f901234
Revises: 5c6d7e8f9012
Create Date: 2026-12-19
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "6d7e8f901234"
down_revision: str | None = "5c6d7e8f9012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_RLS_TABLES: tuple[str, ...] = (
    # Wave 10 — AI Fabric Context Graph & Green Lane
    "context_graph_nodes",
    "context_graph_edges",
    "green_lane_decisions",
    "review_finding_feedback",
    # Wave 11.1 + 11.2 — Product Platform, Memory, Discovery, Digital Twins & Copilot
    "initiatives",
    "product_memories",
    "discovery_artifacts",
    "simulation_sessions",
    "product_experiments",
    "copilot_sessions",
    "copilot_messages",
    "work_items",
    # Wave 11.3 + 11.4 — Specs, ADRs & Causal Outcomes
    "product_specs",
    "product_adrs",
    "product_outcomes",
    # Wave 12 — Agentic IDP Catalog, Scorecards, Campaigns, Actions, Automations & Integrations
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


def upgrade() -> None:
    """Apply PostgreSQL Row-Level Security (app.current_tenant) on all Wave 10–12 tables."""
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    for tbl in _TENANT_RLS_TABLES:
        op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl}")
        op.execute(
            f"CREATE POLICY {tbl}_tenant_isolation ON {tbl} "
            "USING ("
            "current_setting('app.current_tenant', true) IS NULL "
            "OR current_setting('app.current_tenant', true) = '' "
            "OR tenant_id = current_setting('app.current_tenant', true)"
            ") "
            "WITH CHECK ("
            "current_setting('app.current_tenant', true) IS NULL "
            "OR current_setting('app.current_tenant', true) = '' "
            "OR tenant_id = current_setting('app.current_tenant', true)"
            ")"
        )


def downgrade() -> None:
    """Disable Wave 13 PostgreSQL Row-Level Security policies."""
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    for tbl in reversed(_TENANT_RLS_TABLES):
        op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl}")
        op.execute(f"ALTER TABLE {tbl} DISABLE ROW LEVEL SECURITY")
