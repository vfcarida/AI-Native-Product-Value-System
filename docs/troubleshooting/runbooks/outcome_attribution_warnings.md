# Runbook 20: Outcome Attribution & Experiment Power Warnings

| Field | Value |
| :--- | :--- |
| **Category** | Product Intelligence / Causal Inference |
| **Severity** | P2 / SEV-3 (Analytical Integrity Warning) |
| **Error Codes** | `PVS-OUT-004`, `PVS-OUT-005`, `PVS-EXP-006` |
| **CLI Filter** | `pvs-diagnose --category=integration --verbose` |

## Symptoms

- `OutcomeTrackerIntegrationCheck` reports degraded telemetry or estimator failure
- Causal attribution engine (`PSM`, `DiD`, `RDD`, `ITS`) warns of insufficient sample size (`n < 30` per arm)
- Propensity Score Matching Standardized Mean Difference (`SMD`) exceeds `0.10` or Difference-in-Differences parallel-trends pre-test fails (`p < 0.05`)
- `PowerAnalyzer` blocks launch of an underpowered A/B experiment (`power < 0.80`)

## Impact

- Publishing ROI or causal attribution claims from underpowered or imbalanced observational studies leads to wrong product strategy decisions and polluted learning loops.

## Quick Diagnosis

```bash
# Validate OutcomeTracker integration and scientific stack (numpy, scipy, pandas, sklearn)
pvs-diagnose --category=integration --verbose
pvs-diagnose --category=dependency --verbose

# Run outcome measurement and experiment design suites
pytest tests/outcomes/ tests/experiments/ -q
```

## Common Root Causes & Remediation

### Cause 1: Insufficient Treated or Control Sample Size (`PVS-OUT-004`)
Wait until at least 30 treated and 30 control units complete the 30/60/90-day post-launch observation window, or compute exact sample requirements with `PowerAnalyzer`:

```bash
python -c "from product_value_system.experiment.power_analysis import PowerAnalyzer; print(PowerAnalyzer().calculate_sample_size(baseline_rate=0.10, mde=0.02, alpha=0.05, power=0.80))"
```

### Cause 2: Covariate Imbalance (`SMD > 0.1`) or Parallel-Trends Violation (`PVS-OUT-005`)
1. Tighten the PSM matching caliper (e.g., `0.2 * std(logit_ps)`) and add missing confounders (segment, tenure, prior baseline activity).
2. Cross-check effect direction across multiple estimators (`PSM` + `DiD` + `ITS`) before feeding results into the automated learning loop.

### Cause 3: Underpowered Experiment Design (`PVS-EXP-006`)
Extend experiment runtime, increase traffic allocation, use stratified sampling (`StratifiedSampler`), or switch to an adaptive multi-armed bandit (`ThompsonSamplingBandit`) when minimizing regret is prioritized over fixed-horizon inference.

## Verification & Prevention

- Review [Outcome Measurement Guide](../../product/outcome-measurement-guide.md) and [Experiment Design Guide](../../product/experiment-design-guide.md).
- Never disable power or balance warnings in automated ROI executive reports.

## Escalation

Escalate ambiguous causal attribution findings affecting major product investment decisions to Principal Product Data Science for peer review.

Back to [Troubleshooting Hub](../index.md) · [Quick Reference](../quick_reference.md).
