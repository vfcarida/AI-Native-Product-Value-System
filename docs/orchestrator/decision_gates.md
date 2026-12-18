# Decision Gates Patterns (W8-06)

`DecisionGate` implements deterministic N-way routing inside `ConditionalStateMachine` and `ValueStreamStateMachine`. Rules are evaluated strictly in registration order; the first matching condition selects the destination stage, falling back to `default_stage` when no rule matches.

## Evaluation Guarantees

1. **Deterministic routing**: Identical `WorkflowContext` inputs always select the exact same target stage.
2. **Ordered priority**: Place narrower thresholds first (e.g., `result.score > 0.8` before `result.score > 0.5`).
3. **Default fallback**: Always supply a `"default"` branch so unexpected values route gracefully rather than halting silently.
4. **Branch boundary isolation**: Once a decision gate routes to a branch target, sibling branch targets are never executed by sequential fallthrough.
5. **Safe expression evaluation**: Malformed or unsafe expressions are rejected at registration time; missing runtime keys log a warning and evaluate to `False`.

## Pattern 1: Tiered Quality Routing

```python
from product_value_system.orchestrator.conditional_state_machine import ConditionalStateMachine

machine = ConditionalStateMachine()
machine.add_stage("experiment", experiment_executor)
machine.add_decision_gate(
    "optimization_decision",
    {
        "result.score > 0.8": "optimization_aggressive",
        "result.score > 0.5": "optimization_balanced",
        "default": "optimization_conservative",
    },
)
machine.add_stage("optimization_aggressive", aggressive_executor)
machine.add_stage("optimization_balanced", balanced_executor)
machine.add_stage("optimization_conservative", conservative_executor)
machine.add_stage("deployment", deployment_executor)

machine.set_transition("experiment", "optimization_decision")
machine.set_transition("optimization_aggressive", "deployment")
machine.set_transition("optimization_balanced", "deployment")
machine.set_transition("optimization_conservative", "deployment")
```

## Pattern 2: Callable Predicates with Explicit Labels

Use `DecisionGate` directly when routing depends on reusable Python helpers or complex domain logic:

```python
from product_value_system.orchestrator.decision_gate import DecisionGate

gate = DecisionGate(name="risk_router", default_stage="standard_release")
gate.add_rule(
    lambda ctx: ctx.input_data.get("tier") == "enterprise" and ctx.last_result["risk"] > 0.7,
    "security_deep_review",
    label="high_risk_enterprise",
)
gate.add_rule("result.risk > 0.4", "automated_canary", label="medium_risk")
```

## Auditing Branch Decisions

Every decision gate execution writes a structured `"routed"` entry to `WorkflowResult.execution_trace` and is exposed through `result.branch_decisions`:

```python
for decision in result.branch_decisions:
    print(decision["stage"], "->", decision["selected_stage"], decision["decision"])
```

## Related Documentation

- [Conditional Workflows Guide](conditional_workflows.md)
- [Workflow DSL Reference](workflow_dsl_reference.md)
- [Parallel Execution Guide](parallel_execution.md)
- [Branching YAML Example](../../examples/workflows/branching_workflow.yaml)
