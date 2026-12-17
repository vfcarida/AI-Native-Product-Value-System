# Code Complexity & Quality Metrics Hub (W8-03)

This portal documents the static analysis, complexity tracking, technical debt quantification, and mutation testing infrastructure for the **AI-Native Product Value System**.

## Quick Start Commands

```bash
# Install quality analysis extras (radon, mutmut, matplotlib)
pip install -e ".[quality]"

# Measure codebase McCabe cyclomatic complexity and maintainability index
radon cc src/product_value_system/ -a -s
radon mi src/product_value_system/ -s

# Run CI quality gates (trend comparison + strict CC <= 15 on changed files)
python scripts/check_quality_gates.py --baseline config/quality_baseline.json

# Generate interactive HTML + PNG complexity & SQALE debt dashboard
python scripts/generate_complexity_report.py \
  --output docs/metrics/_reports/complexity_dashboard.html

# Run mutation testing on critical modules (>= 75% target)
python scripts/generate_mutation_report.py \
  --paths-to-mutate src/product_value_system/metrics/complexity_tracker.py \
  --tests-dir tests/metrics/test_complexity_tracker.py
```

## Documentation Library

| Guide | Purpose |
| :--- | :--- |
| [Complexity Metrics Guide](complexity_guide.md) | McCabe cyclomatic complexity, SonarSource cognitive complexity, Halstead volume, Maintainability Index, and SQALE debt interpretation. |
| [Mutation Testing Guide](mutation_testing_guide.md) | `mutmut` workflow, mutant taxonomy, caching, interpreting survived mutants, and achieving `>= 75%` mutation score on critical modules. |
| [Refactoring Playbook](refactoring_playbook.md) | Step-by-step patterns (Extract Method, Guard Clauses, Polymorphism, Strategy Dispatch) with before/after complexity proofs. |
| [Quality Gates Policy](quality_gates.md) | Enforced CI thresholds (`.github/workflows/quality_metrics.yml`), ratchet baseline policy, exception workflow, and escalation rules. |

## Related Documentation

- [Documentation Hub](../README.md)
- [Troubleshooting Hub (`pvs-diagnose`)](../troubleshooting/index.md)
- [Sphinx API Reference (`Observability & Metrics`)](../api/observability.rst)
