# Runbook: Latency p99 SLO Violation

| Field | Value |
| --- | --- |
| **SLO ID** | `slo-latency-p99` |
| **Category** | `latency` |
| **Severity** | `medium` |
| **Target** | `<= 10.0s` (`seconds`) |
| **Measurement Window** | `7d` |
| **Error Budget** | Tolerance +2.0s (target <= 10.0s; <= 5% violations / 7d) |
| **Alert Trigger** | `SLO_Latency_P99_Violated` (tolerance ceiling (`1.0x`)) |
| **Recording Rule** | `product_value:latency:p99:5m` |

---

## 1. Description & Symptoms

99th percentile tail latency for complex multi-feature analyses.

- Alert `SLO_Latency_P99_Violated` is firing in AlertManager / Grafana (`slo-overview` & `slo-latency`).
- Prometheus gauge `product_value_slo_compliance{slo_id="slo-latency-p99"}` transitions to `0`.
- Remaining budget gauge `product_value_slo_error_budget_remaining{slo_id="slo-latency-p99"}` declines toward the warning (`50%`) or deploy-freeze (`10%`) threshold.

## 2. Impact

- **User Impact**: Callers relying on the AI-Native Product Value System experience degraded `latency` outside the committed `<= 10.0s` envelope.
- **Business Impact**: Tail latency spikes stall batch evaluation jobs and tie up concurrent Uvicorn workers.

## 3. Common Root Causes

- Oversized user context payloads pushing multi-thousand-token generations.
- Multiple stacked retry attempts near timeout boundaries.
- Database checkpoint stalls or cold container startup under burst autoscaling.

## 4. Diagnosis Steps

### Step 1 — Inspect the Live Recording Rule Value

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value:latency:p99:5m' | jq '.data.result'
```

### Step 2 — Run Primary Breakdown Query

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=histogram_quantile(0.99, sum by (le, use_case) (rate(product_value_request_duration_seconds_bucket[5m])))' | jq '.data.result'
```

### Step 3 — Cross-Check Correlated Signal & Error Budget

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=max(product_value_request_duration_seconds)' | jq '.data.result'

curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value_slo_error_budget_remaining{slo_id="slo-latency-p99"}' | jq '.data.result'
```

### Step 4 — Inspect Structured Application Logs

```bash
# AWS ECS Fargate (CloudWatch Logs)
aws logs tail /ecs/prod-product-value-system --since 15m --filter-pattern '(?i)(max_tokens|retry attempt|gc pause|timeout)'

# AWS EKS / Kubernetes
kubectl logs -n product-value-system -l app.kubernetes.io/name=product-value-system --tail=100 --since=15m \
  | grep -E '(?i)(max_tokens|retry attempt|gc pause|timeout)'
```

## 5. Mitigation Steps

### Quick Fixes (Restore SLO First)

1. Enable streaming (`stream()`) for interactive clients experiencing tail stalls.
2. Verify autoscaling `min_capacity` covers predictable daily traffic ramps without cold starts.

### Long-Term Prevention

1. Enforce input token budgets and route very long workflows asynchronously via `POST /api/v1/runs`.
2. Pre-warm scheduled scaling policies prior to peak business hours.

## 6. Escalation Path

1. **L1 — On-Call SRE (`0–5 min`)**: Acknowledge page, verify alert scope in Grafana (`/d/slo-latency`), inspect recent deploys.
2. **L2 — Backend / Platform Team Lead (`15 min`)**: Escalate if mitigation has not reversed burn rate below `1.0x`.
3. **L3 — Incident Commander / Vendor Support (`30 min`)**: Declare SEV-1 for sustained critical breach; freeze non-critical releases if remaining budget drops below `10%`.

## 7. Post-Incident Checklist

- [ ] Confirm `product_value_slo_compliance{slo_id="slo-latency-p99"} == 1` for at least 15 minutes and alert transitions to `resolved`.
- [ ] Record consumed error budget in the weekly SRE reliability review.
- [ ] Complete blameless postmortem using [Postmortem Template](../operations/postmortem-template.md) for `critical`/`high` events.
- [ ] Update this runbook and add regression tests covering the root cause.

## 8. Related Links

- [Incident: High Latency](./incident-high-latency.md)
- [Incident: Slow Queries](./incident-slow-queries.md)
- [Scaling Runbook](./deployment/05-scaling.md)
- [SLO Monitoring Guide](../monitoring/slo-guide.md)
- [Error Budget Policy](../monitoring/error-budget.md)
- [On-Call Quick Reference](./oncall-quick-reference.md)
