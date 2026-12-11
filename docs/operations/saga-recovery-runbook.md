# Saga Crash Recovery Runbook (W5-01 / ADR-009)

This runbook guides on-call engineers through startup recovery, zombie saga remediation, `ABANDONED` saga resolution, persistence migration, and emergency rollback of W5-01 Saga Pattern orchestration.

## 1. Quick Signals & States

| State | Meaning | Automated Recovery? |
| --- | --- | --- |
| `RUNNING` | Process was executing forward steps (or terminated mid-flight). | Yes — `SagaRecovery.recover_all()` resumes forward unless error indicates a permanent fault or age exceeds `zombie_timeout_hours`. |
| `COMPENSATING` | Rollback began but did not finish before shutdown. | Yes — always resumed `BACKWARD`, skipping steps already persisted as `COMPENSATED`. |
| `ABANDONED` | Compensation exhausted retries (`compensation.max_retries`) or automated recovery failed. | **No** — triggers `CRITICAL` log (`saga.abandoned` / `saga.recovery.failed`); requires operator triage. |
| `COMPLETED` / `COMPENSATED` | Terminal clean states. | None; pruned by `cleanup_completed_sagas(retention_days)`. |

## 2. Startup Automatic Recovery

Ensure workflow step callables are registered via `coordinator.register_saga_definition(saga_id, steps)` (or supply `steps_by_saga` directly) before running startup recovery:

```python
from product_value_system.orchestrator import SagaCoordinator, SagaRecovery

coordinator = SagaCoordinator.from_config("config/saga_configuration.yaml")
await coordinator.persistence.initialize()
recovery = SagaRecovery(coordinator, zombie_timeout_hours=24.0, concurrency=10)
results = await recovery.recover_all(steps_by_saga=registered_workflows)
```

Steps backed solely by `CompensationRegistry` (with JSON-serializable metadata) can compensate backward after restart even when inline lambdas are unavailable.

## 3. Triaging Zombie Sagas (`> 24h`)

1. List zombies:
   ```python
   zombies = await recovery.discover_zombie_sagas()
   ```
2. Inspect full step history with `await coordinator.get_history(saga_id)`.
3. Confirm no active worker still owns the saga (optimistic locking on `sagas.version` guards concurrent updates with `SagaOptimisticLockError`).
4. `recover_all()` automatically forces `RecoveryStrategy.BACKWARD` for sagas older than `zombie_timeout_hours` (default `24.0`).

## 4. Resolving `ABANDONED` Sagas

1. Locate the `CRITICAL` log entry containing `saga_id` and `failed` step diagnostics.
2. Fetch checkpoint details (`coordinator.get_history(saga_id)`) to separate `COMPENSATED` steps from `COMPENSATION_FAILED` steps.
3. Restore the downstream dependency causing the compensation failure (e.g., database availability, expired API token rotated in Secrets Manager).
4. Choose the safe operator action:
   - **Retry rollback (preferred):**
     ```python
     res = await recovery.force_compensate(saga_id, steps=steps, reason="ticket-INC-1234")
     ```
     Already-compensated steps are skipped automatically; only remaining `COMPLETED`, `COMPENSATING`, or `COMPENSATION_FAILED` steps run.
   - **Mark resolved externally (after manual verification in target systems):**
     ```python
     res = await recovery.force_complete(saga_id, reason="reconciled-manually-INC-1234")
     ```

## 5. Persistence & Migration Notes

- **SQLite (default local/single-node):** Uses WAL mode, `PRAGMA foreign_keys=ON`, and `PRAGMA busy_timeout=5000`. Tables initialize automatically via `await persistence.initialize()`.
- **PostgreSQL 14+ (multi-replica production):**
  1. Apply `migrations/postgres/008_saga_tables.sql` (idempotent DDL wrapped in a transaction).
  2. Install optional `asyncpg` in the runtime image.
  3. Set `SAGA_DATABASE_URL` via your secret manager (never commit connection credentials).
  4. Update `persistence.storage_type: postgresql` and `persistence.connection_string: "${SAGA_DATABASE_URL}"` in `config/saga_configuration.yaml`.
  5. Note: Local CI in this repository verifies PostgreSQL query paths via a fake pool stub when `SAGA_DATABASE_URL` and `asyncpg` are absent; execute the opt-in `integration_real` test against a staging PostgreSQL 14+ instance before production cutover.
- **Degraded Mode:** If `persistence.degraded_mode: true`, sagas created during a primary outage are buffered in memory (`SagaResult.degraded_mode=True`). Replay them after recovery with `await coordinator.sync_degraded_sagas()`.

## 6. Retention Cleanup

Schedule periodic pruning of terminal rows older than `retention_days` (default `30`):

```python
deleted = await coordinator.persistence.cleanup_completed_sagas(retention_days=30)
```

## 7. Emergency Feature Rollback

To disable opt-in saga orchestration without dropping persisted audit tables:

1. Set `saga.enabled: false` in `config/saga_configuration.yaml` and unset `SAGA_ENABLED` (or set `SAGA_ENABLED=false`).
2. Allow in-flight sagas to drain and execute `recovery.recover_all()` once so no `RUNNING` or `COMPENSATING` rows remain stranded.
3. Retain `sagas`, `saga_steps`, and `saga_idempotency_keys` for post-incident audit.
