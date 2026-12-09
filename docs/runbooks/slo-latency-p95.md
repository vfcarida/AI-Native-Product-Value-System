# Runbook: Latency p95 SLO Violation

| Field | Value |
| --- | --- |
| **SLO ID** | `slo-latency-p95` |
| **Category** | `latency` |
| **Severity** | `critical` |
| **Target** | `<= 5.0s` (`seconds`) |
| **Measurement Window** | `7d` |
| **Error Budget** | Tolerance +1.0s (target <= 5.0s; <= 1% violations / 7d) |
| **Alert Trigger** | `SLO_Latency_P95_Violated` (tolerance ceiling (`1.0x`)) |
| **Recording Rule** | `product_value:latency:p95:5m` |

---

## 1. Description & Symptoms

95th percentile end-to-end product value request latency.

- Alert `SLO_Latency_P95_Violated` is firing in AlertManager / Grafana (`slo-overview` & `slo-latency`).
- Prometheus gauge `product_value_slo_compliance{slo_id="slo-latency-p95"}` transitions to `0`.
- Remaining budget gauge `product_value_slo_error_budget_remaining{slo_id="slo-latency-p95"}` declines toward the warning (`50%`) or deploy-freeze (`10%`) threshold.

## 2. Impact

- **User Impact**: Callers relying on the AI-Native Product Value System experience degraded `latency` outside the committed `<= 5.0s` envelope.
- **Business Impact**: 5% of callers experience >5s waits, triggering webhook retries and degrading Slack/Jira UX.

## 3. Common Root Causes

- Upstream LLM provider latency spike or frequent HTTP 429 exponential-backoff retries.
- ECS Fargate CPU throttling / saturated Uvicorn event loop.
- PostgreSQL slow queries or connection pool wait queuing.

## 4. Diagnosis Steps

### Step 1 — Inspect the Live Recording Rule Value

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value:latency:p95:5m' | jq '.data.result'
```

### Step 2 — Run Primary Breakdown Query

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=histogram_quantile(0.95, sum by (le, use_case) (rate(product_value_request_duration_seconds_bucket[5m])))' | jq '.data.result'
```

### Step 3 — Cross-Check Correlated Signal & Error Budget

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=histogram_quantile(0.95, sum by (le, adapter) (rate(llm_request_duration_seconds_bucket[5m])))' | jq '.data.result'

curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value_slo_error_budget_remaining{slo_id="slo-latency-p95"}' | jq '.data.result'
```

### Step 4 — Inspect Structured Application Logs

```bash
# AWS ECS Fargate (CloudWatch Logs)
aws logs tail /ecs/prod-product-value-system --since 15m --filter-pattern '(?i)(retry|backoff|slow query|timeout)'

# AWS EKS / Kubernetes
kubectl logs -n product-value-system -l app.kubernetes.io/name=product-value-system --tail=100 --since=15m \
  | grep -E '(?i)(retry|backoff|slow query|timeout)'
```

## 5. Mitigation Steps

### Quick Fixes (Restore SLO First)

1. Check whether latency originates inside `llm_request_duration_seconds` vs. application/DB spans.
2. Fail over slow adapter routing and scale ECS desired task count outward (Runbook 05).
3. Inspect `GET /health/metrics-summary` and RDS Performance Insights for active lock waits.

### Long-Term Prevention

1. Decouple background execution (`PVS_ENABLE_WORKER=false` on API pods/tasks).
2. Maintain hedged retries or adaptive model routing with strict per-call deadlines.

## 6. Escalation Path

1. **L1 — On-Call SRE (`0–5 min`)**: Acknowledge page, verify alert scope in Grafana (`/d/slo-latency`), inspect recent deploys.
2. **L2 — Backend / Platform Team Lead (`15 min`)**: Escalate if mitigation has not reversed burn rate below `1.0x`.
3. **L3 — Incident Commander / Vendor Support (`30 min`)**: Declare SEV-1 for sustained critical breach; freeze non-critical releases if remaining budget drops below `10%`.

## 7. Post-Incident Checklist

- [ ] Confirm `product_value_slo_compliance{slo_id="slo-latency-p95"} == 1` for at least 15 minutes and alert transitions to `resolved`.
- [ ] Record consumed error budget in the weekly SRE reliability review.
- [ ] Complete blameless postmortem using [Postmortem Template](../operations/postmortem-template.md) for `critical`/`high` events.
- [ ] Update this runbook and add regression tests covering the root cause.

## 8. Related Links

- [Incident: High Latency](./incident-high-latency.md)
- [Trace High Latency](./trace-high-latency.md)
- [Scaling Runbook](./deployment/05-scaling.md)
- [SLO Monitoring Guide](../monitoring/slo-guide.md)
- [Error Budget Policy](../monitoring/error-budget.md)
- [On-Call Quick Reference](./oncall-quick-reference.md)
