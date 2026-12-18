"""Add Product Value Platform tables (initiatives, memories, discovery, simulations, copilot, board).

Revision ID: 3a4b5c6d7e8f
Revises: 293a4b5c6d7e
Create Date: 2026-12-18
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "3a4b5c6d7e8f"
down_revision: str | None = "293a4b5c6d7e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create Product Value Platform lifecycle tables for Wave 11 (v5.1.0+)."""
    json_type = sa.JSON().with_variant(JSONB(), "postgresql")
    now_default = sa.text("CURRENT_TIMESTAMP")

    op.create_table(
        "initiatives",
        sa.Column("initiative_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, server_default="default"),
        sa.Column("product_name", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("problem_statement", sa.Text(), nullable=False, server_default=""),
        sa.Column("target_outcome", sa.Text(), nullable=False, server_default=""),
        sa.Column("stage", sa.Text(), nullable=False, server_default="discovery"),
        sa.Column("owner_id", sa.Text(), nullable=False, server_default="system"),
        sa.Column("repo_ids_json", json_type, nullable=False, server_default="[]"),
        sa.Column("ost_json", json_type, nullable=False, server_default="{}"),
        sa.Column("metadata_json", json_type, nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default),
    )
    op.create_index("idx_initiatives_tenant_stage", "initiatives", ["tenant_id", "stage"])

    op.create_table(
        "product_memories",
        sa.Column("memory_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, server_default="default"),
        sa.Column("initiative_id", sa.Text(), nullable=True),
        sa.Column("scope", sa.Text(), nullable=False, server_default="product"),
        sa.Column("category", sa.Text(), nullable=False, server_default="customer_insight"),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("provenance", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.Text(), nullable=False, server_default="pending_review"),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="0.85"),
        sa.Column("checksum_sha256", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.Text(), nullable=False, server_default="system"),
        sa.Column("reviewed_by", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default),
    )
    op.create_index("idx_product_memories_tenant_status", "product_memories", ["tenant_id", "status"])

    op.create_table(
        "discovery_artifacts",
        sa.Column("artifact_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, server_default="default"),
        sa.Column("initiative_id", sa.Text(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False, server_default="interview"),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("raw_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("structured_json", json_type, nullable=False, server_default="{}"),
        sa.Column("created_by", sa.Text(), nullable=False, server_default="system"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default),
    )
    op.create_index(
        "idx_discovery_artifacts_tenant_init", "discovery_artifacts", ["tenant_id", "initiative_id"]
    )

    op.create_table(
        "simulation_sessions",
        sa.Column("session_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, server_default="default"),
        sa.Column("initiative_id", sa.Text(), nullable=True),
        sa.Column("scenario_id", sa.Text(), nullable=False),
        sa.Column("scenario_name", sa.Text(), nullable=False, server_default=""),
        sa.Column("prompt_context", sa.Text(), nullable=False, server_default=""),
        sa.Column("persona_ids_json", json_type, nullable=False, server_default="[]"),
        sa.Column("transcript_json", json_type, nullable=False, server_default="[]"),
        sa.Column("feedback_json", json_type, nullable=False, server_default="{}"),
        sa.Column("realism_json", json_type, nullable=False, server_default="{}"),
        sa.Column("disclaimer", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.Text(), nullable=False, server_default="system"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default),
    )
    op.create_index(
        "idx_simulation_sessions_tenant_init", "simulation_sessions", ["tenant_id", "initiative_id"]
    )

    op.create_table(
        "product_experiments",
        sa.Column("experiment_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, server_default="default"),
        sa.Column("initiative_id", sa.Text(), nullable=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("hypothesis", sa.Text(), nullable=False, server_default=""),
        sa.Column("design_json", json_type, nullable=False, server_default="{}"),
        sa.Column("power_result_json", json_type, nullable=False, server_default="{}"),
        sa.Column("status", sa.Text(), nullable=False, server_default="draft"),
        sa.Column("created_by", sa.Text(), nullable=False, server_default="system"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default),
    )

    op.create_table(
        "copilot_sessions",
        sa.Column("session_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, server_default="default"),
        sa.Column("initiative_id", sa.Text(), nullable=True),
        sa.Column("active_route", sa.Text(), nullable=False, server_default="/studio"),
        sa.Column("context_pills_json", json_type, nullable=False, server_default="[]"),
        sa.Column("title", sa.Text(), nullable=False, server_default="New Copilot Session"),
        sa.Column("created_by", sa.Text(), nullable=False, server_default="system"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default),
    )

    op.create_table(
        "copilot_messages",
        sa.Column("message_id", sa.Text(), primary_key=True),
        sa.Column("session_id", sa.Text(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False, server_default="default"),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("tool_calls_json", json_type, nullable=False, server_default="[]"),
        sa.Column("genui_cards_json", json_type, nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default),
    )
    op.create_index("idx_copilot_messages_session", "copilot_messages", ["session_id", "created_at"])

    op.create_table(
        "work_items",
        sa.Column("item_id", sa.Text(), primary_key=True),
        sa.Column("tenant_id", sa.Text(), nullable=False, server_default="default"),
        sa.Column("initiative_id", sa.Text(), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("column_name", sa.Text(), nullable=False, server_default="discovery"),
        sa.Column("assignee_type", sa.Text(), nullable=False, server_default="human"),
        sa.Column("assignee_id", sa.Text(), nullable=False, server_default=""),
        sa.Column("spec_id", sa.Text(), nullable=True),
        sa.Column("run_id", sa.Text(), nullable=True),
        sa.Column("external_ref", sa.Text(), nullable=False, server_default=""),
        sa.Column("metadata_json", json_type, nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default),
    )
    op.create_index("idx_work_items_tenant_col", "work_items", ["tenant_id", "column_name"])


def downgrade() -> None:
    """Drop Wave 11 Product Value Platform tables."""
    op.drop_index("idx_work_items_tenant_col", table_name="work_items")
    op.drop_table("work_items")
    op.drop_index("idx_copilot_messages_session", table_name="copilot_messages")
    op.drop_table("copilot_messages")
    op.drop_table("copilot_sessions")
    op.drop_table("product_experiments")
    op.drop_index("idx_simulation_sessions_tenant_init", table_name="simulation_sessions")
    op.drop_table("simulation_sessions")
    op.drop_index("idx_discovery_artifacts_tenant_init", table_name="discovery_artifacts")
    op.drop_table("discovery_artifacts")
    op.drop_index("idx_product_memories_tenant_status", table_name="product_memories")
    op.drop_table("product_memories")
    op.drop_index("idx_initiatives_tenant_stage", table_name="initiatives")
    op.drop_table("initiatives")
