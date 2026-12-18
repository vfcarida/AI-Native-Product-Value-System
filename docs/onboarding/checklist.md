# Day-1 Onboarding Checklist & DevX Feedback Loop

Use this checklist to verify full local readiness and continuously report friction points back to the Platform DevX team.

## Technical Readiness Checklist

- [ ] **Bootstrap**: Ran `./scripts/setup_dev_env.sh` (or Windows PowerShell equivalent) in `< 5 min`.
- [ ] **Validation**: `python scripts/validate_dev_env.py` exits with code `0`.
- [ ] **IDE Ready**: Opened repo in VSCode with Pylance, Ruff, and `src/product_value_system/py.typed` active.
- [ ] **REPL Verified**: Ran `pvs-repl` and tested `help`, `adapters`, `config`, `metrics`, `replay demo`, and `health dependency`.
- [ ] **Diagnostics Verified**: Ran `pvs-diagnose --category=all --fix` and `pvs-diagnose explain "401 Unauthorized"`.
- [ ] **Quality Gates Verified**: Ran `python scripts/check_quality_gates.py --baseline config/quality_baseline.json`.
- [ ] **Tests Verified**: Ran `pytest tests/devx/ tests/metrics/ tests/diagnostics/ -q` with zero failures.
- [ ] **First Contribution**: Read [First Contribution Tutorial](first_contribution.md) and opened first PR.

## Quarterly Developer Satisfaction & Friction Loop

Developer satisfaction and onboarding duration are measured non-punitively using the existing anonymized survey engine (`src/product_value_system/metrics/satisfaction_survey.py` and [SPACE & DORA DevX Guide](../devx-metrics.md)):

- **Cadence**: Quarterly voluntary anonymous pulse survey (1–10 scale) + Day-7 onboarding check-in.
- **Tracked Friction Signals**:
  - Time from `git clone` to first passing local test and first merged PR (target: `< 1 day`).
  - Actionability of error messages and `pvs-diagnose` / `pvs-repl` usefulness.
  - Setup reliability and IDE responsiveness.
- **Privacy Guarantee**: Aggregated strictly at team level (`aggregate_only: true`); never used for individual performance evaluation.

Back to [Onboarding Hub](index.md) · [Documentation Hub](../README.md).
