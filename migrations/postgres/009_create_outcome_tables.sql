-- Migration 009 (postgres): Outcome Measurement, Causal Attribution & Learning Loop Tables (W7-03 / CAP-003)
-- Target: PostgreSQL 14+
-- Mirrors deploy/migrations/008_create_outcome_tables.sql in sequential migrations/postgres/ order.
-- Safe to apply multiple times (idempotent DDL).

BEGIN;

CREATE TABLE IF NOT EXISTS outcome_definitions (
    use_case                TEXT PRIMARY KEY,
    outcome_type            TEXT NOT NULL,
    metric_name             TEXT NOT NULL,
    measurement_method      TEXT NOT NULL,
    direction               TEXT NOT NULL DEFAULT 'higher_is_better',
    baseline_value          DOUBLE PRECISION,
    target_value            DOUBLE PRECISION,
    measurement_window_days INTEGER NOT NULL DEFAULT 90,
    attribution_method      TEXT NOT NULL DEFAULT 'auto',
    unit_value_usd          DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    data_source             TEXT NOT NULL,
    description             TEXT NOT NULL,
    success_criteria        TEXT NOT NULL,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_outcome_defs_window_positive CHECK (measurement_window_days > 0),
    CONSTRAINT chk_outcome_defs_direction CHECK (
        direction IN ('higher_is_better', 'lower_is_better')
    )
);

CREATE TABLE IF NOT EXISTS ai_recommendations (
    recommendation_id       TEXT PRIMARY KEY,
    use_case                TEXT NOT NULL,
    product_id              TEXT NOT NULL,
    squad_id                TEXT,
    model_name              TEXT NOT NULL DEFAULT 'unknown',
    temperature             DOUBLE PRECISION NOT NULL DEFAULT 0.7,
    prompt_chars            INTEGER NOT NULL DEFAULT 0,
    context_items           INTEGER NOT NULL DEFAULT 0,
    implemented             BOOLEAN NOT NULL DEFAULT TRUE,
    launched_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    status                  TEXT NOT NULL DEFAULT 'tracking',
    metadata                JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_ai_rec_status CHECK (
        status IN ('registered', 'tracking', 'completed', 'cancelled')
    ),
    CONSTRAINT chk_ai_rec_temperature CHECK (temperature >= 0.0 AND temperature <= 2.0)
);

CREATE INDEX IF NOT EXISTS idx_ai_recommendations_use_case
    ON ai_recommendations (use_case, launched_at DESC);

CREATE INDEX IF NOT EXISTS idx_ai_recommendations_status
    ON ai_recommendations (status);

CREATE TABLE IF NOT EXISTS outcome_checkpoints (
    id                      BIGSERIAL PRIMARY KEY,
    recommendation_id       TEXT NOT NULL,
    window_days             INTEGER NOT NULL,
    due_at                  TIMESTAMPTZ NOT NULL,
    completed_at            TIMESTAMPTZ,
    status                  TEXT NOT NULL DEFAULT 'pending',
    CONSTRAINT uq_outcome_checkpoints_window UNIQUE (recommendation_id, window_days),
    CONSTRAINT fk_outcome_checkpoints_rec FOREIGN KEY (recommendation_id)
        REFERENCES ai_recommendations (recommendation_id)
        ON DELETE CASCADE,
    CONSTRAINT chk_outcome_checkpoints_window CHECK (window_days > 0),
    CONSTRAINT chk_outcome_checkpoints_status CHECK (
        status IN ('pending', 'completed', 'missed', 'skipped')
    )
);

CREATE INDEX IF NOT EXISTS idx_outcome_checkpoints_due
    ON outcome_checkpoints (due_at ASC)
    WHERE status = 'pending';

CREATE TABLE IF NOT EXISTS outcome_measurements (
    id                      BIGSERIAL PRIMARY KEY,
    measurement_id          TEXT NOT NULL UNIQUE,
    recommendation_id       TEXT NOT NULL,
    use_case                TEXT NOT NULL,
    outcome_type            TEXT NOT NULL,
    metric_name             TEXT NOT NULL,
    window_days             INTEGER NOT NULL,
    metric_value            DOUBLE PRECISION NOT NULL,
    baseline_value          DOUBLE PRECISION,
    used_ai_recommendation  BOOLEAN NOT NULL DEFAULT TRUE,
    period                  TEXT NOT NULL DEFAULT 'post',
    data_source             TEXT NOT NULL DEFAULT 'manual',
    measured_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    covariates              JSONB NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT fk_outcome_measurements_rec FOREIGN KEY (recommendation_id)
        REFERENCES ai_recommendations (recommendation_id)
        ON DELETE CASCADE,
    CONSTRAINT chk_outcome_measurements_period CHECK (period IN ('pre', 'post'))
);

