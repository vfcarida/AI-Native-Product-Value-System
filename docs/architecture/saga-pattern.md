# Saga Pattern for Distributed Workflows (W5-01 / ADR-009)

The Saga Pattern framework (`src/product_value_system/orchestrator/`) provides **sequential, orchestration-based** transaction coordination with durable step checkpointing, automatic reverse-order (LIFO) compensation, idempotency deduplication, optimistic version locking, and startup/manual crash recovery.

> **Feature flag (opt-in):** Wave 5 saga execution is disabled by default (`saga.enabled: false` in `config/saga_configuration.yaml` and `is_saga_enabled()` reading `SAGA_ENABLED`). Enable explicitly when activating saga orchestration in a workflow.

## 1. Architecture & Repository Placement

To align with the existing repository layout (there are no `orchestrator/workflow_engine.py`, `orchestrator/agent_loop.py`, or `ports/` modules), all W5-01 components reside inside `src/product_value_system/orchestrator/` and are re-exported from `product_value_system.orchestrator`:

| Module | Responsibility |
| --- | --- |
| `saga_exceptions.py` | Domain exception hierarchy (`SagaError`, `TransientSagaError`, `SagaFailedError`, `SagaCompensationError`, `SagaStepTimeoutError`, `SagaOptimisticLockError`, `SagaPersistenceError`, `SagaRecoveryError`). |
| `saga_state_machine.py` | `SagaState`, `StepStatus`, `RecoveryStrategy`, `SagaStep`, `StateTransitionRecord`, and thread-safe `SagaStateMachine` with LIFO compensation stack. |
| `idempotency.py` | Deterministic `generate_idempotency_key()` and thread-safe `IdempotencyStore` (10,000-entry `OrderedDict` LRU, 24h TTL default, optional WAL-mode SQLite persistence, async per-key `execute_once()`). |
| `compensation_registry.py` | Thread-safe `CompensationRegistry` with built-in handlers (`db.insert`, `db.update`, `file.create`, `api.call`, `agent.tool_call`, and non-reversible `llm.call`). |
| `saga_persistence.py` | `SagaPersistence` supporting `"memory"`, WAL-mode `"sqlite"` (stdlib `sqlite3`), and `"postgresql"` (lazy-imported `asyncpg` or injected `pg_pool`), parameterized queries, and optimistic locking via `version`. |
| `saga_coordinator.py` | `SagaCoordinator` (`execute_saga`, `start_saga`, `compensate_saga`, `get_saga_status`, `get_history`, `sync_degraded_sagas`, `from_config`), `execute_workflow_with_saga()`, and OpenTelemetry tracing hooks. |
| `saga_recovery.py` | `SagaRecovery` (`discover_incomplete_sagas`, `discover_zombie_sagas`, `decide_strategy`, `recover_saga`, `recover_all`, `force_compensate`, `force_complete`). |
| `harness/enhanced_harness.py` | Optional lazy helper `EnhancedAgentLoop.execute_with_saga()` with no breaking change to `__init__` or existing execution paths. |
| `migrations/postgres/008_saga_tables.sql` | Idempotent PostgreSQL 14+ DDL for `sagas`, `saga_steps`, and `saga_idempotency_keys`. |
| `config/saga_configuration.yaml` | Strictly validated YAML configuration (`SagaConfigurationConfigFile` in `contracts/config_schemas.py`). |

### Lifecycle State Machine

```mermaid
stateDiagram-v2
    [*] --> PENDING
    PENDING --> RUNNING: start_saga
    PENDING --> COMPENSATING: early_abort
    PENDING --> ABANDONED: fatal_init_error
    RUNNING --> COMPLETED: all_steps_completed
    RUNNING --> COMPENSATING: step_or_checkpoint_failed
    RUNNING --> FAILED: unrecovered_failure
    RUNNING --> ABANDONED: recovery_failed
    COMPENSATING --> COMPENSATED: all_compensations_ok
    COMPENSATING --> FAILED: rollback_interrupted
    COMPENSATING --> ABANDONED: compensation_retries_exhausted
    FAILED --> RUNNING: resume_forward
    FAILED --> COMPENSATING: compensate_backward
    FAILED --> ABANDONED: manual_or_recovery_abort
    ABANDONED --> COMPENSATING: force_compensate
    ABANDONED --> COMPLETED: force_complete
    COMPLETED --> [*]
    COMPENSATED --> [*]
```

