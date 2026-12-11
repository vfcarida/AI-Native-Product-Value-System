# Saga Compensation Handbook (W5-01 / ADR-009)

Compensating transactions restore **eventual business consistency** when a multi-step distributed workflow fails mid-flight. Unlike database rollbacks, compensations are regular domain actions executed in reverse (LIFO) order and **may be executed more than once** after retries or crash recovery.

## 1. Built-In Compensation Handlers

Calling `CompensationRegistry.register_builtin_compensations()` (enabled automatically on `SagaCoordinator` when no custom registry is supplied) registers six canonical handlers:

| `action_type` | Reversible | Expected Context Keys | Behavior |
| --- | --- | --- | --- |
| `db.insert` | Yes | `record_id` (or `id`), plus `delete_fn` callback or mutable mapping `store` | Deletes the inserted record (no-op if already absent). |
| `db.update` | Yes | `record_id` (or `id`), `previous_value`, plus `update_fn(id, prev)` or `store` | Restores the pre-update snapshot captured before mutation. |
| `file.create` | Yes | `path` (or raw `str` / `Path`) | Removes the generated file via `unlink(missing_ok=True)`. |
| `api.call` | Yes | `reverse_fn` and optional `payload` | Invokes the compensating inverse API callback. |
| `agent.tool_call` | Yes | `undo_fn` and optional `result` | Executes the inverse tool action for reversible side effects. |
| `llm.call` | **No** | Any (ignored) | Explicit audit no-op; `has_compensation("llm.call")` returns `False` and `is_reversible("llm.call")` returns `False`. |

## 2. Writing Idempotent Custom Handlers

1. **Make repeated invocation harmless:** Deleting a missing row, unlinking a missing file, or refunding with the same idempotency key must succeed without raising.
2. **Capture inverse inputs upfront:** Store `record_id`, `previous_value`, or external reservation IDs in either the step's return payload or `step.metadata["compensation_context"]`.
3. **Avoid implicit closure mutation in loops:** Capture default values via keyword arguments only when the handler ignores payloads, or read from the explicit `context` parameter.
4. **Never swallow real transport errors:** Let transient failures raise so `SagaCoordinator` retries up to `compensation.max_retries` (default `3`) with exponential backoff before marking the saga `ABANDONED`.
5. **Respect retry deduplication:** `SagaCoordinator` keys each completed compensation by `comp:<saga_id>:<step_number>:<step_id>` inside `IdempotencyStore` (default 24h TTL) and also skips rows already persisted as `COMPENSATED`.

```python
from product_value_system.orchestrator import CompensationRegistry

registry = CompensationRegistry()
registry.register_builtin_compensations()

async def release_quota(context: dict) -> dict:
    reservation_id = context["reservation_id"]
    await quota_client.release_idempotent(reservation_id)
    return {"released": reservation_id}

registry.register(
    "quota.reserve",
    release_quota,
    idempotent=True,
    description="Idempotently release a previously held tenant token quota",
)
```

## 3. Handling Non-Reversible Actions

External LLM inference (`llm.call`), irreversible email dispatches, or already-settled webhooks cannot be technically undone:

- Place irreversible steps **as late in the saga as possible** (pivot / confirmation step pattern).
- Register irreversible action types with `reversible=False` so the registry documents intent without triggering spurious rollback failures.
- Where business rules require user communication after rollback, issue a **semantic counter-action** (e.g., cancellation notice or credit entry) in a dedicated handler.

## 4. Handler Review Checklist

- [ ] Running the compensation twice against the same state produces the exact same end state.
- [ ] Running the compensation when the forward resource was never created completes cleanly.
- [ ] Context payload is JSON-serializable so SQLite/PostgreSQL checkpoints preserve recovery inputs.
- [ ] No secrets or raw PII are logged or written into `compensation_context` or `error` fields.
- [ ] Unit test validates retry behavior when the first 1–2 attempts fail transiently.
