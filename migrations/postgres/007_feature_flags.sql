-- Migration 007 (PostgreSQL 14+): Feature Flag Service, Targeting Rules,
-- Progressive Rollouts, A/B Test Variants, Evaluation Analytics, and Audit Trail (W3-03).
-- Follows repository numbering under migrations/postgres/ (001..006 precede this file).

BEGIN;

-- 1. Core feature flag definitions (soft-deletable via deleted_at)
CREATE TABLE IF NOT EXISTS feature_flags (
    id SERIAL PRIMARY KEY,
    key VARCHAR(255) NOT NULL UNIQUE CHECK (key ~ '^[a-z][a-z0-9_-]{1,63}$'),
    name VARCHAR(255) NOT NULL,
    description TEXT,
    enabled BOOLEAN NOT NULL DEFAULT FALSE,
    default_value BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by VARCHAR(255) NOT NULL DEFAULT 'system',
    tags VARCHAR(255)[] NOT NULL DEFAULT '{}',
    deleted_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_feature_flags_key
    ON feature_flags(key);
CREATE INDEX IF NOT EXISTS idx_feature_flags_enabled
    ON feature_flags(enabled)
    WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_feature_flags_tags
    ON feature_flags USING GIN (tags);

-- 2. Targeting rules (user_whitelist, user_blacklist, cohort, custom AND/OR groups)
CREATE TABLE IF NOT EXISTS flag_targeting_rules (
    id SERIAL PRIMARY KEY,
    flag_id INTEGER NOT NULL REFERENCES feature_flags(id) ON DELETE CASCADE,
    rule_type VARCHAR(50) NOT NULL CHECK (
        rule_type IN ('user_whitelist', 'user_blacklist', 'cohort', 'custom')
    ),
    rule_data JSONB NOT NULL,
    priority INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_targeting_rules_flag_id
    ON flag_targeting_rules(flag_id, priority DESC);
CREATE INDEX IF NOT EXISTS idx_targeting_rules_data
    ON flag_targeting_rules USING GIN (rule_data);

-- 3. Gradual rollout configuration (at most one active rollout per flag)
CREATE TABLE IF NOT EXISTS flag_rollouts (
    id SERIAL PRIMARY KEY,
    flag_id INTEGER NOT NULL REFERENCES feature_flags(id) ON DELETE CASCADE,
    percentage INTEGER NOT NULL CHECK (percentage >= 0 AND percentage <= 100),
    start_date TIMESTAMPTZ,
    end_date TIMESTAMPTZ,
    status VARCHAR(50) NOT NULL DEFAULT 'active' CHECK (
        status IN ('active', 'paused', 'completed')
    ),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_flag_rollouts_dates CHECK (
        start_date IS NULL OR end_date IS NULL OR end_date >= start_date
    )
);

CREATE INDEX IF NOT EXISTS idx_rollouts_flag_id
    ON flag_rollouts(flag_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_flag_rollouts_one_active
    ON flag_rollouts(flag_id)
    WHERE status = 'active';

-- 4. Multi-variate A/B testing variant allocations
CREATE TABLE IF NOT EXISTS flag_variants (
    id SERIAL PRIMARY KEY,
    flag_id INTEGER NOT NULL REFERENCES feature_flags(id) ON DELETE CASCADE,
    variant_key VARCHAR(255) NOT NULL,
    variant_name VARCHAR(255),
    weight INTEGER NOT NULL CHECK (weight >= 0 AND weight <= 100),
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_flag_variants_key UNIQUE (flag_id, variant_key)
);

CREATE INDEX IF NOT EXISTS idx_variants_flag_id
    ON flag_variants(flag_id);

-- 5. Evaluation analytics ledger
-- For deployments exceeding 100M evaluation rows, convert to declarative monthly
-- range partitioning: PARTITION BY RANGE (timestamp) with pg_partman retention.
CREATE TABLE IF NOT EXISTS flag_evaluations (
    id BIGSERIAL PRIMARY KEY,
    flag_id INTEGER NOT NULL REFERENCES feature_flags(id) ON DELETE CASCADE,
    user_id VARCHAR(255) NOT NULL,
    variant VARCHAR(255),
    enabled BOOLEAN NOT NULL,
    reason VARCHAR(255) NOT NULL DEFAULT '',
    timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_evaluations_flag_user
    ON flag_evaluations(flag_id, user_id);
CREATE INDEX IF NOT EXISTS idx_evaluations_flag_timestamp
    ON flag_evaluations(flag_id, timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_evaluations_timestamp
    ON flag_evaluations(timestamp DESC);

-- 6. Immutable mutation audit trail (who, what, old/new diff, when, why)
CREATE TABLE IF NOT EXISTS flag_audit_log (
    id BIGSERIAL PRIMARY KEY,
    flag_id INTEGER NOT NULL REFERENCES feature_flags(id) ON DELETE CASCADE,
    action VARCHAR(50) NOT NULL CHECK (
        action IN ('created', 'updated', 'deleted', 'toggled', 'targeting_updated')
    ),
    changed_by VARCHAR(255) NOT NULL,
    changes JSONB NOT NULL DEFAULT '{}'::jsonb,
    reason TEXT,
    timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_audit_log_flag_id
    ON flag_audit_log(flag_id, timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_audit_log_timestamp
    ON flag_audit_log(timestamp DESC);

-- Automatically maintain updated_at on every feature_flags row update
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS update_feature_flags_updated_at ON feature_flags;
CREATE TRIGGER update_feature_flags_updated_at
    BEFORE UPDATE ON feature_flags
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

INSERT INTO schema_migrations (version) VALUES (7) ON CONFLICT (version) DO NOTHING;

COMMIT;
