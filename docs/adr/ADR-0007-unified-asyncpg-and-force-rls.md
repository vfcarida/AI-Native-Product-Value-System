---
status: accepted
date: 2026-12-23
decision-makers:
  - "@platform-architecture"
  - "@security-engineering"
consulted:
  - "@sre-team"
---

# ADR-0007: Unified `asyncpg` Pooling, 51-Table Fail-Closed `FORCE ROW LEVEL SECURITY`, and Redis Multi-Pod Coordination

**Status**: Accepted  
**Date**: 2026-12-23  
**Authors**: @platform-architecture, @security-engineering  
**Related Requirements**: REQ-SEC-004, REQ-PERSIST-001  
**Related Code**: `src/product_value_system/persistence/postgres_db.py`, `alembic/versions/017_wave24_force_rls_and_legacy_tenancy.py`  

## Context

Waves 17–19 introduced five PostgreSQL stores (`PostgresSkillRegistryStore`, `PostgresMissionStore`, `PostgresShadowParityStore`, `PostgresRetrospectiveStore`, and `PostgresSREIncidentStore`) importing an undeclared `psycopg_pool` dependency instead of reusing the shared `asyncpg` `PostgresDatabase` pool. Concurrently:
- 21 legacy multi-tenant tables from Migrations `001`–`008` lacked PostgreSQL Row-Level Security (`RLS`), and existing `013`–`016` policies omitted `FORCE ROW LEVEL SECURITY` (allowing table owners to bypass RLS) and could match empty string `''` when `app.current_tenant` was unset.
- `DistributedRateLimiter` executed non-atomic Redis pipelines and kept unbounded local fallback dictionaries; `MissionCollaborationHub`, `IDPEventBus`, and `IDPBackgroundScheduler` held pod-local in-memory state without cross-pod fan-out or leader election.

## Decision

1. **Single PostgreSQL Async Driver (`asyncpg`)**: Migrate all five Wave 17–19 Postgres stores onto the shared `PostgresDatabase` (`asyncpg`) pool (`execute_for_tenant`, `fetch_for_tenant`, `fetchrow_for_tenant`), preserving shared pool ownership (`_owns_db = False`) on store close.
2. **Fail-Closed 51-Table `FORCE ROW LEVEL SECURITY` (Alembic `017` / `ab1234567890`)**: Add `tenant_id` (default `'default'`) to the 10 legacy tables missing tenant partition columns and enforce BOTH `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY` with `NULLIF(current_setting('app.current_tenant', true), '')` across all 51 multi-tenant tables.
3. **Atomic Multi-Pod Redis Coordination**: Upgrade `DistributedRateLimiter` to atomic Redis Lua `EVAL` with an `OrderedDict` LRU-bounded fallback (`max_local_keys=10_000`), wire Redis pub/sub cross-pod fan-out into `MissionCollaborationHub` and `IDPEventBus`, and guard `IDPBackgroundScheduler` sweeps with an atomic `SET NX EX` leader lease.

## Alternatives Considered

### 1. Add `psycopg-pool` Alongside `asyncpg`

**Pros**:
- Keeps Wave 17–19 store query syntax untouched in the short term

**Cons**:
- Doubles PostgreSQL connection pools per worker process
- Bloats production container footprint and diverges placeholder and JSONB semantics across stores

**Verdict**: Rejected due to connection pool fragmentation and operational overhead.

### 2. Application-Only `WHERE tenant_id = $1` Filtering

**Pros**:
- No database-level migration or `SET LOCAL app.current_tenant` session context required

**Cons**:
- A single omitted `WHERE` clause exposes cross-tenant data across enterprise customers
- Fails defense-in-depth multi-tenant isolation requirements for SOC 2 and ISO 27001

**Verdict**: Rejected — PostgreSQL kernel `FORCE ROW LEVEL SECURITY` enforces fail-closed isolation even for table-owning roles.

## Consequences

### Positive

- Single shared `asyncpg` pool across all 13+ PostgreSQL stores with deterministic lifecycle teardown
- Fail-closed tenant isolation enforced at the PostgreSQL kernel layer across all 51 multi-tenant tables
- Atomic Redis rate limiting and cross-pod event/collaboration fan-out for multi-replica Kubernetes deployments

### Negative

- Breaking change (`v7.0.0`): any PostgreSQL query executed without `SET LOCAL app.current_tenant` now fails closed (`0` rows returned), even when executed by the table owner
- Requires applying Alembic revision `ab1234567890` before rolling out `v7.0.0+` pods

### Neutral

- `scripts/day2-ops-verify.py` and `tests/integration/test_postgres_rls_live.py` continuously verify 51/51 `FORCE RLS` parity in CI

## Implementation Plan

1. Refactor the five Wave 17–19 stores onto `PostgresDatabase` (`asyncpg`).
2. Author Alembic migration `ab1234567890` enabling and forcing fail-closed RLS on all 51 multi-tenant tables.
3. Upgrade Redis rate limiting to Lua `EVAL` and wire pub/sub fan-out and leader election leases.

## Validation

- [x] `alembic upgrade head` reaches single linear head `ab1234567890`
- [x] `tests/integration/test_postgres_rls_live.py` verifies `51/51` `relrowsecurity=true` and `relforcerowsecurity=true` on live PostgreSQL 16
- [x] `scripts/day2-ops-verify.py` passes against live PostgreSQL 16 and Redis

## References

- [PostgreSQL Row Security Policies](https://www.postgresql.org/docs/16/ddl-rowsecurity.html)
- Alembic Migration 017: `alembic/versions/017_wave24_force_rls_and_legacy_tenancy.py`

## Metadata

```yaml
id: ADR-0007
status: accepted
date: '2026-12-23'
authors:
- platform-architecture
- security-engineering
supersedes: []
related_requirements:
- REQ-SEC-004
- REQ-PERSIST-001
related_code:
- src/product_value_system/persistence/postgres_db.py
- alembic/versions/017_wave24_force_rls_and_legacy_tenancy.py
tags:
- persistence
- postgres
- rls
- redis
- multi-tenant
```
