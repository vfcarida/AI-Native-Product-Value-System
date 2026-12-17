# Quality Gates Policy (W8-03)

Automated quality gates in `.github/workflows/quality_metrics.yml` and `scripts/check_quality_gates.py` prevent technical debt accumulation without blocking legitimate refactoring work.

## 1. Enforced Gates Matrix

| Gate | Threshold | Enforcement Mode | Scope |
| :--- | :---: | :--- | :--- |
| **New / Modified PR Functions CC** | `<= 15` | **Blocking (Fail CI)** | Every Python file added or modified in a PR |
| **Complexity Trend Ratchet** | `<= baseline` (`+0` functions `> 15`, `<= +5%` avg CC, `<= baseline max_cc`) | **Blocking (Fail CI)** | Entire `src/product_value_system/` against `config/quality_baseline.json` |
| **Maintainability Index (MI)** | `>= 65` | **Advisory (Warning)** | All modules in `src/product_value_system/` |
| **Mutation Score (Critical Modules)** | `>= 75%` | **Blocking (Fail CI)** | Critical modules evaluated in `quality_metrics.yml` |
| **Metrics Unit & Gate Tests** | `100% pass` | **Blocking (Fail CI)** | `tests/metrics/` |

## 2. Ratchet Strategy for Legacy Hotspots

To maintain a clean green CI while steadily burning down existing complexity:

1. **Zero New Debt**: Any function touched or added in a PR MUST have `CC <= 15`.
2. **Monotonic Improvement**: `config/quality_baseline.json` locks the current count of legacy `> 15` functions and maximum CC; PRs may reduce these counts (and refresh the baseline via `--write-baseline`), never increase them.
3. **Full Strict Mode**: Teams can audit full global compliance anytime with:
   ```bash
   python scripts/check_quality_gates.py --strict-all
   ```

## 3. Documented Exception Procedure

If a state machine parser or protocol dispatch table genuinely requires `CC > 15`:

1. Document the architectural rationale in an ADR or inline `# Complexity exception:` comment.
2. Add targeted unit and mutation tests proving `>= 85%` branch coverage and `>= 75%` mutation score on that function.
3. Require Principal Engineer / Code Owner approval before updating `config/quality_baseline.json`.

## 4. CI Artifacts

Every run of `.github/workflows/quality_metrics.yml` publishes:
- `complexity-report` (`complexity_dashboard.html`, `complexity_charts.png`, `quality_gate_report.json`)
- `mutation-report` (`mutation_report.html`, `mutation_report.json`)

Back to [Metrics Hub](index.md) · [Complexity Guide](complexity_guide.md) · [Mutation Testing Guide](mutation_testing_guide.md).
