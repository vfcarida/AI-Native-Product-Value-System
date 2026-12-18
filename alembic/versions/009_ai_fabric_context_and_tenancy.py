"""Add AI Fabric team tenancy columns, Context Graph tables, Green Lane & review feedback.

Revision ID: 293a4b5c6d7e
Revises: 18293a4b5c6d
Create Date: 2026-12-18
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "293a4b5c6d7e"
down_revision: str | None = "18293a4b5c6d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create AI Fabric tenancy extensions, Context Graph, Green Lane, and feedback tables."""
    json_type = sa.JSON().with_variant(JSONB(), "postgresql")
    now_default = sa.text("CURRENT_TIMESTAMP")

    with op.batch_alter_table("squads") as batch_op:
        batch_op.add_column(
            sa.Column("organization", sa.Text(), nullable=False, server_default="default")
        )
        batch_op.add_column(
            sa.Column("budget_tier", sa.Text(), nullable=False, server_default="$$")
        )
        batch_op.add_column(
            sa.Column("team_memory_json", json_type, nullable=False, server_default="{}")
        )

    op.create_table(
        "context_graph_nodes",
        sa.Column("node_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, server_default="default"),
        sa.Column("node_type", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("path", sa.Text(), nullable=False, server_default=""),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("content_hash", sa.Text(), nullable=False, server_default=""),
        sa.Column("metadata", json_type, nullable=False, server_default="{}"),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
    )
    op.create_index(
        "idx_cg_nodes_tenant_type", "context_graph_nodes", ["tenant_id", "node_type"]
    )
    op.create_index("idx_cg_nodes_tenant_path", "context_graph_nodes", ["tenant_id", "path"])

    op.create_table(
        "context_graph_edges",
        sa.Column("edge_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, server_default="default"),
        sa.Column(
            "source_id",
            sa.Text(),
            sa.ForeignKey("context_graph_nodes.node_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "target_id",
            sa.Text(),
            sa.ForeignKey("context_graph_nodes.node_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("edge_type", sa.Text(), nullable=False),
        sa.Column("weight", sa.Float(), nullable=False, server_default="1.0"),
        sa.Column("metadata", json_type, nullable=False, server_default="{}"),
    )
    op.create_index(
        "idx_cg_edges_src_dst", "context_graph_edges", ["tenant_id", "source_id", "target_id"]
    )

    op.create_table(
        "green_lane_decisions",
        sa.Column("decision_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("repo", sa.Text(), nullable=False),
        sa.Column("pr_number", sa.Integer(), nullable=False),
        sa.Column("commit_sha", sa.Text(), nullable=False),
        sa.Column("approved", sa.Boolean(), nullable=False),
        sa.Column("risk_score", sa.Float(), nullable=False),
        sa.Column("risk_tier", sa.Text(), nullable=False),
        sa.Column("blocking_reasons", json_type, nullable=False, server_default="[]"),
        sa.Column(
            "decided_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
    )
    op.create_index(
        "idx_green_lane_repo_sha", "green_lane_decisions", ["tenant_id", "repo", "commit_sha"]
    )

    op.create_table(
        "review_finding_feedback",
        sa.Column("feedback_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("repo", sa.Text(), nullable=False),
        sa.Column("pr_number", sa.Integer(), nullable=False),
        sa.Column("rule_id", sa.Text(), nullable=False),
        sa.Column("vote", sa.Text(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=False, server_default=""),
        sa.Column("actor_user_id", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
    )
    op.create_index(
        "idx_review_feedback_rule", "review_finding_feedback", ["tenant_id", "rule_id"]
    )


def downgrade() -> None:
    """Drop AI Fabric tables and revert Squad team-tenancy columns."""
    op.drop_table("review_finding_feedback")
    op.drop_table("green_lane_decisions")
    op.drop_table("context_graph_edges")
    op.drop_table("context_graph_nodes")
    with op.batch_alter_table("squads") as batch_op:
        batch_op.drop_column("team_memory_json")
        batch_op.drop_column("budget_tier")
        batch_op.drop_column("organization")
