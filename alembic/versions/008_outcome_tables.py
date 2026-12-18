"""Create post-launch outcome measurement, attribution & learning loop tables (W7-03 / Wave 9.1).

Revision ID: 18293a4b5c6d
Revises: 0718293a4b5c
Create Date: 2026-12-18
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "18293a4b5c6d"
down_revision: str | None = "0718293a4b5c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create outcome tables matching ``migrations/postgres/009_create_outcome_tables.sql``."""
    json_type = sa.JSON().with_variant(JSONB(), "postgresql")
    now_default = sa.text("CURRENT_TIMESTAMP")

    op.create_table(
        "outcome_definitions",
        sa.Column("use_case", sa.Text(), primary_key=True),
        sa.Column("outcome_type", sa.Text(), nullable=False),
        sa.Column("metric_name", sa.Text(), nullable=False),
        sa.Column("measurement_method", sa.Text(), nullable=False),
        sa.Column("direction", sa.Text(), nullable=False, server_default="higher_is_better"),
        sa.Column("baseline_value", sa.Float(), nullable=True),
        sa.Column("target_value", sa.Float(), nullable=True),
        sa.Column("measurement_window_days", sa.Integer(), nullable=False, server_default="90"),
        sa.Column("attribution_method", sa.Text(), nullable=False, server_default="auto"),
        sa.Column("unit_value_usd", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("data_source", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("success_criteria", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
    )

    op.create_table(
        "ai_recommendations",
        sa.Column("recommendation_id", sa.Text(), primary_key=True),
        sa.Column("use_case", sa.Text(), nullable=False),
        sa.Column("product_id", sa.Text(), nullable=False),
        sa.Column("squad_id", sa.Text(), nullable=True),
        sa.Column("model_name", sa.Text(), nullable=False, server_default="unknown"),
        sa.Column("temperature", sa.Float(), nullable=False, server_default="0.7"),
        sa.Column("prompt_chars", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("context_items", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("implemented", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "launched_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
        sa.Column("status", sa.Text(), nullable=False, server_default="tracking"),
        sa.Column("metadata", json_type, nullable=False, server_default="{}"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
    )
    op.create_index(
        "idx_ai_recommendations_use_case", "ai_recommendations", ["use_case", "launched_at"]
    )
    op.create_index("idx_ai_recommendations_status", "ai_recommendations", ["status"])

    op.create_table(
        "outcome_checkpoints",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "recommendation_id",
            sa.Text(),
            sa.ForeignKey("ai_recommendations.recommendation_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("window_days", sa.Integer(), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.Text(), nullable=False, server_default="pending"),
        sa.UniqueConstraint(
            "recommendation_id", "window_days", name="uq_outcome_checkpoints_window"
        ),
    )
    op.create_index("idx_outcome_checkpoints_due", "outcome_checkpoints", ["due_at"])

    op.create_table(
        "outcome_measurements",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("measurement_id", sa.Text(), nullable=False, unique=True),
        sa.Column(
            "recommendation_id",
            sa.Text(),
            sa.ForeignKey("ai_recommendations.recommendation_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("use_case", sa.Text(), nullable=False),
        sa.Column("outcome_type", sa.Text(), nullable=False),
        sa.Column("metric_name", sa.Text(), nullable=False),
        sa.Column("window_days", sa.Integer(), nullable=False),
        sa.Column("metric_value", sa.Float(), nullable=False),
        sa.Column("baseline_value", sa.Float(), nullable=True),
        sa.Column("used_ai_recommendation", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("period", sa.Text(), nullable=False, server_default="post"),
        sa.Column("data_source", sa.Text(), nullable=False, server_default="manual"),
        sa.Column(
            "measured_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
        sa.Column("covariates", json_type, nullable=False, server_default="{}"),
    )
    op.create_index(
        "idx_outcome_measurements_rec_time",
        "outcome_measurements",
        ["recommendation_id", "measured_at"],
    )
    op.create_index(
        "idx_outcome_measurements_use_case_time",
        "outcome_measurements",
        ["use_case", "measured_at"],
    )

    op.create_table(
        "outcome_attributions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("attribution_id", sa.Text(), nullable=False, unique=True),
        sa.Column(
            "recommendation_id",
            sa.Text(),
            sa.ForeignKey("ai_recommendations.recommendation_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("use_case", sa.Text(), nullable=False),
        sa.Column("outcome_type", sa.Text(), nullable=False),
        sa.Column("attribution_method", sa.Text(), nullable=False),
        sa.Column("treatment_effect", sa.Float(), nullable=False),
        sa.Column("ci_lower", sa.Float(), nullable=False),
        sa.Column("ci_upper", sa.Float(), nullable=False),
        sa.Column("p_value", sa.Float(), nullable=False),
        sa.Column("attribution_confidence", sa.Float(), nullable=False),
        sa.Column("baseline_outcome", sa.Float(), nullable=False),
        sa.Column("actual_outcome", sa.Float(), nullable=False),
        sa.Column("counterfactual_outcome", sa.Float(), nullable=False),
        sa.Column("attributed_value_usd", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("sample_size", sa.Integer(), nullable=False),
        sa.Column(
            "measured_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
    )
    op.create_index(
        "idx_outcome_attributions_use_case",
        "outcome_attributions",
        ["use_case", "measured_at"],
    )

    op.create_table(
        "learning_loop_feedback",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("feedback_id", sa.Text(), nullable=False, unique=True),
        sa.Column(
            "recommendation_id",
            sa.Text(),
            sa.ForeignKey("ai_recommendations.recommendation_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("recommendation_type", sa.Text(), nullable=False),
        sa.Column("outcome_success", sa.Boolean(), nullable=False),
        sa.Column("outcome_value", sa.Float(), nullable=False),
        sa.Column("attribution_confidence", sa.Float(), nullable=False),
        sa.Column("cycle_time_hours", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("successful_patterns", json_type, nullable=False, server_default="[]"),
        sa.Column("failure_patterns", json_type, nullable=False, server_default="[]"),
        sa.Column("suggested_improvements", json_type, nullable=False, server_default="[]"),
        sa.Column("sample_size", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
    )
    op.create_index(
        "idx_learning_feedback_type_time",
        "learning_loop_feedback",
        ["recommendation_type", "created_at"],
    )

    op.create_table(
        "learning_config_updates",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("update_id", sa.Text(), nullable=False, unique=True),
        sa.Column("recommendation_type", sa.Text(), nullable=False),
        sa.Column("parameter_name", sa.Text(), nullable=False),
        sa.Column("previous_value", sa.Text(), nullable=True),
        sa.Column("new_value", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("feedback_id", sa.Text(), nullable=True),
        sa.Column(
            "applied_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
    )
    op.create_index(
        "idx_learning_config_updates_type_time",
        "learning_config_updates",
        ["recommendation_type", "applied_at"],
    )


def downgrade() -> None:
    """Drop outcome tables in reverse foreign-key order."""
    op.drop_table("learning_config_updates")
    op.drop_table("learning_loop_feedback")
    op.drop_table("outcome_attributions")
    op.drop_table("outcome_measurements")
    op.drop_table("outcome_checkpoints")
    op.drop_table("ai_recommendations")
    op.drop_table("outcome_definitions")
