-- Migration 008: Saga Pattern Durable State Tables (W5-01 / ADR-009)
-- Target: PostgreSQL 14+
-- Safe to apply multiple times (idempotent DDL).

BEGIN;

CREATE TABLE IF NOT EXISTS sagas (
    id              BIGSERIAL PRIMARY KEY,
    saga_id         TEXT NOT NULL UNIQUE,
    status          TEXT NOT NULL,
    version         BIGINT NOT NULL DEFAULT 1,
    started_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at    TIMESTAMPTZ,
    error           TEXT,
    metadata        JSONB NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT chk_sagas_status CHECK (
        status IN (
            'PENDING',
            'RUNNING',
            'COMPENSATING',
            'COMPLETED',
            'FAILED',
            'COMPENSATED',
            'ABANDONED'
        )
    ),
    CONSTRAINT chk_sagas_version_positive CHECK (version >= 1)
);

CREATE INDEX IF NOT EXISTS idx_sagas_status
    ON sagas (status);

CREATE INDEX IF NOT EXISTS idx_sagas_incomplete_started_at
    ON sagas (started_at ASC)
    WHERE status IN ('RUNNING', 'COMPENSATING');

CREATE INDEX IF NOT EXISTS idx_sagas_updated_at
    ON sagas (updated_at DESC);

CREATE INDEX IF NOT EXISTS idx_sagas_completed_at
    ON sagas (completed_at)
    WHERE completed_at IS NOT NULL;

CREATE TABLE IF NOT EXISTS saga_steps (
    id              BIGSERIAL PRIMARY KEY,
    saga_id         TEXT NOT NULL,
    step_number     INTEGER NOT NULL,
    step_id         TEXT NOT NULL,
    action          TEXT NOT NULL,
    compensation    TEXT,
    status          TEXT NOT NULL,
    result          JSONB,
    error           TEXT,
    retries         INTEGER NOT NULL DEFAULT 0,
    duration_ms     DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    started_at      TIMESTAMPTZ,
    completed_at    TIMESTAMPTZ,
    metadata        JSONB NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT uq_saga_steps_order UNIQUE (saga_id, step_number),
    CONSTRAINT fk_saga_steps_saga FOREIGN KEY (saga_id)
        REFERENCES sagas (saga_id)
        ON DELETE CASCADE,
    CONSTRAINT chk_saga_steps_number_positive CHECK (step_number >= 1),
    CONSTRAINT chk_saga_steps_retries_non_negative CHECK (retries >= 0),
    CONSTRAINT chk_saga_steps_status CHECK (
        status IN (
            'PENDING',
            'RUNNING',
            'COMPLETED',
            'FAILED',
            'COMPENSATING',
            'COMPENSATED',
            'COMPENSATION_FAILED',
            'SKIPPED'
        )
    )
);

CREATE INDEX IF NOT EXISTS idx_saga_steps_saga_id
    ON saga_steps (saga_id, step_number ASC);

CREATE TABLE IF NOT EXISTS saga_idempotency_keys (
    idempotency_key TEXT PRIMARY KEY,
    value_json      JSONB NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at      TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_saga_idempotency_expires_at
    ON saga_idempotency_keys (expires_at);

INSERT INTO schema_migrations (version) VALUES (8) ON CONFLICT (version) DO NOTHING;

COMMIT;
