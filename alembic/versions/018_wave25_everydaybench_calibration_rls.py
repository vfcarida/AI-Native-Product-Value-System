"""Wave 25 (v7.3.0) — EverydayBench Open-Outcome Eval & Blind Calibration Tables with FORCE RLS.

Revision ID: bc2345678901
Revises: ab1234567890
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "bc2345678901"
down_revision: str | None = "ab1234567890"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_WAVE25_RLS_TABLES: tuple[str, ...] = (
    "open_outcome_eval_runs",
    "failure_mode_deductions",
    "calibration_sessions",
    "blind_human_annotations",
)


def upgrade() -> None:
    """Create Wave 25 evaluation & blind calibration tables with PostgreSQL 16 FORCE RLS."""
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    json_type = postgresql.JSONB() if is_pg else sa.Text()
    ts_type = sa.DateTime(timezone=True) if is_pg else sa.Text()

    op.create_table(
        "open_outcome_eval_runs",
        sa.Column("eval_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, index=True),
        sa.Column("task_id", sa.Text(), nullable=False, index=True),
        sa.Column("task_category", sa.Text(), nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=False),
        sa.Column("overall_score", sa.Float(), nullable=False),
        sa.Column("payload_json", json_type, nullable=False),
        sa.Column("created_at", ts_type, nullable=False),
    )

    op.create_table(
        "failure_mode_deductions",
        sa.Column("deduction_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, index=True),
        sa.Column("eval_id", sa.Text(), nullable=False, index=True),
        sa.Column("task_id", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("failure_type", sa.Text(), nullable=False),
        sa.Column("payload_json", json_type, nullable=False),
        sa.Column("created_at", ts_type, nullable=False),
    )

    op.create_table(
        "calibration_sessions",
        sa.Column("session_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, index=True),
        sa.Column("mode", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("payload_json", json_type, nullable=False),
        sa.Column("created_at", ts_type, nullable=False),
        sa.Column("updated_at", ts_type, nullable=False),
    )

    op.create_table(
        "blind_human_annotations",
        sa.Column("annotation_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, index=True),
        sa.Column("session_id", sa.Text(), nullable=False, index=True),
        sa.Column("item_id", sa.Text(), nullable=False),
        sa.Column("reviewer_id", sa.Text(), nullable=False),
        sa.Column("human_rating", sa.Integer(), nullable=False),
        sa.Column("ai_rating", sa.Integer(), nullable=False),
        sa.Column("payload_json", json_type, nullable=False),
        sa.Column("created_at", ts_type, nullable=False),
    )

    if is_pg:
        for tbl in _WAVE25_RLS_TABLES:
            op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY")
            op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY")
            op.execute(
                f"CREATE POLICY {tbl}_tenant_isolation ON {tbl} "
                "USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')) "
                "WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), ''))"
            )


def downgrade() -> None:
    """Drop Wave 25 evaluation & blind calibration tables and RLS policies."""
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    for tbl in reversed(_WAVE25_RLS_TABLES):
        if is_pg:
            op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl}")
        op.drop_table(tbl)
