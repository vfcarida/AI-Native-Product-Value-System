# Runbook: Value Calculation Success Rate SLO Violation

| Field | Value |
| --- | --- |
| **SLO ID** | `slo-business-value-calc-success` |
| **Category** | `business` |
| **Severity** | `critical` |
| **Target** | `>= 98.00%` (`ratio`) |
| **Measurement Window** | `7d` |
| **Error Budget** | 2.0% failure budget over 7 days (~3.36 h equivalent) |
| **Alert Trigger** | `SLO_Business_Value_Calc_Success_Violated` (`10.0x` burn rate) |
| **Recording Rule** | `product_value:business:value_calc_success:ratio:5m` |

---

## 1. Description & Symptoms

Share of end-to-end product value calculations completing with a persisted valid result.

- Alert `SLO_Business_Value_Calc_Success_Violated` is firing in AlertManager / Grafana (`slo-overview` & `slo-business`).
- Prometheus gauge `product_value_slo_compliance{slo_id="slo-business-value-calc-success"}` transitions to `0`.
- Remaining budget gauge `product_value_slo_error_budget_remaining{slo_id="slo-business-value-calc-success"}` declines toward the warning (`50%`) or deploy-freeze (`10%`) threshold.

## 2. Impact

- **User Impact**: Callers relying on the AI-Native Product Value System experience degraded `business` outside the committed `>= 98.00%` envelope.
- **Business Impact**: Directly blocks value-stream prioritization runs and quarterly portfolio scoring outputs.

## 3. Common Root Causes

- Divide-by-zero or negative-cost/currency normalization errors on edge-case payloads.
- Database write error persisting completed outcome ledger records.
- Downstream LLM JSON schema failure blocking structured score extraction.

## 4. Diagnosis Steps

### Step 1 — Inspect the Live Recording Rule Value

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value:business:value_calc_success:ratio:5m' | jq '.data.result'
```

### Step 2 — Run Primary Breakdown Query

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=sum by (result) (rate(product_value_calculation_total[5m]))' | jq '.data.result'
```

### Step 3 — Cross-Check Correlated Signal & Error Budget

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value:availability:ratio:5m' | jq '.data.result'

curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value_slo_error_budget_remaining{slo_id="slo-business-value-calc-success"}' | jq '.data.result'
```

### Step 4 — Inspect Structured Application Logs

```bash
# AWS ECS Fargate (CloudWatch Logs)
aws logs tail /ecs/prod-product-value-system --since 15m --filter-pattern '(?i)(value_calc|ledger|ZeroDivisionError|ValidationError)'

# AWS EKS / Kubernetes
kubectl logs -n product-value-system -l app.kubernetes.io/name=product-value-system --tail=100 --since=15m \
  | grep -E '(?i)(value_calc|ledger|ZeroDivisionError|ValidationError)'
```

## 5. Mitigation Steps

### Quick Fixes (Restore SLO First)

1. Compare `product_value_calculation_total{result="error"}` against `pvs_errors_total` to isolate input bugs vs. DB outages.
2. Verify PostgreSQL disk headroom and write permissions on the primary RDS instance.
3. Roll back the latest deployment if failure jump correlates with a recent merge.

### Long-Term Prevention

1. Maintain zero-safe analytical arithmetic and defensive payload sanitization.
2. Add failed payload shapes (PII-scrubbed) to `tests/unit/` and golden datasets.

## 6. Escalation Path

1. **L1 — On-Call SRE (`0–5 min`)**: Acknowledge page, verify alert scope in Grafana (`/d/slo-business`), inspect recent deploys.
2. **L2 — AI Quality / ML Maintainers (`15 min`)**: Escalate if mitigation has not reversed burn rate below `1.0x`.
3. **L3 — Incident Commander / Vendor Support (`30 min`)**: Declare SEV-1 for sustained critical breach; freeze non-critical releases if remaining budget drops below `10%`.

## 7. Post-Incident Checklist

- [ ] Confirm `product_value_slo_compliance{slo_id="slo-business-value-calc-success"} == 1` for at least 15 minutes and alert transitions to `resolved`.
- [ ] Record consumed error budget in the weekly SRE reliability review.
- [ ] Complete blameless postmortem using [Postmortem Template](../operations/postmortem-template.md) for `critical`/`high` events.
- [ ] Update this runbook and add regression tests covering the root cause.

## 8. Related Links

- [SLO Runbook: Overall Availability](./slo-availability-overall.md)
- [SLO Runbook: ROI Correctness](./slo-business-roi-correctness.md)
- [Incident: DB Primary Down](./incident-database-primary-down.md)
- [SLO Monitoring Guide](../monitoring/slo-guide.md)
- [Error Budget Policy](../monitoring/error-budget.md)
- [On-Call Quick Reference](./oncall-quick-reference.md)
