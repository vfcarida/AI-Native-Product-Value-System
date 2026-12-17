# Mutation Testing Guide (`mutmut`)

Line coverage measures which lines were *executed*, not whether assertions actually *detect bugs*. **Mutation testing** automatically injects small syntactic faults (*mutants*) into production code and runs `pytest` to verify that our test suite kills them.

## 1. Target Thresholds

| Module Tier | Target Mutation Score | Scope |
| :--- | :---: | :--- |
| **Critical Security & Policy** | `>= 75%` | `policy/`, `security/`, `compliance/` |
| **Core Metrics & Orchestration** | `>= 75%` | `metrics/`, `orchestrator/`, `harness/` |
| **General Utility Modules** | `>= 65%` | Advisory |

## 2. Running Mutation Tests Locally

Mutation configuration lives in `.mutmut-config.py` (which skips non-functional logging lines and `TYPE_CHECKING` imports) and `[tool.mutmut]` in `pyproject.toml`.

```bash
# Run mutation testing and generate HTML + JSON reports via helper CLI
python scripts/generate_mutation_report.py \
  --paths-to-mutate src/product_value_system/metrics/complexity_tracker.py \
  --tests-dir tests/metrics/test_complexity_tracker.py \
  --min-score 75.0

# Direct mutmut workflow
python -m mutmut run \
  --paths-to-mutate=src/product_value_system/metrics/technical_debt.py \
  --runner="python -m pytest -x -q tests/metrics/test_technical_debt.py"

# Inspect surviving mutants
python -m mutmut results
python -m mutmut show <mutant-id>

# Generate detailed mutmut HTML diff viewer
python -m mutmut html
```

## 3. Mutant Taxonomy & Formula

$$\text{Mutation Score} = \frac{\text{Killed} + \text{Timeout}}{\text{Killed} + \text{Timeout} + \text{Survived}} \times 100\%$$

- **Killed (`ok_killed`)**: Test suite failed as expected — assertion caught the injected bug.
- **Survived (`bad_survived`)**: All tests still passed despite mutated logic — indicates a missing assertion or untested boundary condition.
- **Timeout (`bad_timeout`)**: Mutant introduced an infinite loop and was killed by timeout.
- **Equivalent Mutant**: Syntactic change with identical observable semantics (e.g., logging string tweak) — filter via `.mutmut-config.py` only when verified equivalent.

## 4. Closing Surviving Mutants

1. Run `python -m mutmut show <id>` to inspect the exact 1-line diff.
2. Check boundary operators (`<` vs `<=`, `==` vs `!=`, `and` vs `or`) and add targeted boundary unit tests.
3. Re-run `scripts/generate_mutation_report.py` to confirm the mutant is killed and score `>= 75%`.
4. Never commit `.mutmut-cache` or `html/` (both are ignored in `.gitignore`).

Back to [Metrics Hub](index.md) · [Quality Gates](quality_gates.md).
