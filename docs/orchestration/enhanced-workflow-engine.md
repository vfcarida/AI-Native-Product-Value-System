# Enhanced Workflow Engine Guide (W5-02 / L6-ENH)

The Enhanced Workflow Engine adds **conditional branching**, **dynamic runtime stage management**, **stage-level parallel execution with fan-out/fan-in**, **configurable retry/skip policies with circuit breakers**, **reusable parameterized templates**, **W4-01 trajectory recorder integration**, and **Graphviz DOT export** inside `src/product_value_system/orchestrator/`.

## 1. Repository Adaptation & Backward Compatibility

- **New modules added under `src/product_value_system/orchestrator/`:**
  - `workflow_result.py` — `WorkflowStageResult`, `WorkflowExecutionEvent`, `WorkflowContext` (thread-safe JSON-serializable), and `WorkflowResult`.
  - `retry_policy.py` — `BackoffStrategy`, extensible `register_backoff_strategy()`, thread-safe `CircuitBreaker`, `CircuitBreakerOpenError`, `RetryPolicy`, `SkipConditionType`, `SkipPolicy`, and built-in skip helpers.
  - `stage.py` — hashable (`eq=False`) `Stage` dataclass wrapping skip, breaker, timeout, and retry execution with actionable remediation errors.
  - `conditional_workflow.py` — `Condition` (with `AND`, `OR`, `NOT`, `&`, `|`, `~`, error fallback), `BranchStage` (if-then-else), `ChoiceStage` (switch/case), and built-in predicates.
  - `dynamic_stage_manager.py` — thread-safe `DynamicStageManager` (`add_stage`, `remove_stage`, `modify_stage_params`, `filter_by_tags`, `validate_workflow` with 3-color DFS cycle detection, stable Kahn `resolve_dependencies`, `get_execution_layers`, and `to_dot`).
  - `workflow_templates.py` — `WorkflowTemplate`, `TemplateParameter`, `PrototypeWorkflow`, `MVPWorkflow`, `ProductionWorkflow`, `compose_templates()`, `TemplateRegistry`, and `default_template_registry()`.
  - `workflow_engine.py` — `WorkflowEngine`, `WorkflowEngineConfig`, `from_config()`, dynamic frontier loop, `execute_template()`, and execution history.
- **Preserved existing contracts:**
  - `src/product_value_system/orchestrator/state_machine.py`'s `StageResult` remains exported untouched as `orchestrator.StageResult`; W5-02 exports `WorkflowStageResult` from `orchestrator` (with module-local alias `StageResult` inside `stage.py` and `workflow_result.py`).
  - `src/product_value_system/orchestrator/parallel_executor.py` preserves the entire EVO-028 `ParallelExecutor` signature (`execute()`, `execute_with_summary()`, `ExecutionResult`, `ParallelExecutionSummary`) and adds `ParallelExecutionConfig`, `identify_independent_stages()`, `execute_parallel()`, and `fan_out_fan_in()`.
- **Feature flag defaults:**
  - `config/enhanced_workflow.yaml` ships with **safe rollout defaults**: `enable_conditional_branching: true`, `enable_parallel_execution: false`, and `enable_dynamic_stages: true`, strictly validated by `EnhancedWorkflowConfigFile` in `src/product_value_system/contracts/config_schemas.py`.
  - Override without code changes via environment variables `WORKFLOW_ENABLE_BRANCHING`, `WORKFLOW_ENABLE_PARALLEL`, and `WORKFLOW_ENABLE_DYNAMIC_STAGES`.
  - Programmatic `WorkflowEngine()` defaults `enable_parallel_execution=True` for direct SDK calls unless configured via `WorkflowEngineConfig` or `WorkflowEngine.from_config()`.

```mermaid
flowchart LR
    A["WorkflowEngine.execute_workflow()"] --> B["DynamicStageManager\n(validate DAG)"]
    B --> C{"Next ready frontier"}
    C -->|"Branch / Choice barrier"| D["Condition.evaluate()\n+ TrajectoryRecorder"]
    C -->|"len(wave) > 1 & parallel ON"| E["ParallelExecutor.execute_parallel()\n(Semaphore + isolation / fail_fast)"]
    C -->|"Single stage / parallel OFF"| F["Stage.execute()\n(SkipPolicy -> CircuitBreaker -> RetryPolicy)"]
    D --> C
    E --> C
    F --> C
    C -->|"Complete"| G["WorkflowResult + DOT Graph + Audit Trail"]
```

## 2. Five Workflow Examples

### Example 1: Conditional Branching (`BranchStage`)

```python
from product_value_system.orchestrator import (
    BranchStage,
    Stage,
    WorkflowContext,
    WorkflowEngine,
    metadata_equals,
)

workflow = [
    Stage("gather_inputs", executor=lambda ctx: {"ready": True}),
    BranchStage(
        name="validation_gate",
        condition=metadata_equals("product_type", "production"),
        then_stages=[Stage("full_validation", run_full), Stage("security_review", run_sec)],
        else_stages=[Stage("quick_validation", run_quick)],
    ),
    Stage("deploy", executor=deploy_release),
]
result = await WorkflowEngine().execute_workflow(
    workflow, WorkflowContext(metadata={"product_type": "production"})
)
```

### Example 2: Multi-Way Routing (`ChoiceStage`) & Boolean Logic

