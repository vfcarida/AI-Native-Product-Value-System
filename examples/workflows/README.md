# Conditional Workflow DSL Examples (W8-06)

Declarative YAML workflows executed by `ConditionalStateMachine` and `WorkflowDSL` with zero external API keys (`$0` offline execution using built-in stage executors).

## Available Examples

| File | Pattern Demonstrated | Key Feature |
| :--- | :--- | :--- |
| [linear_workflow.yaml](linear_workflow.yaml) | Linear 8-stage baseline | Full backward compatibility |
| [conditional_workflow.yaml](conditional_workflow.yaml) | Conditional stage skipping | Skips `experiment` and `optimization` when `result.score <= 0.5` |
| [branching_workflow.yaml](branching_workflow.yaml) | N-way decision gate | Routes to `optimization_aggressive`, `optimization_balanced`, or `optimization_conservative` |
| [parallel_workflow.yaml](parallel_workflow.yaml) | Parallel fork/join | Executes `insight` and `opportunity` concurrently, then synchronizes into `concept` |
| [retry_workflow.yaml](retry_workflow.yaml) | Resilient backoff & fallback | Exponential backoff with jitter + `skip_on_exhaustion: true` |
| [complex_workflow.yaml](complex_workflow.yaml) | Combined enterprise DAG | Parallel research + conditional experiment + retry + decision gate |

## Quick Start (CLI)

```bash
# Validate any workflow DAG without executing it
python -m product_value_system.orchestrator.workflow_dsl examples/workflows/complex_workflow.yaml --validate-only

# Execute conditional workflow with high score (runs all 8 stages)
python -m product_value_system.orchestrator.workflow_dsl examples/workflows/conditional_workflow.yaml --input score=0.85

# Execute conditional workflow with low score (skips experiment & optimization)
python -m product_value_system.orchestrator.workflow_dsl examples/workflows/conditional_workflow.yaml --input score=0.30

# Execute branching workflow and emit JSON trace
python -m product_value_system.orchestrator.workflow_dsl examples/workflows/branching_workflow.yaml --input score=0.90 --json

# Execute parallel workflow
python -m product_value_system.orchestrator.workflow_dsl examples/workflows/parallel_workflow.yaml
```

## Programmatic Usage

```python
import asyncio
from pathlib import Path
from product_value_system.orchestrator.conditional_state_machine import WorkflowContext
from product_value_system.orchestrator.workflow_dsl import WorkflowDSL

machine = WorkflowDSL.load_from_file(Path("examples/workflows/complex_workflow.yaml"))
result = asyncio.run(machine.execute(WorkflowContext(input_data={"score": 0.88})))
print("Executed:", result.stages_executed)
print("Skipped:", result.stages_skipped)
```

## Documentation

- [Conditional Workflows Guide](../../docs/orchestrator/conditional_workflows.md)
- [Workflow DSL Reference](../../docs/orchestrator/workflow_dsl_reference.md)
- [Decision Gates Patterns](../../docs/orchestrator/decision_gates.md)
- [Parallel Execution Guide](../../docs/orchestrator/parallel_execution.md)
