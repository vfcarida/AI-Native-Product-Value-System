# Error Budget Policy & Burn Rate Guide (W3-01)

`ErrorBudgetTracker` (`src/product_value_system/monitoring/error_budget.py`) tracks remaining reliability allowance and burn rates for three SLO families:

1. **Higher-is-better ratios (`comparison: gte` with `error_budget.total`)** — e.g., `slo-availability-overall` (`target = 0.999`, `total = 0.001`, equivalent to `43.2 min` over `30d`).
   - `remaining = clamp((total - max(0, target - current)) / total, 0.0, 1.0)`
   - `instant_burn_rate = max(0, 1.0 - current) / total` (at `99.0%` availability, `bad_rate = 0.010`, so `burn_rate = 10.0x`).
2. **Lower-is-better / inverted ratios (`comparison: lte` with `error_budget.total`)** — e.g., `slo-quality-hallucination` (`target = 0.05`, `total = 0.05`).
   - `remaining = clamp((total - max(0, current - target)) / total, 0.0, 1.0)`
   - `instant_burn_rate = max(0, current) / total` (at `10%` hallucination, `burn_rate = 2.0x`).
3. **Tolerance-based latency and mean judge scores (`error_budget.tolerance`)** — e.g., `slo-latency-p95` (`target = 5.0s`, `tolerance = 1.0s`) and `slo-quality-relevance` (`target = 0.90`, `tolerance = 0.05`).
   - `remaining = clamp((tolerance - excess) / tolerance, 0.0, 1.0)`
   - `instant_burn_rate = excess / tolerance` (`>= 1.0x` once tolerance ceiling is crossed).

For windowed analysis across rolling spans:

```text
burn_rate = (consumed_in_window / window_duration_seconds)
          / (effective_budget   / total_window_seconds)
```

For example, consuming `0.001` (`100%` of a 30-day availability budget) inside `1 hour` equals a **`720.0x`** burn rate.

## Edge-Case Guarantees

- **Strict `100%` SLO (`target = 1.0`, `total = 0.0`)**: Compliant at `1.0` (`remaining = 1.0`, `burn_rate = 0.0`); any failure immediately reports `remaining = 0.0` and `burn_rate = inf`.
- **Zero-traffic / `NaN` division-by-zero**: Recording rules apply `clamp_min(..., 1e-9)` plus traffic guards (`> 0`), and `SLOEngine` classifies empty/`NaN` queries as `status = "unknown"` without firing false-positive alerts.
- **Negative burn rate (recovery)**: Clamped cleanly to `0.0x`.

## Decision & Release Freeze Policy

| Remaining Budget | Tier | Prometheus Alert | Operational Policy |
| --- | --- | --- | --- |
| `> 50%` | `ok` | None | Normal feature release velocity |
| `10% – 50%` | `warning` | `SLO_Error_Budget_Warning` (`medium`) | Prioritize reliability debt; tighten PR review |
| `> 0% – 10%` | `critical` | `SLO_Error_Budget_Critical_Freeze` (`critical`) | **Freeze non-critical deployments** until recovered |
| `0%` | `exhausted` | `SLO_Error_Budget_Critical_Freeze` (`critical`) | Emergency fixes & rollbacks only; SRE lead sign-off |

See also: [SLO Monitoring Guide](slo-guide.md) · [Alerting Guide](alerting.md).