```python
from product_value_system.orchestrator import (
    ChoiceStage,
    Condition,
    Stage,
    metadata_equals,
    result_contains,
)

high_risk_prod = Condition.AND(
    metadata_equals("env", "production"),
    Condition.OR(metadata_equals("risk", "high"), result_contains("scan", "sensitive")),
)
choice = ChoiceStage(
    name="rollout_strategy",
    choices=[
        (high_risk_prod, [Stage("canary_rollout", start_canary)]),
        (Condition.NOT(metadata_equals("env", "production")), [Stage("direct_deploy", deploy_dev)]),
    ],
    default_stages=[Stage("staged_rollout", deploy_staged)],
)
```

### Example 3: Parallel Fan-Out / Fan-In

```python
from product_value_system.orchestrator import (
    ParallelExecutionConfig,
    ParallelExecutor,
    Stage,
    WorkflowContext,
)

executor = ParallelExecutor(ParallelExecutionConfig(max_concurrency=5, fail_fast=False))
research = [
    Stage("market_research", fetch_market),
    Stage("competitor_analysis", fetch_competitors),
    Stage("user_interviews", fetch_interviews),
]
summary = await executor.fan_out_fan_in(
    research,
    aggregator=lambda results: [r.output for r in results if r.succeeded],
    context=WorkflowContext(),
    name="research_synthesis",
)
```

### Example 4: Dynamic Runtime Stage Injection

```python
from product_value_system.orchestrator import Stage, WorkflowContext, WorkflowEngine

def inspect_payload(ctx: WorkflowContext) -> dict:
    if ctx.get_metadata("contains_sensitive_data") and ctx.stage_manager is not None:
        ctx.stage_manager.add_stage(
            Stage("security_review", executor=run_security_scan),
            after="inspect_payload",
            before="deploy",
        )
    return {"checked": True}

workflow = [
    Stage("inspect_payload", executor=inspect_payload),
    Stage("deploy", executor=deploy_release, depends_on=["inspect_payload"]),
]
result = await WorkflowEngine().execute_workflow(
    workflow, WorkflowContext(metadata={"contains_sensitive_data": True})
)
```

### Example 5: Retry Policy, Circuit Breaker & Idempotent Skip

```python
from product_value_system.orchestrator import (
    BackoffStrategy,
    RetryPolicy,
    Stage,
    already_completed,
    low_priority_if,
    metadata_equals,
)

fetch_stage = Stage(
    name="fetch_metrics",
    executor=call_upstream_api,
    retry_policy=RetryPolicy(
        max_attempts=4,
        backoff_strategy=BackoffStrategy.EXPONENTIAL_JITTER,
        base_delay_seconds=0.5,
        max_delay_seconds=10.0,
        retryable_exceptions=(ConnectionError, TimeoutError),
        circuit_breaker_threshold=5,
    ),
    skip_policy=already_completed("fetch_metrics"),
)
enrichment = Stage(
    name="optional_enrichment",
    executor=enrich_notes,
    skip_policy=low_priority_if(metadata_equals("time_limited", True)),
)
```

### Example 6: Reusable Templates & Composition

```python
from product_value_system.orchestrator import (
    MVPWorkflow,
    WorkflowEngine,
    compose_templates,
    default_template_registry,
)

engine = WorkflowEngine()
result = await engine.execute_template("mvp", skip_security_review=True, parallel_research=True)

registry = default_template_registry()
combined = compose_templates([custom_discovery_template, (MVPWorkflow(), {"include_analytics": False})])
```

## 3. Parallel Execution Best Practices

- Declare explicit `depends_on` edges between dependent waves so `identify_independent_stages()` isolates parallel groups deterministically.
- Keep stage executors async and mutate `WorkflowContext` through its thread-safe helpers (`set_metadata`, `record_event`, `record_result`).
- Choose `fail_fast=False` (default) for independent discovery streams to isolate failures and collect partial results; enable `fail_fast=True` when any failed sibling invalidates the entire release wave.
- Cap `max_concurrency` to downstream provider quotas and enable `enable_graceful_degradation: true` to fall back sequentially on executor errors.

## 4. Retry Policy & Extensibility

- Built-in curves: `constant`, `linear`, `exponential`, and `exponential_jitter`.
- Register custom curves without editing core code via `register_backoff_strategy(name, fn)`.
- Invalid numeric parameters (e.g., `max_attempts < 1`, negative delays) log a warning and revert to safe defaults (`3`, `1.0s`, `60.0s`).
- When a `CircuitBreaker` opens after consecutive failures, callers receive `CircuitBreakerOpenError` explaining the failure count, timeout window, and `reset()` recovery path.

## 5. Custom Workflow Templates

Subclass `WorkflowTemplate`, implement `name()`, `parameters()`, and `build_workflow(**params)`, call `self.resolve_parameters(**params)` for strict type validation (including full schema diagnostics on errors), finish with `self.validate_workflow_stages(stages)`, and register with `TemplateRegistry.register()`.

## 6. Observability, Serialization & Rollback

- Persist and resume context via `context.to_json()` / `WorkflowContext.from_json(payload)`.
- Export execution graphs with `result.dot_graph` (Graphviz DOT colored by `succeeded`, `failed`, `skipped`, and annotated with selected branch labels).
- Wrap execution in an active W4-01 `TrajectoryRecorder` (or pass `trajectory_recorder=...`) to capture stage executions and conditional branch decisions.
- **Rollback:** Set `workflow_engine.enable_parallel_execution: false` (or `WORKFLOW_ENABLE_PARALLEL=false`) and, if needed, `enable_conditional_branching: false` / `enable_dynamic_stages: false` in `config/enhanced_workflow.yaml`.
