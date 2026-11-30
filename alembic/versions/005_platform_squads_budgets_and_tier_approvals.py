"""Create internal platform squads, repositories, quorum approvals & FinOps ledger tables (v3.1.0).

Revision ID: e5f60718293a
Revises: d4e5f6071829
Create Date: 2026-11-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "e5f60718293a"
down_revision: str | None = "d4e5f6071829"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    dialect = op.get_bind().dialect.name
    json_type = sa.JSON().with_variant(JSONB(), "postgresql")

    op.create_table(
        "squads",
        sa.Column("squad_id", sa.String(length=128), primary_key=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("tribe", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("oidc_group_dn", sa.String(length=256), nullable=False, server_default=""),
        sa.Column("slack_channel_id", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("jira_project_key", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("monthly_budget_usd", sa.Float(), nullable=False, server_default="500.0"),
        sa.Column("daily_budget_usd", sa.Float(), nullable=False, server_default="50.0"),
        sa.Column("per_run_budget_usd", sa.Float(), nullable=False, server_default="5.0"),
        sa.Column("soft_alert_pct", sa.Float(), nullable=False, server_default="0.8"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("idx_squads_oidc_group", "squads", ["oidc_group_dn"])

    op.create_table(
        "repositories",
        sa.Column("repo_id", sa.String(length=128), primary_key=True),
        sa.Column(
            "squad_id",
            sa.String(length=128),
            sa.ForeignKey("squads.squad_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("github_full_name", sa.String(length=256), nullable=False, unique=True),
        sa.Column("default_branch", sa.String(length=128), nullable=False, server_default="main"),
        sa.Column("tier", sa.String(length=16), nullable=False),
        sa.Column("required_approvals", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("required_roles_json", json_type, nullable=False),
        sa.Column(
            "sandbox_image",
            sa.String(length=256),
            nullable=False,
            server_default="python:3.12-slim",
        ),
        sa.Column("allowed_egress_domains_json", json_type, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("idx_repositories_squad_tier", "repositories", ["squad_id", "tier"])

    op.create_table(
        "approval_decisions",
        sa.Column("decision_id", sa.String(length=64), primary_key=True),
        sa.Column("approval_id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("actor_user_id", sa.String(length=128), nullable=False),
        sa.Column("actor_role", sa.String(length=64), nullable=False),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("comment", sa.Text(), nullable=False, server_default=""),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("approval_id", "actor_user_id", name="uq_approval_actor"),
    )
    op.create_index(
        "idx_approval_decisions_approval_tenant",
        "approval_decisions",
        ["approval_id", "tenant_id", "decided_at"],
    )

    op.create_table(
        "budget_ledger",
        sa.Column("entry_id", sa.String(length=64), primary_key=True),
        sa.Column("squad_id", sa.String(length=128), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("stage_name", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("provider", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("model", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("completion_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cache_read_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sandbox_seconds", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("cost_usd", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("idx_budget_ledger_squad_created", "budget_ledger", ["squad_id", "created_at"])

    op.create_table(
        "budget_overrides",
        sa.Column("override_id", sa.String(length=64), primary_key=True),
        sa.Column("squad_id", sa.String(length=128), nullable=False),
        sa.Column("granted_by", sa.String(length=128), nullable=False),
        sa.Column("additional_usd", sa.Float(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("audit_event_id", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "idx_budget_overrides_squad_expires",
        "budget_overrides",
        ["squad_id", "expires_at"],
    )

    if dialect == "postgresql":
        op.execute("ALTER TABLE repositories ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE approval_decisions ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE budget_ledger ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE budget_overrides ENABLE ROW LEVEL SECURITY")
        rls_tables = (
            ("repositories", "squad_id"),
            ("approval_decisions", "tenant_id"),
            ("budget_ledger", "squad_id"),
            ("budget_overrides", "squad_id"),
        )
        for tbl, col in rls_tables:
            op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl}")
            op.execute(
                f"CREATE POLICY {tbl}_tenant_isolation ON {tbl} "
                "USING ("
                "current_setting('app.current_tenant', true) IS NULL "
                "OR current_setting('app.current_tenant', true) = '' "
                f"OR {col} = current_setting('app.current_tenant', true)"
                ") "
                "WITH CHECK ("
                "current_setting('app.current_tenant', true) IS NULL "
                "OR current_setting('app.current_tenant', true) = '' "
                f"OR {col} = current_setting('app.current_tenant', true)"
                ")"
            )


def downgrade() -> None:
    op.drop_index("idx_budget_overrides_squad_expires", table_name="budget_overrides")
    op.drop_table("budget_overrides")
    op.drop_index("idx_budget_ledger_squad_created", table_name="budget_ledger")
    op.drop_table("budget_ledger")
    op.drop_index("idx_approval_decisions_approval_tenant", table_name="approval_decisions")
    op.drop_table("approval_decisions")
    op.drop_index("idx_repositories_squad_tier", table_name="repositories")
    op.drop_table("repositories")
    op.drop_index("idx_squads_oidc_group", table_name="squads")
    op.drop_table("squads")
