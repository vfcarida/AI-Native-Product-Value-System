# Workflow DSL Reference (W8-06)

`WorkflowDSL` compiles declarative YAML workflow definitions into validated `ConditionalStateMachine` instances. Workflows fail fast on load if YAML syntax is malformed, an executor name is unknown, a condition expression contains unsafe AST constructs, or the graph contains a directed cycle.

## Top-Level Schema

```yaml
name: "Workflow Name"
description: "Optional human-readable summary"
start_stage: "discovery"   # Optional; defaults to the first declared stage

stages:
  - name: "stage_id"                 # Required, unique string
    executor: "discovery"            # Optional; defaults to stage name
    condition: "result.score > 0.5"  # Optional safe AST boolean expression
    parallel: false                  # Optional; group consecutive parallel stages
    parallel_group: "research"       # Optional parallel group tag
    skip_on_failure: false           # Optional; skip instead of aborting on error
    timeout_seconds: 30.0            # Optional per-attempt timeout
    retry:                           # Optional exponential-backoff retry policy
      max_attempts: 3
      backoff_multiplier: 2.0
      initial_backoff_seconds: 1.0
      max_backoff_seconds: 60.0
      jitter: true
      skip_on_exhaustion: false
    metadata:                        # Optional arbitrary metadata
      owner: "product-ops"

decision_gates:
  - name: "gate_id"
    branches:
      "result.score > 0.8": "target_high"
      "result.score > 0.5": "target_mid"
      "default": "target_low"

parallel_groups:
  - name: "parallel_research"
    stages: ["insight", "opportunity"]
    synchronize_to: "concept"
    condition: "inputs.run_research == True"  # Optional

transitions:
  - from: "stage_a"
    to: "stage_b"
```

## Safe Condition Expression Grammar

`SafeConditionEvaluator` evaluates expressions using Python's `ast.parse(..., mode="eval")` without ever invoking `eval()` or `exec()`.

- **Variables in scope**: `context`, `result` (alias `last_result`), `inputs` (alias `input_data`), `variables`, `stage_results`.
- **Attribute & subscript lookup**: Both `result.score` and `result['score']` work seamlessly on dictionaries and dataclasses.
- **Comparison operators**: `<`, `<=`, `>`, `>=`, `==`, `!=`, `in`, `not in`, `is`, `is not` (including chained comparisons like `0.5 < result.score <= 0.9`).
- **Logical operators**: `and`, `or`, `not`.
- **Arithmetic operators**: `+`, `-`, `*`, `/`, `//`, `%`.
- **Whitelisted pure functions**: `abs`, `bool`, `float`, `int`, `len`, `max`, `min`, `round`, `str`.
- **Security restrictions**: Private/dunder attribute access (`__class__`, `__subclasses__`), imports, lambdas, comprehensions, and arbitrary function calls are rejected immediately with `ConditionEvaluationError`.

## Built-in Stage Executors

The following built-in offline executors are registered by default:

- `discovery`, `insight`, `concept`, `opportunity`, `experiment`, `learning`, `optimization`, `deployment`
- `optimization_aggressive`, `optimization_balanced`, `optimization_conservative`

Register custom executors globally or pass per-call overrides:

```python
from product_value_system.orchestrator.workflow_dsl import WorkflowDSL

WorkflowDSL.register_executor("custom_scorer", my_async_scorer)
machine = WorkflowDSL.load_from_file("examples/workflows/conditional_workflow.yaml")
```

## CLI Usage

```bash
# Validate DAG structure and expressions without executing
python -m product_value_system.orchestrator.workflow_dsl examples/workflows/branching_workflow.yaml --validate-only

# Execute with runtime inputs and print JSON report
python -m product_value_system.orchestrator.workflow_dsl examples/workflows/conditional_workflow.yaml --input score=0.35 --json
```

## Related Documentation

- [Conditional Workflows Guide](conditional_workflows.md)
- [Decision Gates Patterns](decision_gates.md)
- [Parallel Execution Guide](parallel_execution.md)
- [Example YAML Workflows](../../examples/workflows/README.md)
