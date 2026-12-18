# Conditional Workflows Guide (W8-06)

`ConditionalStateMachine` extends the AI-Native Product Value System orchestration layer with DAG-based conditional branching, N-way decision gates, dynamic runtime stage mutations, bounded exponential-backoff retries, and optional parallel execution while preserving 100% backward compatibility with `ValueStreamStateMachine`.

## Architecture Overview

```mermaid
flowchart LR
    discovery["discovery"] --> parallel_research["parallel_research (insight + opportunity)"]
    parallel_research --> concept["concept"]
    concept --> experiment["experiment (condition: result.score >= 0.5, retry: 3x)"]
    experiment --> learning["learning"]
    learning --> gate{"optimization_gate"}
    gate -->|"result.score > 0.8"| opt_a["optimization_aggressive"]
    gate -->|"result.score > 0.5"| opt_b["optimization_balanced"]
    gate -->|"default"| opt_c["optimization_conservative"]
    opt_a --> deployment["deployment"]
    opt_b --> deployment
    opt_c --> deployment
```

## Core Components

| Module | Primary Symbols | Responsibility |
| :--- | :--- | :--- |
| `conditional_state_machine.py` | `ConditionalStateMachine`, `StageConfig`, `WorkflowContext`, `WorkflowResult`, `TransitionCondition` | DAG execution engine, conditional skipping, dynamic add/remove/replace, cycle detection |
| `decision_gate.py` | `DecisionGate`, `DecisionRule`, `DecisionOutcome`, `SafeConditionEvaluator` | Zero-`eval` AST expression evaluation and deterministic N-way routing |
| `retry_strategy.py` | `RetryConfig`, `RetryStrategy`, `RetryOutcome`, `RetryExhaustedError` | Bounded exponential backoff with configurable ±25% jitter and retry traces |
| `parallel_executor.py` | `ParallelExecutor`, `execute_stage_configs` | Concurrent asyncio stage execution with order preservation and error isolation |
| `workflow_dsl.py` | `WorkflowDSL`, CLI runner | Declarative YAML parsing, fail-fast DAG validation, and CLI execution |

## Quick Start (Programmatic API)

```python
import asyncio
from product_value_system.orchestrator.conditional_state_machine import (
    ConditionalStateMachine,
    WorkflowContext,
)
from product_value_system.orchestrator.retry_strategy import RetryConfig


async def discovery(ctx: WorkflowContext) -> dict[str, float]:
    return {"score": ctx.input_data.get("score", 0.4)}


async def experiment(ctx: WorkflowContext) -> dict[str, str]:
    return {"status": "validated"}


async def deployment(ctx: WorkflowContext) -> dict[str, str]:
    return {"released": "true"}


machine = ConditionalStateMachine(name="adaptive_release")
machine.add_stage("discovery", discovery)
machine.add_stage(
    "experiment",
    experiment,
    condition="result.score > 0.5",
    retry_config=RetryConfig(max_attempts=3, initial_backoff_seconds=0.05),
)
machine.add_stage("deployment", deployment)

result = asyncio.run(machine.execute(WorkflowContext(input_data={"score": 0.3})))
print("Executed:", result.stages_executed)  # ['discovery', 'deployment']
print("Skipped: ", result.stages_skipped)   # ['experiment']
```

## Backward Compatibility with `ValueStreamStateMachine`

Existing callers constructing `ValueStreamStateMachine(run)` with no additional arguments retain identical linear 10-stage progression (`STAGE_ORDER`). Conditional skipping, decision gates, dynamic stage insertions/removals, and conversion to an async `ConditionalStateMachine` are strictly opt-in:

```python
from product_value_system.orchestrator.state_machine import (
    ValueStreamRun,
    ValueStreamStateMachine,
)

run = ValueStreamRun(problem_id="prob-101")
sm = ValueStreamStateMachine(run)
sm.set_stage_condition("review_security", lambda ctx: ctx.get("has_pii", False))
sm.add_stage("compliance_audit", after="review_security")
```

## Integration with `EnhancedAgentLoop`

`EnhancedAgentLoop` (`src/product_value_system/harness/enhanced_harness.py`) accepts an optional `conditional_state_machine` argument and exposes `await loop.execute_conditional_workflow(input_data=...)` for stateful agent workflows.

## Related Documentation

- [Workflow DSL Reference](workflow_dsl_reference.md)
- [Decision Gates Patterns](decision_gates.md)
- [Parallel Execution Guide](parallel_execution.md)
- [State Machine Troubleshooting Runbook](../troubleshooting/runbooks/state_machine_failures.md)
- [Example YAML Workflows](../../examples/workflows/README.md)
