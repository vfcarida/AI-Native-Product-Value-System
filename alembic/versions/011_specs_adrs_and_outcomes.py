"""Add Executable Specs, Product ADRs, and Post-Launch Outcomes tables (Wave 11.3+11.4).

Revision ID: 4b5c6d7e8f90
Revises: 3a4b5c6d7e8f
Create Date: 2026-12-18
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "4b5c6d7e8f90"
down_revision: str | None = "3a4b5c6d7e8f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create executable specs, product ADRs, and post-launch causal outcomes tables."""
    json_type = sa.JSON().with_variant(JSONB(), "postgresql")
    now_default = sa.text("CURRENT_TIMESTAMP")

    op.create_table(
        "product_specs",
        sa.Column("spec_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, server_default="default"),
        sa.Column("initiative_id", sa.Text(), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("problem_statement", sa.Text(), nullable=False, server_default=""),
        sa.Column("acceptance_criteria_json", json_type, nullable=False, server_default="[]"),
        sa.Column("ux_prototype_url", sa.Text(), nullable=False, server_default=""),
        sa.Column("ux_states_json", json_type, nullable=False, server_default="[]"),
        sa.Column("completeness_score", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("validation_issues_json", json_type, nullable=False, server_default="[]"),
        sa.Column("four_agent_review_json", json_type, nullable=False, server_default="{}"),
        sa.Column("status", sa.Text(), nullable=False, server_default="draft"),
        sa.Column("created_by", sa.Text(), nullable=False, server_default="system"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
    )
    op.create_index(
        "idx_product_specs_tenant_init", "product_specs", ["tenant_id", "initiative_id"]
    )

    op.create_table(
        "product_adrs",
        sa.Column("adr_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, server_default="default"),
        sa.Column("initiative_id", sa.Text(), nullable=True),
        sa.Column("spec_id", sa.Text(), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="proposed"),
        sa.Column("context", sa.Text(), nullable=False, server_default=""),
        sa.Column("decision", sa.Text(), nullable=False, server_default=""),
        sa.Column("consequences_json", json_type, nullable=False, server_default="[]"),
        sa.Column("created_by", sa.Text(), nullable=False, server_default="system"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
    )
    op.create_index("idx_product_adrs_tenant_spec", "product_adrs", ["tenant_id", "spec_id"])

    op.create_table(
        "product_outcomes",
        sa.Column("outcome_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, server_default="default"),
        sa.Column("initiative_id", sa.Text(), nullable=True),
        sa.Column("metric_name", sa.Text(), nullable=False),
        sa.Column("baseline_value", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("twin_predicted_delta_pct", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("actual_value", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("actual_delta_pct", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("causal_lift_pct", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("attribution_method", sa.Text(), nullable=False, server_default="did"),
        sa.Column("confidence_interval_json", json_type, nullable=False, server_default="[]"),
        sa.Column("ai_cost_usd", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("estimated_value_usd", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("roi_multiple", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("calibration_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.Text(), nullable=False, server_default="system"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
    )
    op.create_index(
        "idx_product_outcomes_tenant_init", "product_outcomes", ["tenant_id", "initiative_id"]
    )


def downgrade() -> None:
    """Drop Wave 11.3+11.4 executable specs, ADRs, and post-launch outcomes tables."""
    op.drop_index("idx_product_outcomes_tenant_init", table_name="product_outcomes")
    op.drop_table("product_outcomes")
    op.drop_index("idx_product_adrs_tenant_spec", table_name="product_adrs")
    op.drop_table("product_adrs")
    op.drop_index("idx_product_specs_tenant_init", table_name="product_specs")
    op.drop_table("product_specs")
