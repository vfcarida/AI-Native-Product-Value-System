# Runbook: Overall Availability SLO Violation

| Field | Value |
| --- | --- |
| **SLO ID** | `slo-availability-overall` |
| **Category** | `availability` |
| **Severity** | `critical` |
| **Target** | `>= 99.90%` (`ratio`) |
| **Measurement Window** | `30d` |
| **Error Budget** | 0.1% (~43.2 min / 30 days) |
| **Alert Trigger** | `SLO_Availability_Overall_Violated` (`10.0x` burn rate) |
| **Recording Rule** | `product_value:availability:ratio:5m` |

---

## 1. Description & Symptoms

Percentage of successful product value calculation requests across all adapters and use cases.

- Alert `SLO_Availability_Overall_Violated` is firing in AlertManager / Grafana (`slo-overview` & `slo-availability`).
- Prometheus gauge `product_value_slo_compliance{slo_id="slo-availability-overall"}` transitions to `0`.
- Remaining budget gauge `product_value_slo_error_budget_remaining{slo_id="slo-availability-overall"}` declines toward the warning (`50%`) or deploy-freeze (`10%`) threshold.

## 2. Impact

- **User Impact**: Callers relying on the AI-Native Product Value System experience degraded `availability` outside the committed `>= 99.90%` envelope.
- **Business Impact**: Prolonged outage (>43.2 min/month) breaches platform SLA and blocks automated prioritization workflows.

## 3. Common Root Causes

- Upstream LLM provider outage or quota exhaustion across default routing provider.
- Recent deployment introducing a startup, dependency, or runtime serialization bug.
- PostgreSQL connection pool exhaustion or Redis TLS authentication failure.

## 4. Diagnosis Steps

### Step 1 — Inspect the Live Recording Rule Value

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value:availability:ratio:5m' | jq '.data.result'
```

### Step 2 — Run Primary Breakdown Query

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=sum by (status) (rate(product_value_request_total[5m]))' | jq '.data.result'
```

### Step 3 — Cross-Check Correlated Signal & Error Budget

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value:availability_per_adapter:ratio:5m' | jq '.data.result'

curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value_slo_error_budget_remaining{slo_id="slo-availability-overall"}' | jq '.data.result'
```

### Step 4 — Inspect Structured Application Logs

```bash
# AWS ECS Fargate (CloudWatch Logs)
aws logs tail /ecs/prod-product-value-system --since 15m --filter-pattern '(?i)(500|502|503|unhandled|exception|traceback)'

# AWS EKS / Kubernetes
kubectl logs -n product-value-system -l app.kubernetes.io/name=product-value-system --tail=100 --since=15m \
  | grep -E '(?i)(500|502|503|unhandled|exception|traceback)'
```

## 5. Mitigation Steps

### Quick Fixes (Restore SLO First)

1. Shift routing to a healthy LLM provider (`PVS_MODEL_PROVIDER=bedrock` or healthy secondary) and force service rollout.
2. If errors started within 15 minutes of a release, roll back immediately via `gh workflow run rollback.yml` (ECS) or `helm rollback` (EKS).
3. Confirm `GET /health/ready` dependency statuses to isolate DB vs. Redis vs. LLM failures.

### Long-Term Prevention

1. Maintain automated cross-provider circuit breakers and jittered retries.
2. Gate deployments behind `.github/workflows/contract-tests.yml` and `.github/workflows/eval-gate.yml`.

## 6. Escalation Path

1. **L1 — On-Call SRE (`0–5 min`)**: Acknowledge page, verify alert scope in Grafana (`/d/slo-availability`), inspect recent deploys.
2. **L2 — Backend / Platform Team Lead (`15 min`)**: Escalate if mitigation has not reversed burn rate below `1.0x`.
3. **L3 — Incident Commander / Vendor Support (`30 min`)**: Declare SEV-1 for sustained critical breach; freeze non-critical releases if remaining budget drops below `10%`.

## 7. Post-Incident Checklist

- [ ] Confirm `product_value_slo_compliance{slo_id="slo-availability-overall"} == 1` for at least 15 minutes and alert transitions to `resolved`.
- [ ] Record consumed error budget in the weekly SRE reliability review.
- [ ] Complete blameless postmortem using [Postmortem Template](../operations/postmortem-template.md) for `critical`/`high` events.
- [ ] Update this runbook and add regression tests covering the root cause.

## 8. Related Links

- [Incident: High Error Rate](./incident-high-error-rate.md)
- [Incident: API Unavailable](./incident-api-unavailable.md)
- [Deployment Rollback](./deployment/03-rollback-deployment.md)
- [SLO Monitoring Guide](../monitoring/slo-guide.md)
- [Error Budget Policy](../monitoring/error-budget.md)
- [On-Call Quick Reference](./oncall-quick-reference.md)
