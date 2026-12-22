"""Wave 19 (v6.0.0) — Outermost Loop Retrospectives & Autonomous SRE Runs with PostgreSQL 16 RLS.

Revision ID: 9a0123456789
Revises: 8f9012345678
Create Date: 2026-12-22
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "9a0123456789"
down_revision: str | None = "8f9012345678"
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None

_WAVE19_RLS_TABLES: tuple[str, ...] = (
    "fabric_retrospective_proposals",
    "sre_incident_runs",
)


def upgrade() -> None:
    """Create Wave 19 retrospective & autonomous SRE tables and enable PostgreSQL 16 RLS."""
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    json_type = postgresql.JSONB() if is_pg else sa.Text()
    ts_type = sa.DateTime(timezone=True) if is_pg else sa.Text()

    op.create_table(
        "fabric_retrospective_proposals",
        sa.Column("proposal_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, index=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("payload_json", json_type, nullable=False),
        sa.Column("created_at", ts_type, nullable=False),
        sa.Column("updated_at", ts_type, nullable=False),
    )

    op.create_table(
        "sre_incident_runs",
        sa.Column("run_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, index=True),
        sa.Column("trigger_kind", sa.Text(), nullable=False),
        sa.Column("hitl_status", sa.Text(), nullable=False),
        sa.Column("payload_json", json_type, nullable=False),
        sa.Column("created_at", ts_type, nullable=False),
        sa.Column("updated_at", ts_type, nullable=False),
    )

    if is_pg:
        for tbl in _WAVE19_RLS_TABLES:
            op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY")
            op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY")
            op.execute(
                f"CREATE POLICY {tbl}_tenant_isolation ON {tbl} "
                "USING (tenant_id = current_setting('app.current_tenant', true)) "
                "WITH CHECK (tenant_id = current_setting('app.current_tenant', true))"
            )


def downgrade() -> None:
    """Drop Wave 19 retrospective & autonomous SRE tables and RLS policies."""
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    for tbl in reversed(_WAVE19_RLS_TABLES):
        if is_pg:
            op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl}")
        op.drop_table(tbl)
