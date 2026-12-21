"""Create Wave 17 Skill Tiles & Empirical Eval tables with PostgreSQL RLS (Wave 17 / v5.8.0).

Revision ID: 7e8f90123456
Revises: 6d7e8f901234
Create Date: 2026-12-21
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7e8f90123456"
down_revision: str | None = "6d7e8f901234"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_WAVE17_TABLES: tuple[str, ...] = ("skill_tiles", "skill_eval_runs")


def upgrade() -> None:
    """Create ``skill_tiles`` and ``skill_eval_runs`` tables and enforce PostgreSQL RLS."""
    op.create_table(
        "skill_tiles",
        sa.Column("tile_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, index=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("version", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("instructions", sa.Text(), nullable=False),
        sa.Column("paths_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("triggers_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("dependencies_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("tags_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("author", sa.Text(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="draft"),
        sa.Column("lint_score", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("security_clean", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_eval_delta_pct", sa.Float(), nullable=True),
        sa.Column("activation_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
    )
    op.create_table(
        "skill_eval_runs",
        sa.Column("eval_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, index=True),
        sa.Column("tile_id", sa.Text(), nullable=False, index=True),
        sa.Column("tile_name", sa.Text(), nullable=False),
        sa.Column("tile_version", sa.Text(), nullable=False),
        sa.Column("baseline_pass_rate", sa.Float(), nullable=False),
        sa.Column("with_skill_pass_rate", sa.Float(), nullable=False),
        sa.Column("delta_success_pct", sa.Float(), nullable=False),
        sa.Column("baseline_avg_tokens", sa.Integer(), nullable=False),
        sa.Column("with_skill_avg_tokens", sa.Integer(), nullable=False),
        sa.Column("delta_tokens", sa.Integer(), nullable=False),
        sa.Column("baseline_avg_turns", sa.Float(), nullable=False),
        sa.Column("with_skill_avg_turns", sa.Float(), nullable=False),
        sa.Column("delta_turns", sa.Float(), nullable=False),
        sa.Column("verdict", sa.Text(), nullable=False),
        sa.Column("scenarios_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("evaluated_at", sa.Text(), nullable=False),
    )

    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    for tbl in _WAVE17_TABLES:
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
    """Drop Wave 17 RLS policies and Skill Registry tables."""
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for tbl in reversed(_WAVE17_TABLES):
            op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl}")
            op.execute(f"ALTER TABLE {tbl} DISABLE ROW LEVEL SECURITY")

    op.drop_table("skill_eval_runs")
    op.drop_table("skill_tiles")
