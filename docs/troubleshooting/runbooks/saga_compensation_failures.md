# Runbook 10: Distributed Saga Compensation Failures

| Field | Value |
| :--- | :--- |
| **Category** | Distributed Systems / Saga |
| **Severity** | P0 / SEV-1 (Partial Rollback), P2 (Clean Compensation) |
| **Error Codes** | `PVS-ORCH-005`, `PVS-ORCH-006` |
| **CLI Filter** | `pvs-diagnose --category=integration --verbose` |

## Symptoms

- `SagaCoordinator` transitions a saga to `COMPENSATED` (forward failure rolled back cleanly) or `COMPENSATION_FAILED` (partial rollback — **requires immediate attention**)
- External side effects (database records, Jira issues, notifications) remain partially applied after a mid-workflow failure
- Duplicate side effects detected due to missing idempotency key

## Impact

- A `COMPENSATION_FAILED` saga leaves distributed subsystems in an inconsistent state until reconciled.

## Quick Diagnosis

```bash
# Verify SagaCoordinator integration health
pvs-diagnose --category=integration --verbose

# Run Saga pattern and compensation test suite
pytest tests/orchestrator/ -k saga -q
```

## Common Root Causes & Remediation

### Cause 1: Transient Downstream Outage During Reverse Compensation
When a compensating handler fails due to a transient HTTP 5xx/timeout, retry it with the original idempotency key once the downstream service recovers.

1. Freeze automatic new executions for the impacted `saga_id`.
2. Inspect persisted Saga step states (`COMPLETED`, `FAILED`, `COMPENSATED`, `COMPENSATION_FAILED`).
3. Replay only uncompensated steps in strict reverse order.

### Cause 2: Non-Idempotent Compensation Handler
Compensation handlers must safely handle duplicate invocations (e.g., `DELETE` returning HTTP 404 should succeed as already-compensated). Update the handler, deploy fix, and replay.

### Cause 3: Poison-Pill Payload Causing Repeated Forward Failure (`PVS-ORCH-005`)
Inspect the dead-lettered payload, validate input contract schemas, and fix malformed upstream data before re-submitting.

## Verification & Prevention

- Require every Saga step to define a deterministic `idempotency_key` and unit-tested compensation handler.
- Alert P0 immediately on any `saga_status="COMPENSATION_FAILED"` event.
- See [Saga Recovery Runbook](../../operations/saga-recovery-runbook.md) for deep operational procedures.

## Escalation

Any production `PVS-ORCH-006` (`COMPENSATION_FAILED`) event is a SEV-1 incident — follow [Emergency Procedures](../emergency_procedures.md) and page Distributed Systems On-Call.

Back to [Troubleshooting Hub](../index.md) · [Quick Reference](../quick_reference.md).
