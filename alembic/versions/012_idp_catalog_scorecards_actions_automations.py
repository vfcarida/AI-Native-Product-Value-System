"""Add Agentic IDP Catalog, Scorecards, Campaigns, Actions, Automations & Integrations (Wave 12).

Revision ID: 5c6d7e8f9012
Revises: 4b5c6d7e8f90
Create Date: 2026-12-19
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "5c6d7e8f9012"
down_revision: str | None = "4b5c6d7e8f90"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _create_catalog_tables(json_type: sa.types.TypeEngine, now_default: sa.TextClause) -> None:
    op.create_table(
        "idp_blueprints",
        sa.Column("blueprint_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, server_default="default"),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("icon", sa.Text(), nullable=False, server_default="box"),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("schema_json", json_type, nullable=False, server_default="{}"),
        sa.Column("relations_json", json_type, nullable=False, server_default="{}"),
        sa.Column("mirror_properties_json", json_type, nullable=False, server_default="{}"),
        sa.Column("calculation_properties_json", json_type, nullable=False, server_default="{}"),
        sa.Column("aggregation_properties_json", json_type, nullable=False, server_default="{}"),
        sa.Column("permissions_json", json_type, nullable=False, server_default="{}"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
    )
    op.create_index("idx_idp_blueprints_tenant", "idp_blueprints", ["tenant_id"])

    op.create_table(
        "idp_entities",
        sa.Column("entity_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, server_default="default"),
        sa.Column("blueprint_id", sa.Text(), nullable=False),
        sa.Column("identifier", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("team", sa.Text(), nullable=False, server_default=""),
        sa.Column("properties_json", json_type, nullable=False, server_default="{}"),
        sa.Column("relations_json", json_type, nullable=False, server_default="{}"),
        sa.Column("docs_markdown", sa.Text(), nullable=False, server_default=""),
        sa.Column("ttl_expires_at", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Text(), nullable=False, server_default="system"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
    )
    op.create_index(
        "idx_idp_entities_tenant_bp", "idp_entities", ["tenant_id", "blueprint_id", "identifier"]
    )

    op.create_table(
        "idp_scorecards",
        sa.Column("scorecard_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, server_default="default"),
        sa.Column("blueprint_id", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("levels_json", json_type, nullable=False, server_default="[]"),
        sa.Column("rules_json", json_type, nullable=False, server_default="[]"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
    )
    op.create_index("idx_idp_scorecards_tenant_bp", "idp_scorecards", ["tenant_id", "blueprint_id"])

    op.create_table(
        "idp_campaigns",
        sa.Column("campaign_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, server_default="default"),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("blueprint_id", sa.Text(), nullable=False),
        sa.Column("scorecard_id", sa.Text(), nullable=False),
        sa.Column("target_level", sa.Text(), nullable=False, server_default="Gold"),
        sa.Column("due_date", sa.Text(), nullable=False, server_default=""),
        sa.Column("owner_team", sa.Text(), nullable=False, server_default="platform"),
        sa.Column("status", sa.Text(), nullable=False, server_default="active"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
    )
    op.create_index("idx_idp_campaigns_tenant", "idp_campaigns", ["tenant_id"])


def _create_ops_tables(json_type: sa.types.TypeEngine, now_default: sa.TextClause) -> None:
    op.create_table(
        "idp_actions",
        sa.Column("action_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, server_default="default"),
        sa.Column("identifier", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("icon", sa.Text(), nullable=False, server_default="zap"),
        sa.Column("category", sa.Text(), nullable=False, server_default="Feature Release"),
        sa.Column("operation", sa.Text(), nullable=False, server_default="create"),
        sa.Column("blueprint_id", sa.Text(), nullable=True),
        sa.Column("cta_label", sa.Text(), nullable=False, server_default="Execute"),
        sa.Column("input_schema_json", json_type, nullable=False, server_default="{}"),
        sa.Column("execution_backend", sa.Text(), nullable=False, server_default="catalog_upsert"),
        sa.Column("execution_config_json", json_type, nullable=False, server_default="{}"),
        sa.Column(
            "require_approval", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("approver_roles_json", json_type, nullable=False, server_default="[]"),
        sa.Column("allowed_roles_json", json_type, nullable=False, server_default="[]"),
        sa.Column("ttl_hours", sa.Integer(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
    )
    op.create_index("idx_idp_actions_tenant", "idp_actions", ["tenant_id"])

    op.create_table(
        "idp_action_runs",
        sa.Column("action_run_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, server_default="default"),
        sa.Column("action_id", sa.Text(), nullable=False),
        sa.Column("action_title", sa.Text(), nullable=False, server_default=""),
        sa.Column("entity_identifier", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False, server_default="succeeded"),
        sa.Column("inputs_json", json_type, nullable=False, server_default="{}"),
        sa.Column("outputs_json", json_type, nullable=False, server_default="{}"),
        sa.Column("logs_json", json_type, nullable=False, server_default="[]"),
        sa.Column("triggered_by", sa.Text(), nullable=False, server_default="system"),
        sa.Column("approved_by", sa.Text(), nullable=True),
        sa.Column("linked_run_id", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
    )
    op.create_index("idx_idp_action_runs_tenant", "idp_action_runs", ["tenant_id", "status"])

    op.create_table(
        "idp_automations",
        sa.Column("automation_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, server_default="default"),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("trigger_type", sa.Text(), nullable=False, server_default="entity_updated"),
        sa.Column("trigger_blueprint_id", sa.Text(), nullable=True),
        sa.Column("condition_json", json_type, nullable=False, server_default="{}"),
        sa.Column("dag_nodes_json", json_type, nullable=False, server_default="[]"),
        sa.Column("dag_edges_json", json_type, nullable=False, server_default="[]"),
        sa.Column("action_config_json", json_type, nullable=False, server_default="{}"),
        sa.Column("run_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_triggered_at", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
    )
    op.create_index("idx_idp_automations_tenant", "idp_automations", ["tenant_id"])

    op.create_table(
        "idp_dashboards",
        sa.Column("dashboard_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, server_default="default"),
        sa.Column("slug", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("persona", sa.Text(), nullable=False, server_default="all"),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("widgets_json", json_type, nullable=False, server_default="[]"),
        sa.Column("is_private", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_by", sa.Text(), nullable=False, server_default="system"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
    )
    op.create_index("idx_idp_dashboards_tenant", "idp_dashboards", ["tenant_id"])

    op.create_table(
        "idp_integrations",
        sa.Column("integration_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, server_default="default"),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="connected"),
        sa.Column("target_blueprint_id", sa.Text(), nullable=False, server_default="service"),
        sa.Column("mapping_yaml", sa.Text(), nullable=False, server_default=""),
        sa.Column("sample_payload_json", json_type, nullable=False, server_default="{}"),
        sa.Column("entities_synced", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_sync_at", sa.Text(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=False, server_default=""),
        sa.Column("event_log_json", json_type, nullable=False, server_default="[]"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
    )
    op.create_index("idx_idp_integrations_tenant", "idp_integrations", ["tenant_id"])


def upgrade() -> None:
    """Create Wave 12 Agentic IDP catalog, scorecards, actions, automations & integrations."""
    json_type = sa.JSON().with_variant(JSONB(), "postgresql")
    now_default = sa.text("CURRENT_TIMESTAMP")
    _create_catalog_tables(json_type, now_default)
    _create_ops_tables(json_type, now_default)


def downgrade() -> None:
    """Drop Wave 12 Agentic IDP tables."""
    for idx, tbl in (
        ("idx_idp_integrations_tenant", "idp_integrations"),
        ("idx_idp_dashboards_tenant", "idp_dashboards"),
        ("idx_idp_automations_tenant", "idp_automations"),
        ("idx_idp_action_runs_tenant", "idp_action_runs"),
        ("idx_idp_actions_tenant", "idp_actions"),
        ("idx_idp_campaigns_tenant", "idp_campaigns"),
        ("idx_idp_scorecards_tenant_bp", "idp_scorecards"),
        ("idx_idp_entities_tenant_bp", "idp_entities"),
        ("idx_idp_blueprints_tenant", "idp_blueprints"),
    ):
        op.drop_index(idx, table_name=tbl)
        op.drop_table(tbl)