CREATE INDEX IF NOT EXISTS idx_outcome_measurements_rec_time
    ON outcome_measurements (recommendation_id, measured_at DESC);

CREATE INDEX IF NOT EXISTS idx_outcome_measurements_use_case_time
    ON outcome_measurements (use_case, measured_at DESC);

CREATE TABLE IF NOT EXISTS outcome_attributions (
    id                      BIGSERIAL PRIMARY KEY,
    attribution_id          TEXT NOT NULL UNIQUE,
    recommendation_id       TEXT NOT NULL,
    use_case                TEXT NOT NULL,
    outcome_type            TEXT NOT NULL,
    attribution_method      TEXT NOT NULL,
    treatment_effect        DOUBLE PRECISION NOT NULL,
    ci_lower                DOUBLE PRECISION NOT NULL,
    ci_upper                DOUBLE PRECISION NOT NULL,
    p_value                 DOUBLE PRECISION NOT NULL,
    attribution_confidence  DOUBLE PRECISION NOT NULL,
    baseline_outcome        DOUBLE PRECISION NOT NULL,
    actual_outcome          DOUBLE PRECISION NOT NULL,
    counterfactual_outcome  DOUBLE PRECISION NOT NULL,
    attributed_value_usd    DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    sample_size             INTEGER NOT NULL,
    measured_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    notes                   TEXT NOT NULL DEFAULT '',
    CONSTRAINT fk_outcome_attributions_rec FOREIGN KEY (recommendation_id)
        REFERENCES ai_recommendations (recommendation_id)
        ON DELETE CASCADE,
    CONSTRAINT chk_outcome_attributions_conf CHECK (
        attribution_confidence >= 0.0 AND attribution_confidence <= 1.0
    ),
    CONSTRAINT chk_outcome_attributions_sample CHECK (sample_size >= 1)
);

CREATE INDEX IF NOT EXISTS idx_outcome_attributions_use_case
    ON outcome_attributions (use_case, measured_at DESC);

CREATE TABLE IF NOT EXISTS learning_loop_feedback (
    id                      BIGSERIAL PRIMARY KEY,
    feedback_id             TEXT NOT NULL UNIQUE,
    recommendation_id       TEXT NOT NULL,
    recommendation_type     TEXT NOT NULL,
    outcome_success         BOOLEAN NOT NULL,
    outcome_value           DOUBLE PRECISION NOT NULL,
    attribution_confidence  DOUBLE PRECISION NOT NULL,
    cycle_time_hours        DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    successful_patterns     JSONB NOT NULL DEFAULT '[]'::jsonb,
    failure_patterns        JSONB NOT NULL DEFAULT '[]'::jsonb,
    suggested_improvements  JSONB NOT NULL DEFAULT '[]'::jsonb,
    sample_size             INTEGER NOT NULL DEFAULT 1,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT fk_learning_feedback_rec FOREIGN KEY (recommendation_id)
        REFERENCES ai_recommendations (recommendation_id)
        ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_learning_feedback_type_time
    ON learning_loop_feedback (recommendation_type, created_at DESC);

CREATE TABLE IF NOT EXISTS learning_config_updates (
    id                      BIGSERIAL PRIMARY KEY,
    update_id               TEXT NOT NULL UNIQUE,
    recommendation_type     TEXT NOT NULL,
    parameter_name          TEXT NOT NULL,
    previous_value          TEXT,
    new_value               TEXT NOT NULL,
    reason                  TEXT NOT NULL,
    feedback_id             TEXT,
    applied_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_learning_config_updates_type_time
    ON learning_config_updates (recommendation_type, applied_at DESC);

INSERT INTO schema_migrations (version) VALUES (9) ON CONFLICT (version) DO NOTHING;

COMMIT;
