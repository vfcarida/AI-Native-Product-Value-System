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
python -c "from product_value_system.orchestrator.state_machine import ValueStreamRun, ValueStreamStateMachine; sm = ValueStreamStateMachine(ValueStreamRun(problem_id='diag')); print(sm.get_next_stage())"
```

### Cause 2: Cyclic Dependency in Conditional Workflow DAG (`PVS-ORCH-002`)
Dynamic stage addition created a dependency loop (`stage_a -> stage_b -> stage_a`). Validate the DAG with `networkx.is_directed_acyclic_graph()` before execution and inspect `depends_on` edges in workflow templates.

### Cause 3: Unhandled Conditional Expression or Decision Gate Failure (W8-06)
Check that all keys referenced by stage `condition` or `DecisionGate` branch predicates exist in `WorkflowContext` and use valid safe AST syntax (no dunder attributes or arbitrary calls).

```bash
# Validate a YAML workflow DAG and its condition expressions before execution
python -m product_value_system.orchestrator.workflow_dsl examples/workflows/complex_workflow.yaml --validate-only

# Dry-run with sample inputs and inspect execution_trace / branch_decisions as JSON
python -m product_value_system.orchestrator.workflow_dsl examples/workflows/conditional_workflow.yaml --input score=0.4 --json
```

### Cause 4: CycleDetectedError or Retry Exhaustion in ConditionalStateMachine
If `CycleDetectedError` is raised on `WorkflowDSL.load_from_file()` or `machine.validate()`, inspect the reported cycle path (`stage_a -> stage_b -> stage_a`) and render the graph via `print(machine.to_mermaid())`. For transient failures exhausting `RetryConfig.max_attempts`, inspect `execution_trace[i]["retry"]["attempt_history"]` or configure `skip_on_exhaustion: true` for non-critical stages.

## Verification & Prevention

- Validate custom workflow templates in CI with `pytest tests/orchestrator/`.
- Keep stage retry policies configured with bounded exponential backoff and circuit breakers.
- Refer to the [Conditional Workflows Guide](../../orchestrator/conditional_workflows.md) and [Workflow DSL Reference](../../orchestrator/workflow_dsl_reference.md).

## Escalation

For stuck production workflow runs with persisted state, inspect checkpoint snapshots ([Memory Backend Failures](memory_backend_failures.md)) before manually resuming.

Back to [Troubleshooting Hub](../index.md) · [Quick Reference](../quick_reference.md).
