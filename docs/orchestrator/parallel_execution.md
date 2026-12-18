# Parallel Execution Guide (W8-06)

Independent workflow stages can execute concurrently using `asyncio` via `ParallelExecutor` and `ConditionalStateMachine.add_parallel_group()`, reducing end-to-end latency without multi-threading race conditions.

## Execution Modes

### 1. Explicit Parallel Groups (Fork / Join Synchronization)

Declare independent stages and a downstream synchronization target in Python or YAML:

```python
machine = ConditionalStateMachine(name="parallel_research")
machine.add_stage("discovery", discovery_executor)
machine.add_stage("insight", insight_executor, parallel=True)
machine.add_stage("opportunity", opportunity_executor, parallel=True)
machine.add_stage("concept", concept_executor)
machine.add_parallel_group(
    "research_batch",
    ["insight", "opportunity"],
    synchronize_to="concept",
)
machine.set_transition("discovery", "research_batch")
```

At runtime:
1. `insight` and `opportunity` launch concurrently via `asyncio.gather(..., return_exceptions=True)`.
2. Both receive the immutable `WorkflowContext` snapshot produced by `discovery`.
3. When both finish, outputs merge atomically into `context.stage_results` (and `context.last_result = {"insight": ..., "opportunity": ...}`).
4. A `"synchronized"` barrier event is recorded in `execution_trace` before `concept` begins.

### 2. Consecutive `parallel=True` Stages

When adjacent stages are marked `parallel=True` without explicit transitions between them, `ConditionalStateMachine` automatically batches them concurrently and synchronizes before the next sequential stage.

### 3. Direct `ParallelExecutor.execute_parallel` API

`ParallelExecutor.execute_parallel` supports both the W8-06 class-level API (for `StageConfig` sequences) and the W5-02 instance API (for `Stage` sequences with `ParallelExecutionConfig`):

```python
from product_value_system.orchestrator.conditional_state_machine import StageConfig, WorkflowContext
from product_value_system.orchestrator.parallel_executor import ParallelExecutor

results = await ParallelExecutor.execute_parallel(
    [StageConfig("insight", insight_fn), StageConfig("opportunity", opportunity_fn)],
    WorkflowContext(input_data={"product": "pvs"}),
)
```

## Error Isolation & Partial Failure Handling

- Individual exceptions are captured via `return_exceptions=True` so healthy parallel branches finish cleanly.
- If a failing stage has `skip_on_failure=True` (or `retry_config.skip_on_exhaustion=True`), it is recorded as `"skipped"` and the workflow continues past the synchronization barrier.
- Otherwise, the failing stage is marked `"failed"` and the workflow aborts cleanly after synchronization.

## Related Documentation

- [Conditional Workflows Guide](conditional_workflows.md)
- [Workflow DSL Reference](workflow_dsl_reference.md)
- [Decision Gates Patterns](decision_gates.md)
- [Parallel YAML Example](../../examples/workflows/parallel_workflow.yaml)
