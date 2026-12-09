# SLO/SLI Monitoring Guide (W3-01)

The **AI-Native Product Value System** tracks **15 declarative production SLOs** across four Google SRE + ML reliability dimensions inside [`config/slo/slo_definitions.yaml`](../../config/slo/slo_definitions.yaml), locked with a cross-OS LF SHA-256 digest (`tests/fixtures/.slo_definitions_hash`).

> This W3-01 engine (`SLOEngine`, `ErrorBudgetTracker`, `SLOAlertManager`) extends the repository's existing EVO-014 telemetry (`PVSMetrics`, `SLOEvaluator`, `AlertRoutingEngine`, [`docs/operations/slos.md`](../operations/slos.md)) without breaking any existing export or `pvs_*` metric.

---

## 1. The 15 Production SLOs

| Category | SLO ID | Comparison | Target | Window | Severity | Recording Rule | Runbook |
| --- | --- | :---: | ---: | :---: | :---: | --- | --- |
| Availability | `slo-availability-overall` | `>=` | `99.90%` | `30d` | `critical` | `product_value:availability:ratio:5m` | [Runbook](../runbooks/slo-availability-overall.md) |
| Availability | `slo-availability-per-adapter` | `>=` | `99.50%` | `7d` | `high` | `product_value:availability_per_adapter:ratio:5m` | [Runbook](../runbooks/slo-availability-per-adapter.md) |
| Availability | `slo-availability-per-usecase` | `>=` | `99.00%` | `7d` | `medium` | `product_value:availability_per_usecase:ratio:5m` | [Runbook](../runbooks/slo-availability-per-usecase.md) |
| Latency | `slo-latency-p50` | `<=` | `2.0s` | `7d` | `low` | `product_value:latency:p50:5m` | [Runbook](../runbooks/slo-latency-p50.md) |
| Latency | `slo-latency-p95` | `<=` | `5.0s` | `7d` | `critical` | `product_value:latency:p95:5m` | [Runbook](../runbooks/slo-latency-p95.md) |
| Latency | `slo-latency-p99` | `<=` | `10.0s` | `7d` | `medium` | `product_value:latency:p99:5m` | [Runbook](../runbooks/slo-latency-p99.md) |
| Latency | `slo-latency-p100` | `<=` | `30.0s` | `1d` | `high` | `product_value:latency:max:5m` | [Runbook](../runbooks/slo-latency-p100.md) |
| Quality | `slo-quality-correctness` | `>=` | `95.00%` | `7d` | `critical` | `product_value:quality:correctness:ratio:1h` | [Runbook](../runbooks/slo-quality-correctness.md) |
| Quality | `slo-quality-relevance` | `>=` | `90.00%` | `7d` | `medium` | `product_value:quality:relevance:avg:1h` | [Runbook](../runbooks/slo-quality-relevance.md) |
| Quality | `slo-quality-coherence` | `>=` | `90.00%` | `7d` | `medium` | `product_value:quality:coherence:avg:1h` | [Runbook](../runbooks/slo-quality-coherence.md) |
| Quality | `slo-quality-hallucination` | `<=` | `5.00%` | `7d` | `high` | `product_value:quality:hallucination:ratio:1h` | [Runbook](../runbooks/slo-quality-hallucination.md) |
| Quality | `slo-quality-intent-accuracy` | `>=` | `95.00%` | `7d` | `high` | `product_value:quality:intent_accuracy:ratio:1h` | [Runbook](../runbooks/slo-quality-intent-accuracy.md) |
| Business | `slo-business-value-calc-success` | `>=` | `98.00%` | `7d` | `critical` | `product_value:business:value_calc_success:ratio:5m` | [Runbook](../runbooks/slo-business-value-calc-success.md) |
| Business | `slo-business-feature-comparison` | `>=` | `95.00%` | `7d` | `high` | `product_value:business:feature_comparison:ratio:1h` | [Runbook](../runbooks/slo-business-feature-comparison.md) |
| Business | `slo-business-roi-correctness` | `>=` | `98.00%` | `7d` | `critical` | `product_value:business:roi_correctness:ratio:1h` | [Runbook](../runbooks/slo-business-roi-correctness.md) |

---

## 2. Running & Validating Locally

```bash
# Validate schema, count (15), targets, PromQL balance/cardinality, runbooks, and SHA-256 lock
python scripts/monitoring/validate_slos.py --config config/slo/slo_definitions.yaml --check-hash

# Preview a simulated violation payload offline (no Docker needed)
python scripts/monitoring/simulate_slo_violation.py --slo-id slo-availability-overall --inject-failures 100 --dry-run

# Launch Prometheus + AlertManager + Grafana + optional SLO Engine sidecar
./scripts/monitoring/setup_monitoring.sh --with-slo-engine

# Run a single evaluation sweep directly
python -m product_value_system.monitoring.slo_engine \
  --config config/slo/slo_definitions.yaml \
  --prometheus-url http://localhost:9090 \
  --alertmanager-url http://localhost:9093 \
  --once
```

---

## 3. Related Monitoring Guides

- [Error Budget Policy & Burn Rate Guide](error-budget.md)
- [Alerting & On-Call Routing Guide](alerting.md)
- [Grafana Dashboards User Guide](grafana-dashboards.md)
