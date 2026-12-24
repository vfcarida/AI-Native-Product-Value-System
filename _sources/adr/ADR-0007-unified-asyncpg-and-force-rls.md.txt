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

## Context

Waves 17–19 introduced five PostgreSQL stores (`PostgresSkillRegistryStore`, `PostgresMissionStore`, `PostgresShadowParityStore`, `PostgresRetrospectiveStore`, and `PostgresSREIncidentStore`) importing an undeclared `psycopg_pool` dependency instead of reusing the shared `asyncpg` `PostgresDatabase` pool. Concurrently:
- 21 legacy multi-tenant tables from Migrations `001`–`008` lacked PostgreSQL Row-Level Security (`RLS`), and existing `013`–`016` policies omitted `FORCE ROW LEVEL SECURITY` (allowing table owners to bypass RLS) and could match empty string `''` when `app.current_tenant` was unset.
- `DistributedRateLimiter` executed non-atomic Redis pipelines and kept unbounded local fallback dictionaries; `MissionCollaborationHub`, `IDPEventBus`, and `IDPBackgroundScheduler` held pod-local in-memory state without cross-pod fan-out or leader election.

## Decision

1. **Single PostgreSQL Async Driver (`asyncpg`)**: Migrate all five Wave 17–19 Postgres stores onto the shared `PostgresDatabase` (`asyncpg`) pool (`execute_for_tenant`, `fetch_for_tenant`, `fetchrow_for_tenant`), preserving shared pool ownership (`_owns_db = False`) on store close.
2. **Fail-Closed 51-Table `FORCE ROW LEVEL SECURITY` (Alembic `017` / `ab1234567890`)**: Add `tenant_id` (default `'default'`) to the 10 legacy tables missing tenant partition columns and enforce BOTH `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY` with `NULLIF(current_setting('app.current_tenant', true), '')` across all 51 multi-tenant tables.
3. **Atomic Multi-Pod Redis Coordination**: Upgrade `DistributedRateLimiter` to atomic Redis Lua `EVAL` with an `OrderedDict` LRU-bounded fallback (`max_local_keys=10_000`), wire Redis pub/sub cross-pod fan-out into `MissionCollaborationHub` and `IDPEventBus`, and guard `IDPBackgroundScheduler` sweeps with an atomic `SET NX EX` leader lease.

## Alternatives Considered

- **Add `psycopg-pool` alongside `asyncpg`**: Rejected — doubles connection pools per worker, bloats container footprint, and diverges placeholder/JSONB semantics.
- **Application-only `WHERE tenant_id = $1` filtering**: Rejected — single query bug causes cross-tenant data leak; PostgreSQL kernel `FORCE RLS` enforces defense in depth even for table-owning app roles.

## Consequences

- **Breaking Change (`v7.0.0`)**: Any PostgreSQL query executed without `SET LOCAL app.current_tenant` now fails closed (`0` rows returned), even when executed by the table owner.
- **Operational Verification**: `scripts/day2-ops-verify.py` and `tests/integration/test_postgres_rls_live.py` enforce linear head `ab1234567890` and `51/51` `relrowsecurity=true` + `relforcerowsecurity=true` parity in CI.
