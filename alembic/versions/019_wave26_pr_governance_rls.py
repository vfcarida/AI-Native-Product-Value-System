"""Wave 26 (v7.4.0) — Banking-Scale Agentic PR Governance & Attestation Tables with FORCE RLS.

Revision ID: cd3456789012
Revises: bc2345678901
Create Date: 2026-12-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "cd3456789012"
down_revision: str | None = "bc2345678901"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_WAVE26_RLS_TABLES: tuple[str, ...] = (
    "pr_remediation_intake",
    "pr_governance_decisions",
    "repo_trust_maturity",
    "pr_attestation_ledger",
    "fleet_rollout_waves",
)


def upgrade() -> None:
    """Create Wave 26 PR governance & BACEN attestation tables with PostgreSQL 16 FORCE RLS."""
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    json_type = postgresql.JSONB() if is_pg else sa.Text()
    ts_type = sa.DateTime(timezone=True) if is_pg else sa.Text()

    op.create_table(
        "pr_remediation_intake",
        sa.Column("record_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, index=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("repo", sa.Text(), nullable=False, index=True),
        sa.Column("disposition_or_stage", sa.Text(), nullable=False),
        sa.Column("payload_json", json_type, nullable=False),
        sa.Column("created_at", ts_type, nullable=False),
        sa.Column("updated_at", ts_type, nullable=False),
    )

    op.create_table(
        "pr_governance_decisions",
        sa.Column("decision_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, index=True),
        sa.Column("repo", sa.Text(), nullable=False, index=True),
        sa.Column("pr_number", sa.Integer(), nullable=False),
        sa.Column("commit_sha", sa.Text(), nullable=False),
        sa.Column("final_tier", sa.Integer(), nullable=False),
        sa.Column("approval_status", sa.Text(), nullable=False),
        sa.Column("payload_json", json_type, nullable=False),
        sa.Column("created_at", ts_type, nullable=False),
        sa.Column("updated_at", ts_type, nullable=False),
    )

    op.create_table(
        "repo_trust_maturity",
        sa.Column("repo_key", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, index=True),
        sa.Column("repo", sa.Text(), nullable=False, index=True),
        sa.Column("trust_mode", sa.Integer(), nullable=False),
        sa.Column("payload_json", json_type, nullable=False),
        sa.Column("updated_at", ts_type, nullable=False),
    )

    op.create_table(
        "pr_attestation_ledger",
        sa.Column("attestation_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, index=True),
        sa.Column("repo", sa.Text(), nullable=False, index=True),
        sa.Column("pr_number", sa.Integer(), nullable=False),
        sa.Column("commit_sha", sa.Text(), nullable=False),
        sa.Column("retain_until", ts_type, nullable=False),
        sa.Column("payload_json", json_type, nullable=False),
        sa.Column("created_at", ts_type, nullable=False),
    )

    op.create_table(
        "fleet_rollout_waves",
        sa.Column("wave_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, index=True),
        sa.Column("campaign_id", sa.Text(), nullable=False, index=True),
        sa.Column("wave_index", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("payload_json", json_type, nullable=False),
        sa.Column("updated_at", ts_type, nullable=False),
    )

    if is_pg:
        for tbl in _WAVE26_RLS_TABLES:
            op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY")
            op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY")
            op.execute(
                f"CREATE POLICY {tbl}_tenant_isolation ON {tbl} "
                "USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')) "
                "WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), ''))"
            )


def downgrade() -> None:
    """Drop Wave 26 PR governance & attestation tables and RLS policies."""
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    for tbl in reversed(_WAVE26_RLS_TABLES):
        if is_pg:
            op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl}")
        op.drop_table(tbl)
