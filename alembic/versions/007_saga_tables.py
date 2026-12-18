"""Create Saga pattern durable state, step, and idempotency tables (W5-01 / Wave 9.1).

Revision ID: 0718293a4b5c
Revises: f60718293a4b
Create Date: 2026-12-18
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0718293a4b5c"
down_revision: str | None = "f60718293a4b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create saga tables matching ``migrations/postgres/008_saga_tables.sql``."""
    json_type = sa.JSON().with_variant(JSONB(), "postgresql")
    now_default = sa.text("CURRENT_TIMESTAMP")

    op.create_table(
        "sagas",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("saga_id", sa.Text(), nullable=False, unique=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False, server_default="1"),
        sa.Column(
            "started_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("metadata", json_type, nullable=False, server_default="{}"),
    )
    op.create_index("idx_sagas_status", "sagas", ["status"])
    op.create_index("idx_sagas_updated_at", "sagas", ["updated_at"])

    op.create_table(
        "saga_steps",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "saga_id",
            sa.Text(),
            sa.ForeignKey("sagas.saga_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("step_number", sa.Integer(), nullable=False),
        sa.Column("step_id", sa.Text(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("compensation", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("result", json_type, nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("retries", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duration_ms", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metadata", json_type, nullable=False, server_default="{}"),
        sa.UniqueConstraint("saga_id", "step_number", name="uq_saga_steps_order"),
    )
    op.create_index("idx_saga_steps_saga_id", "saga_steps", ["saga_id", "step_number"])

    op.create_table(
        "saga_idempotency_keys",
        sa.Column("idempotency_key", sa.Text(), primary_key=True),
        sa.Column("value_json", json_type, nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=now_default
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("idx_saga_idempotency_expires_at", "saga_idempotency_keys", ["expires_at"])


def downgrade() -> None:
    """Drop saga tables in reverse foreign-key order."""
    op.drop_table("saga_idempotency_keys")
    op.drop_table("saga_steps")
    op.drop_table("sagas")