## 2. Recovery Strategies

- **`RecoveryStrategy.BACKWARD`** (default): Immediately compensates all previously completed steps in LIFO order on the first step error or checkpoint failure.
- **`RecoveryStrategy.FORWARD`**: Retries failed steps up to `retry_attempts` with exponential backoff before falling back to backward compensation if retries are exhausted.
- **`RecoveryStrategy.MIXED`**: Retries transient exceptions (`TransientSagaError`, `SagaStepTimeoutError`, `TimeoutError`, `ConnectionError`, `OSError`) and immediately compensates permanent errors.

## 3. Usage Examples

### Example 1: Booking Saga with Inline Compensations

```python
import asyncio
from product_value_system.orchestrator import SagaCoordinator, SagaPersistence, SagaStep

async def run_booking() -> None:
    persistence = SagaPersistence("sqlite:///data/sagas/sagas.db")
    await persistence.initialize()
    coordinator = SagaCoordinator(persistence=persistence)
    steps = [
        SagaStep("reserve_inventory", reserve_items, release_items),
        SagaStep("authorize_payment", authorize_card, void_authorization),
        SagaStep("confirm_shipment", book_carrier, cancel_carrier),
    ]
    result = await coordinator.execute_saga("booking-101", steps, timeout_per_step=10.0)
    print(result.status, result.outputs)
    await persistence.close()
```

### Example 2: Agent Workflow Saga via `EnhancedAgentLoop`

```python
from product_value_system.harness import EnhancedAgentLoop
from product_value_system.orchestrator import SagaStep

loop = EnhancedAgentLoop(agent_type="prioritizer")
result = await loop.execute_with_saga(
    "agent-workflow-42",
    [
        SagaStep("draft_plan", run_react_step, action_type="llm.call"),
        SagaStep(
            "write_ticket",
            create_ticket,
            action_type="api.call",
            metadata={"compensation_context": {"reverse_fn": delete_ticket}},
        ),
    ],
)
```

### Example 3: Data Pipeline Saga from YAML Configuration

```python
from product_value_system.orchestrator import SagaCoordinator, execute_workflow_with_saga

coordinator = SagaCoordinator.from_config("config/saga_configuration.yaml")
await coordinator.persistence.initialize()
result = await execute_workflow_with_saga(
    coordinator,
    "pipeline-batch-7",
    [
        {"step_id": "extract", "action": extract_rows, "compensation": drop_staging},
        {"step_id": "transform", "action": transform_rows},
        {"step_id": "load", "action": load_warehouse, "compensation": rollback_batch},
    ],
)
```

## 4. Configuration Reference

See `config/saga_configuration.yaml`. Defaults target local durability via SQLite WAL (`sqlite:///data/sagas/sagas.db`). For PostgreSQL 14+, apply `migrations/postgres/008_saga_tables.sql`, install optional `asyncpg`, set `persistence.storage_type: postgresql`, and pass `connection_string: "${SAGA_DATABASE_URL}"` without embedding credentials in repository files.

## 5. Observability

- **Tracing (OpenTelemetry):** Enabled by `observability.trace_integration: true`. Emits spans `saga.execute`, `saga.step.<step_id>`, `saga.compensate`, and `saga.compensate.<step_id>` using tracer `product_value_system.orchestrator.saga`.
- **Metrics:** Call `coordinator.get_metrics()` (`started`, `completed`, `compensated`, `failed`, `abandoned`, `compensation_attempts`, `compensation_failures`, plus derived rates). Pass any `telemetry_client` exposing `record_metric(name, value)` to forward counters externally.
- **Related Docs:** [Compensation Handbook](compensation-handbook.md) · [Saga Recovery Runbook](../operations/saga-recovery-runbook.md).
