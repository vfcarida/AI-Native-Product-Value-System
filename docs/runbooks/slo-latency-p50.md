# Runbook: Latency p50 SLO Violation

| Field | Value |
| --- | --- |
| **SLO ID** | `slo-latency-p50` |
| **Category** | `latency` |
| **Severity** | `low` |
| **Target** | `<= 2.0s` (`seconds`) |
| **Measurement Window** | `7d` |
| **Error Budget** | Tolerance +0.5s (alert ceiling 2.5s; <= 5% violations / 7d) |
| **Alert Trigger** | `SLO_Latency_P50_Violated` (tolerance ceiling (`1.0x`)) |
| **Recording Rule** | `product_value:latency:p50:5m` |

---

## 1. Description & Symptoms

50th percentile end-to-end product value request latency.

- Alert `SLO_Latency_P50_Violated` is firing in AlertManager / Grafana (`slo-overview` & `slo-latency`).
- Prometheus gauge `product_value_slo_compliance{slo_id="slo-latency-p50"}` transitions to `0`.
- Remaining budget gauge `product_value_slo_error_budget_remaining{slo_id="slo-latency-p50"}` declines toward the warning (`50%`) or deploy-freeze (`10%`) threshold.

## 2. Impact

- **User Impact**: Callers relying on the AI-Native Product Value System experience degraded `latency` outside the committed `<= 2.0s` envelope.
- **Business Impact**: Elevated median responsiveness slows interactive planning sessions for product managers.

## 3. Common Root Causes

- Redis semantic/response cache hit-rate drop forcing fresh upstream LLM calls on repeated queries.
- Anthropic `cache_control` or Bedrock `cachePoint` prefix invalidation caused by dynamic prompt headers.
- Traffic routed to a heavier reasoning model instead of complexity-routed fast tier.

## 4. Diagnosis Steps

### Step 1 — Inspect the Live Recording Rule Value

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value:latency:p50:5m' | jq '.data.result'
```

### Step 2 — Run Primary Breakdown Query

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=histogram_quantile(0.50, sum by (le, adapter) (rate(product_value_request_duration_seconds_bucket[5m])))' | jq '.data.result'
```

### Step 3 — Cross-Check Correlated Signal & Error Budget

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=rate(product_value_request_total[5m])' | jq '.data.result'

curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value_slo_error_budget_remaining{slo_id="slo-latency-p50"}' | jq '.data.result'
```

### Step 4 — Inspect Structured Application Logs

```bash
# AWS ECS Fargate (CloudWatch Logs)
aws logs tail /ecs/prod-product-value-system --since 15m --filter-pattern '(?i)(duration_ms|latency|cache_miss)'

# AWS EKS / Kubernetes
kubectl logs -n product-value-system -l app.kubernetes.io/name=product-value-system --tail=100 --since=15m \
  | grep -E '(?i)(duration_ms|latency|cache_miss)'
```

## 5. Mitigation Steps

### Quick Fixes (Restore SLO First)

1. Verify ElastiCache Redis health and eviction counter (`Evictions`).
2. Confirm static system prompt prefixes precede dynamic timestamps so prompt caching hits stay high.
3. Inspect `config/routing.yaml` complexity thresholds for unintended upgrades to Opus/Pro models.

### Long-Term Prevention

1. Keep median requests under 2.0s via hybrid caching and complexity-aware routing.
2. Track latency regressions via `tests/benchmarks/test_adapter_performance.py`.

## 6. Escalation Path

1. **L1 — On-Call SRE (`0–5 min`)**: Acknowledge page, verify alert scope in Grafana (`/d/slo-latency`), inspect recent deploys.
2. **L2 — Backend / Platform Team Lead (`15 min`)**: Escalate if mitigation has not reversed burn rate below `1.0x`.
3. **L3 — Incident Commander / Vendor Support (`30 min`)**: Declare SEV-1 for sustained critical breach; freeze non-critical releases if remaining budget drops below `10%`.

## 7. Post-Incident Checklist

- [ ] Confirm `product_value_slo_compliance{slo_id="slo-latency-p50"} == 1` for at least 15 minutes and alert transitions to `resolved`.
- [ ] Record consumed error budget in the weekly SRE reliability review.
- [ ] Complete blameless postmortem using [Postmortem Template](../operations/postmortem-template.md) for `critical`/`high` events.
- [ ] Update this runbook and add regression tests covering the root cause.

## 8. Related Links

- [Incident: High Latency](./incident-high-latency.md)
- [Incident: Cache Degradation](./incident-cache-degradation.md)
- [Anthropic Caching Guide](../adapters/anthropic.md)
- [SLO Monitoring Guide](../monitoring/slo-guide.md)
- [Error Budget Policy](../monitoring/error-budget.md)
- [On-Call Quick Reference](./oncall-quick-reference.md)
