# Refactoring Playbook: Reducing Code Complexity

Use this playbook whenever `radon cc` or `scripts/check_quality_gates.py` flags a function exceeding **McCabe Cyclomatic Complexity `15`** or **Maintainability Index `< 65`**.

## When to Refactor

- **CC `1–10` (A/B)**: No refactoring required.
- **CC `11–15` (C)**: Acceptable ceiling — refactor proactively before adding new branches.
- **CC `16–20` (D)**: Blocked on changed/new files in PRs — extract helpers before merge.
- **CC `21+` (F)**: Mandatory refactoring candidate (prioritize via SQALE debt report).

## Proven Refactoring Patterns

### 1. Extract Method (Stage Pipeline Decomposition)
When a single orchestrator or handler validates input, checks budgets/quorums, invokes external services, and records telemetry (e.g., `Harness.invoke_model` refactored from `CC=70` to `CC=6`), split each lifecycle phase into a single-responsibility private method:

```python
async def invoke_model(self, messages, ...):
    normalized = self._normalize_and_validate_messages(messages, ...)
    self._preflight_budget_check(normalized, ...)
    adapter, decision, use_fallback, model = await self._select_routed_adapter(...)
    response = await self._execute_adapter_call(adapter, ...)
    self._account_usage_and_annotate_span(response, ...)
    self._record_trajectory_hooks(normalized, response, ...)
    return response
```

### 2. Replace Nested Conditionals with Guard Clauses
Flatten deeply nested `if`/`else` trees by returning or raising early on invalid/trivial cases:

```python
def calculate_shipping(order) -> float:
    if not order.items:
        return 0.0
    if order.weight < 5:
        return 5.0 if order.destination == "domestic" else 15.0
    return 10.0 if order.destination == "domestic" else 25.0
```

### 3. Strategy Dispatch Tables Instead of Long `elif` Chains
When routing across multiple strategies (e.g., `AdvancedRouter._route_sync` refactored from `CC=51` to `CC=9`), isolate each strategy in its own dedicated method and dispatch cleanly by enum key.

### 4. Isolate Pure Classifiers & Prefilters
In ML/heuristic pipelines (e.g., `MLSecretDetector._score_with_ml_classifier` refactored from `CC=67` to `CC=14`), separate deterministic false-positive prefilters, format-specific scorers (Luhn, known prefixes, base64/hex), and calibrated logistic scoring into independent pure helpers that are trivial to unit-test and mutation-test.

## Safe Refactoring Verification Loop

```bash
# 1. Measure baseline complexity
radon cc path/to/module.py -s

# 2. Run existing unit + integration tests before editing
pytest tests/... -q

# 3. Refactor using Extract Method / Guard Clauses / Strategy Dispatch

# 4. Re-measure complexity, lint, mypy, and tests
radon cc path/to/module.py -s
ruff check --line-length 100 path/to/module.py
mypy path/to/module.py
pytest tests/... -q
```

Back to [Metrics Hub](index.md) · [Complexity Guide](complexity_guide.md) · [Quality Gates](quality_gates.md).
