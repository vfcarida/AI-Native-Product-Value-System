# Runbook: Latency p100 (Max) SLO Violation

| Field | Value |
| --- | --- |
| **SLO ID** | `slo-latency-p100` |
| **Category** | `latency` |
| **Severity** | `high` |
| **Target** | `<= 30.0s` (`seconds`) |
| **Measurement Window** | `1d` |
| **Error Budget** | Tolerance +10.0s (target <= 30.0s; <= 0.1% violations / 1d) |
| **Alert Trigger** | `SLO_Latency_P100_Violated` (tolerance ceiling (`1.0x`)) |
| **Recording Rule** | `product_value:latency:max:5m` |

---

## 1. Description & Symptoms

Maximum observed single-request latency guarding against unbounded hangs.

- Alert `SLO_Latency_P100_Violated` is firing in AlertManager / Grafana (`slo-overview` & `slo-latency`).
- Prometheus gauge `product_value_slo_compliance{slo_id="slo-latency-p100"}` transitions to `0`.
- Remaining budget gauge `product_value_slo_error_budget_remaining{slo_id="slo-latency-p100"}` declines toward the warning (`50%`) or deploy-freeze (`10%`) threshold.

## 2. Impact

- **User Impact**: Callers relying on the AI-Native Product Value System experience degraded `latency` outside the committed `<= 30.0s` envelope.
- **Business Impact**: Requests exceeding 30s risk upstream gateway timeouts and leaked HTTP/DB connection slots.

## 3. Common Root Causes

- Hung upstream TLS/SSE socket missing a per-read httpx timeout.
- Unbounded PostgreSQL transaction waiting on `AccessExclusiveLock`.
- Infinite tool-calling loop exceeding expected turn count.

## 4. Diagnosis Steps

### Step 1 — Inspect the Live Recording Rule Value

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value:latency:max:5m' | jq '.data.result'
```

### Step 2 — Run Primary Breakdown Query

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=topk(5, max by (adapter, use_case) (product_value_request_duration_seconds))' | jq '.data.result'
```

### Step 3 — Cross-Check Correlated Signal & Error Budget

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=pvs_active_runs' | jq '.data.result'

curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value_slo_error_budget_remaining{slo_id="slo-latency-p100"}' | jq '.data.result'
```

### Step 4 — Inspect Structured Application Logs

```bash
# AWS ECS Fargate (CloudWatch Logs)
aws logs tail /ecs/prod-product-value-system --since 15m --filter-pattern '(?i)(ReadTimeout|ConnectTimeout|CancelledError|504)'

# AWS EKS / Kubernetes
kubectl logs -n product-value-system -l app.kubernetes.io/name=product-value-system --tail=100 --since=15m \
  | grep -E '(?i)(ReadTimeout|ConnectTimeout|CancelledError|504)'
```

## 5. Mitigation Steps

### Quick Fixes (Restore SLO First)

1. Inspect active long-running tasks and confirm adapter `timeout <= 30s` and `idle_in_transaction_session_timeout = 60000`.
2. Terminate blocked PostgreSQL PIDs only after capturing `pg_stat_activity` context.

### Long-Term Prevention

1. Enforce `asyncio.timeout(30)` ceiling on synchronous API handlers and max agent step caps.
2. Keep async SSE heartbeats active below ALB's 120s idle timeout.

## 6. Escalation Path

1. **L1 — On-Call SRE (`0–5 min`)**: Acknowledge page, verify alert scope in Grafana (`/d/slo-latency`), inspect recent deploys.
2. **L2 — Backend / Platform Team Lead (`15 min`)**: Escalate if mitigation has not reversed burn rate below `1.0x`.
3. **L3 — Incident Commander / Vendor Support (`30 min`)**: Declare SEV-1 for sustained critical breach; freeze non-critical releases if remaining budget drops below `10%`.

## 7. Post-Incident Checklist

- [ ] Confirm `product_value_slo_compliance{slo_id="slo-latency-p100"} == 1` for at least 15 minutes and alert transitions to `resolved`.
- [ ] Record consumed error budget in the weekly SRE reliability review.
- [ ] Complete blameless postmortem using [Postmortem Template](../operations/postmortem-template.md) for `critical`/`high` events.
- [ ] Update this runbook and add regression tests covering the root cause.

## 8. Related Links

- [Incident: High Latency](./incident-high-latency.md)
- [Incident: DB Connection Exhaustion](./incident-database-connection-exhaustion.md)
- [Deployment Troubleshooting](./deployment/troubleshooting.md)
- [SLO Monitoring Guide](../monitoring/slo-guide.md)
- [Error Budget Policy](../monitoring/error-budget.md)
- [On-Call Quick Reference](./oncall-quick-reference.md)
