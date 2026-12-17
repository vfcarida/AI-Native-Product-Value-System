# Runbook 16: SLO Error Budget Exhaustion & Burn Alerts

| Field | Value |
| :--- | :--- |
| **Category** | Observability / SRE Reliability |
| **Severity** | P0 / SEV-1 (Burn Rate > 14.4x), P1 (Burn Rate > 2x) |
| **Error Codes** | `PVS-SLO-001`, `PVS-SLO-002` |
| **CLI Filter** | `pvs-diagnose --category=performance --category=config --verbose` |

## Symptoms

- AlertManager pages on multi-window burn-rate alert (2% budget burned in 1h, or 5% in 6h)
- Remaining 30-day SLO error budget drops below 10% across any of the 15 defined SLOs (availability, latency, quality, or business outcomes)
- `SLODefinitionsConfigCheck` or `GrafanaDashboardsJSONCheck` reports invalid rules or dashboards
- Prometheus scrape or OpenTelemetry OTLP exporter reports dropped metrics/spans

## Impact

- Customer-visible reliability degradation; per Error Budget Policy, non-emergency feature deployments must freeze until reliability recovers.

## Quick Diagnosis

```bash
# Validate SLO configuration, Grafana JSON dashboards, and local hot-path latencies
pvs-diagnose --category=config --verbose
pvs-diagnose --category=performance --verbose
pvs-diagnose --category=dependency --verbose

# Run SLO monitoring & error-budget test suite
pytest tests/monitoring/ -q
```

## Common Root Causes & Remediation

### Cause 1: Recent Deployment Regression Burning Error Budget
1. Freeze all non-emergency rollouts immediately.
2. Correlate the burn-rate spike timestamp with recent Helm/Flagger releases or prompt/model changes.
3. Roll back the offending release or disable the feature flag kill switch ([Emergency Procedures](../emergency_procedures.md)).

### Cause 2: Upstream LLM Provider Outage or Latency Spike
Enable multi-provider routing spillover (`ModelRouter`) and verify L1–L4 prompt cache hit rates are cushioning upstream load.

### Cause 3: Broken Telemetry Pipeline (`PVS-SLO-002`)
```bash
# Check OpenTelemetry Collector and Prometheus targets in EKS
kubectl get pods -n monitoring
kubectl logs -n monitoring -l app.kubernetes.io/name=opentelemetry-collector --tail=50
```

## Verification & Prevention

- Review [15-SLO Monitoring Guide](../../monitoring/slo-guide.md) and [Error Budget Policy](../../monitoring/error-budget.md).
- Gate every progressive delivery canary directly on Prometheus SLI recording rules.

## Escalation

If error budget hits 0%, convene a joint SRE + Product Engineering reliability sprint and require Incident Commander sign-off before resuming feature launches.

Back to [Troubleshooting Hub](../index.md) · [Quick Reference](../quick_reference.md).
