"""Create Wave 18 Missions & Shadow Parity tables with PostgreSQL RLS (Wave 18 / v5.9.0).

Revision ID: 8f9012345678
Revises: 7e8f90123456
Create Date: 2026-12-21
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8f9012345678"
down_revision: str | None = "7e8f90123456"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_WAVE18_TABLES: tuple[str, ...] = ("fabric_missions", "shadow_parity_runs")


def upgrade() -> None:
    """Create ``fabric_missions`` and ``shadow_parity_runs`` tables with PostgreSQL RLS."""
    op.create_table(
        "fabric_missions",
        sa.Column("mission_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, index=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("objective", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="working"),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
    )
    op.create_table(
        "shadow_parity_runs",
        sa.Column("run_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, index=True),
        sa.Column("service_name", sa.Text(), nullable=False),
        sa.Column("parity_pct", sa.Float(), nullable=False),
        sa.Column("cutover_decision", sa.Text(), nullable=False),
        sa.Column("report_json", sa.Text(), nullable=False),
        sa.Column("evaluated_at", sa.Text(), nullable=False),
    )

    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    for tbl in _WAVE18_TABLES:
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
    """Drop Wave 18 RLS policies and tables."""
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for tbl in reversed(_WAVE18_TABLES):
            op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl}")
            op.execute(f"ALTER TABLE {tbl} DISABLE ROW LEVEL SECURITY")

    op.drop_table("shadow_parity_runs")
    op.drop_table("fabric_missions")
