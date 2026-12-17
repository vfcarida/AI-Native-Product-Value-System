# Runbook 08: State Machine & Workflow DAG Failures

| Field | Value |
| :--- | :--- |
| **Category** | Orchestration / Workflow |
| **Severity** | P1 / SEV-2 |
| **Error Codes** | `PVS-ORCH-001`, `PVS-ORCH-002` |
| **CLI Filter** | `pvs-diagnose --category=integration --verbose` |

## Symptoms

- `InvalidTransitionError` or `StateMachine` rejects lifecycle stage transition
- `EnhancedWorkflowEngine` aborts with cyclic dependency (`CycleError`) or unreachable conditional branch
- Parallel workflow stage stalls or fails to propagate stage outputs to downstream stages

## Impact

- Value-stream orchestration halts mid-lifecycle (e.g., between Discovery, Validation, Build, and Measurement).

## Quick Diagnosis

```bash
# Validate StateMachine and WorkflowEngine integration health checks
pvs-diagnose --category=integration --verbose --fix

# Run orchestrator & workflow regression suite
pytest tests/orchestrator/ -q
```

## Common Root Causes & Remediation

### Cause 1: Disallowed Lifecycle Transition (`PVS-ORCH-001`)
Calling `transition()` without passing prerequisite gate states (e.g., skipping Validation directly to Production) violates governance invariants.

```bash
# Inspect allowed transitions and verify workflow state machine
python -c "from product_value_system.orchestrator.state_machine import StateMachine; sm = StateMachine(); print(sm.current_state)"
```

### Cause 2: Cyclic Dependency in Conditional Workflow DAG (`PVS-ORCH-002`)
Dynamic stage addition created a dependency loop (`stage_a -> stage_b -> stage_a`). Validate the DAG with `networkx.is_directed_acyclic_graph()` before execution and inspect `depends_on` edges in workflow templates.

### Cause 3: Unhandled Conditional Expression Evaluation Failure
Check that all keys referenced by branch predicates exist in the workflow `context` dictionary with safe default fallbacks.

## Verification & Prevention

- Validate custom workflow templates in CI with `pytest tests/orchestrator/`.
- Keep stage retry policies configured with bounded exponential backoff and circuit breakers.

## Escalation

For stuck production workflow runs with persisted state, inspect checkpoint snapshots ([Memory Backend Failures](memory_backend_failures.md)) before manually resuming.

Back to [Troubleshooting Hub](../index.md) · [Quick Reference](../quick_reference.md).
