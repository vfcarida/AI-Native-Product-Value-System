# Runbook 19: PostgreSQL Connection & Migration Errors

| Field | Value |
| :--- | :--- |
| **Category** | Persistence / PostgreSQL & Aurora |
| **Severity** | P0 / SEV-1 (Production DB Down), P1 (Migration Failed) |
| **Error Codes** | `PVS-DB-001`, `PVS-DB-002`, `PVS-PERF-004` |
| **CLI Filter** | `pvs-diagnose --category=dependency --verbose` |

## Symptoms

- `asyncpg.PostgresConnectionError`, `OperationalError: connection refused`, or `too many connections`
- `SQLMigrationsCheck` reports missing migration files (`001`–`009`) or invalid SQL statements
- Migration aborts with `relation already exists` or lock timeout during upgrade
- L4 pgvector semantic cache queries fail with `type "vector" does not exist`

## Impact

- Feature flags, audit trails, outcome measurements, checkpoints, and L4 semantic caching cannot persist state.

## Quick Diagnosis

```bash
# Verify all SQL migration scripts (001-009) and dependencies
pvs-diagnose --category=dependency --verbose --fix

# Inspect migration inventory and idempotency guards
python -c "import pathlib; print(sorted(p.name for p in pathlib.Path('migrations').glob('*.sql')))"
```

## Common Root Causes & Remediation

### Cause 1: Non-Idempotent DDL or Lock Contention During Migration (`PVS-DB-002`)
Verify every migration under `migrations/` uses idempotent guards (`CREATE TABLE IF NOT EXISTS`, `CREATE INDEX IF NOT EXISTS`, `DO $$ ... END $$`) and never acquires long `ACCESS EXCLUSIVE` locks during peak traffic. Test every migration against staging snapshots first.

### Cause 2: Connection Pool Exhaustion or TLS/Security Group Refusal (`PVS-DB-001`)
```bash
# Inspect active PostgreSQL connections and idle-in-transaction sessions
psql "${DATABASE_URL}" -c "SELECT state, count(*) FROM pg_stat_activity GROUP BY state;"
```
Ensure `sslmode=require` (Aurora default), verify EKS node security group ingress on port 5432, and route bursts through PgBouncer / RDS Proxy.

### Cause 3: Missing `pgvector` Extension for L4 Semantic Cache (`PVS-PERF-004`)
```sql
CREATE EXTENSION IF NOT EXISTS vector;
```

## Verification & Prevention

- Validate all migrations `001`–`009` in CI against an ephemeral Postgres container before tagging a release.
- Maintain automated Aurora continuous backups and test point-in-time recovery (PITR) per [Disaster Recovery Plan](../../operations/disaster-recovery-plan.md).

## Escalation

For Aurora writer failover failures or suspected data corruption, stop write traffic and page Database / Infrastructure SRE On-Call immediately.

Back to [Troubleshooting Hub](../index.md) · [Quick Reference](../quick_reference.md).
