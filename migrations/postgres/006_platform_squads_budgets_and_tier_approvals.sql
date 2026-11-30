-- Migration 006 (PostgreSQL): Internal Engineering Platform squads, repositories,
-- Tier-1 multi-approver quorum decisions, and distributed FinOps budget ledger (v3.1.0)

CREATE TABLE IF NOT EXISTS squads (
    squad_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    tribe TEXT NOT NULL DEFAULT '',
    oidc_group_dn TEXT NOT NULL DEFAULT '',
    slack_channel_id TEXT NOT NULL DEFAULT '',
    jira_project_key TEXT NOT NULL DEFAULT '',
    monthly_budget_usd DOUBLE PRECISION NOT NULL DEFAULT 500.0,
    daily_budget_usd DOUBLE PRECISION NOT NULL DEFAULT 50.0,
    per_run_budget_usd DOUBLE PRECISION NOT NULL DEFAULT 5.0,
    soft_alert_pct DOUBLE PRECISION NOT NULL DEFAULT 0.80,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_pg_squads_oidc_group
    ON squads(oidc_group_dn);

CREATE TABLE IF NOT EXISTS repositories (
    repo_id TEXT PRIMARY KEY,
    squad_id TEXT NOT NULL REFERENCES squads(squad_id) ON DELETE CASCADE,
    github_full_name TEXT NOT NULL UNIQUE,
    default_branch TEXT NOT NULL DEFAULT 'main',
    tier TEXT NOT NULL CHECK (tier IN ('tier-1', 'tier-2', 'tier-3')),
    required_approvals INTEGER NOT NULL DEFAULT 1,
    required_roles_json JSONB NOT NULL DEFAULT '["approver"]'::jsonb,
    sandbox_image TEXT NOT NULL DEFAULT 'python:3.12-slim',
    allowed_egress_domains_json JSONB NOT NULL DEFAULT '["api.github.com"]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_pg_repositories_squad_tier
    ON repositories(squad_id, tier);

CREATE TABLE IF NOT EXISTS approval_decisions (
    decision_id TEXT PRIMARY KEY,
    approval_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    actor_user_id TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('approved', 'rejected')),
    comment TEXT NOT NULL DEFAULT '',
    decided_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (approval_id, actor_user_id)
);

CREATE INDEX IF NOT EXISTS idx_pg_approval_decisions_approval_tenant
    ON approval_decisions(approval_id, tenant_id, decided_at ASC);

CREATE TABLE IF NOT EXISTS budget_ledger (
    entry_id TEXT PRIMARY KEY,
    squad_id TEXT NOT NULL,
    run_id TEXT NOT NULL DEFAULT '',
    stage_name TEXT NOT NULL DEFAULT '',
    provider TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    cache_read_tokens INTEGER NOT NULL DEFAULT 0,
    sandbox_seconds DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    cost_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_pg_budget_ledger_squad_created
    ON budget_ledger(squad_id, created_at DESC);

CREATE TABLE IF NOT EXISTS budget_overrides (
    override_id TEXT PRIMARY KEY,
    squad_id TEXT NOT NULL,
    granted_by TEXT NOT NULL,
    additional_usd DOUBLE PRECISION NOT NULL,
    reason TEXT NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ,
    audit_event_id TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_pg_budget_overrides_squad_expires
    ON budget_overrides(squad_id, expires_at DESC);

-- Multi-tenant (Squad) Row Level Security (RLS) aligned with app.current_tenant
ALTER TABLE repositories ENABLE ROW LEVEL SECURITY;
ALTER TABLE approval_decisions ENABLE ROW LEVEL SECURITY;
ALTER TABLE budget_ledger ENABLE ROW LEVEL SECURITY;
ALTER TABLE budget_overrides ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE tablename = 'repositories' AND policyname = 'tenant_isolation_repositories'
    ) THEN
        CREATE POLICY tenant_isolation_repositories ON repositories
            USING (
                current_setting('app.current_tenant', true) IS NULL
                OR current_setting('app.current_tenant', true) = ''
                OR squad_id = current_setting('app.current_tenant', true)
            );
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE tablename = 'approval_decisions'
          AND policyname = 'tenant_isolation_approval_decisions'
    ) THEN
        CREATE POLICY tenant_isolation_approval_decisions ON approval_decisions
            USING (
                current_setting('app.current_tenant', true) IS NULL
                OR current_setting('app.current_tenant', true) = ''
                OR tenant_id = current_setting('app.current_tenant', true)
            );
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE tablename = 'budget_ledger' AND policyname = 'tenant_isolation_budget_ledger'
    ) THEN
        CREATE POLICY tenant_isolation_budget_ledger ON budget_ledger
            USING (
                current_setting('app.current_tenant', true) IS NULL
                OR current_setting('app.current_tenant', true) = ''
                OR squad_id = current_setting('app.current_tenant', true)
            );
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE tablename = 'budget_overrides' AND policyname = 'tenant_isolation_budget_overrides'
    ) THEN
        CREATE POLICY tenant_isolation_budget_overrides ON budget_overrides
            USING (
                current_setting('app.current_tenant', true) IS NULL
                OR current_setting('app.current_tenant', true) = ''
                OR squad_id = current_setting('app.current_tenant', true)
            );
    END IF;
END
$$;

INSERT INTO schema_migrations (version) VALUES (6) ON CONFLICT (version) DO NOTHING;
