"""Create feature flag service, targeting, rollouts, variants & audit tables (W3-03 / Wave 9.1).

Revision ID: f60718293a4b
Revises: e5f60718293a
Create Date: 2026-12-18
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "f60718293a4b"
down_revision: str | None = "e5f60718293a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create feature flag tables matching ``migrations/postgres/007_feature_flags.sql``."""
    json_type = sa.JSON().with_variant(JSONB(), "postgresql")
    now_default = sa.text("CURRENT_TIMESTAMP")

    op.create_table(
        "feature_flags",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("key", sa.String(length=255), nullable=False, unique=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("default_value", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
        sa.Column("created_by", sa.String(length=255), nullable=False, server_default="system"),
        sa.Column("tags", json_type, nullable=False, server_default="[]"),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("idx_feature_flags_key", "feature_flags", ["key"])
    op.create_index("idx_feature_flags_enabled", "feature_flags", ["enabled"])

    op.create_table(
        "flag_targeting_rules",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "flag_id",
            sa.Integer(),
            sa.ForeignKey("feature_flags.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("rule_type", sa.String(length=50), nullable=False),
        sa.Column("rule_data", json_type, nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
    )
    op.create_index("idx_targeting_rules_flag_id", "flag_targeting_rules", ["flag_id", "priority"])

    op.create_table(
        "flag_rollouts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "flag_id",
            sa.Integer(),
            sa.ForeignKey("feature_flags.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("percentage", sa.Integer(), nullable=False),
        sa.Column("start_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("end_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=50), nullable=False, server_default="active"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
    )
    op.create_index("idx_rollouts_flag_id", "flag_rollouts", ["flag_id"])

    op.create_table(
        "flag_variants",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "flag_id",
            sa.Integer(),
            sa.ForeignKey("feature_flags.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("variant_key", sa.String(length=255), nullable=False),
        sa.Column("variant_name", sa.String(length=255), nullable=True),
        sa.Column("weight", sa.Integer(), nullable=False),
        sa.Column("metadata", json_type, nullable=False, server_default="{}"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
        sa.UniqueConstraint("flag_id", "variant_key", name="uq_flag_variants_key"),
    )
    op.create_index("idx_variants_flag_id", "flag_variants", ["flag_id"])

    op.create_table(
        "flag_evaluations",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "flag_id",
            sa.Integer(),
            sa.ForeignKey("feature_flags.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("user_id", sa.String(length=255), nullable=False),
        sa.Column("variant", sa.String(length=255), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("reason", sa.String(length=255), nullable=False, server_default=""),
        sa.Column(
            "timestamp", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
    )
    op.create_index("idx_evaluations_flag_user", "flag_evaluations", ["flag_id", "user_id"])
    op.create_index("idx_evaluations_timestamp", "flag_evaluations", ["timestamp"])

    op.create_table(
        "flag_audit_log",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "flag_id",
            sa.Integer(),
            sa.ForeignKey("feature_flags.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("action", sa.String(length=50), nullable=False),
        sa.Column("changed_by", sa.String(length=255), nullable=False),
        sa.Column("changes", json_type, nullable=False, server_default="{}"),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "timestamp", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
    )
    op.create_index("idx_audit_log_flag_id", "flag_audit_log", ["flag_id", "timestamp"])


def downgrade() -> None:
    """Drop feature flag tables in reverse foreign-key order."""
    op.drop_table("flag_audit_log")
    op.drop_table("flag_evaluations")
    op.drop_table("flag_variants")
    op.drop_table("flag_rollouts")
    op.drop_table("flag_targeting_rules")
    op.drop_table("feature_flags")
