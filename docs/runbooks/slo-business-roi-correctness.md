# Runbook: ROI Calculation Correctness SLO Violation

| Field | Value |
| --- | --- |
| **SLO ID** | `slo-business-roi-correctness` |
| **Category** | `business` |
| **Severity** | `critical` |
| **Target** | `>= 98.00%` (`ratio`) |
| **Measurement Window** | `7d` |
| **Error Budget** | 2.0% out-of-tolerance budget over 7 days (target >= 98% within ±10%) |
| **Alert Trigger** | `SLO_Business_ROI_Correctness_Violated` (`10.0x` burn rate) |
| **Recording Rule** | `product_value:business:roi_correctness:ratio:1h` |

---

## 1. Description & Symptoms

Share of ROI estimates falling within the calibrated ±10% accuracy tolerance (W2-01 contract).

- Alert `SLO_Business_ROI_Correctness_Violated` is firing in AlertManager / Grafana (`slo-overview` & `slo-business`).
- Prometheus gauge `product_value_slo_compliance{slo_id="slo-business-roi-correctness"}` transitions to `0`.
- Remaining budget gauge `product_value_slo_error_budget_remaining{slo_id="slo-business-roi-correctness"}` declines toward the warning (`50%`) or deploy-freeze (`10%`) threshold.

## 2. Impact

- **User Impact**: Callers relying on the AI-Native Product Value System experience degraded `business` outside the committed `>= 98.00%` envelope.
- **Business Impact**: Inaccurate ROI projections distort FinOps investment approvals and executive business cases.

## 3. Common Root Causes

- Unit confusion (ratio `0.50` vs. percentage `50%`, monthly vs. annual revenue, or currency mismatch).
- Formula confusion between `(revenue - cost) / cost` and `revenue / cost`.
- LLM rounding drift when summarizing large multi-year NPV/ROI cash flows.

## 4. Diagnosis Steps

### Step 1 — Inspect the Live Recording Rule Value

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value:business:roi_correctness:ratio:1h' | jq '.data.result'
```

### Step 2 — Run Primary Breakdown Query

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=sum by (accuracy) (rate(product_value_roi_calculation_total[1h]))' | jq '.data.result'
```

### Step 3 — Cross-Check Correlated Signal & Error Budget

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value:quality:hallucination:ratio:1h' | jq '.data.result'

curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value_slo_error_budget_remaining{slo_id="slo-business-roi-correctness"}' | jq '.data.result'
```

### Step 4 — Inspect Structured Application Logs

```bash
# AWS ECS Fargate (CloudWatch Logs)
aws logs tail /ecs/prod-product-value-system --since 15m --filter-pattern '(?i)(roi|tolerance|percent|currency|overflow)'

# AWS EKS / Kubernetes
kubectl logs -n product-value-system -l app.kubernetes.io/name=product-value-system --tail=100 --since=15m \
  | grep -E '(?i)(roi|tolerance|percent|currency|overflow)'
```

## 5. Mitigation Steps

### Quick Fixes (Restore SLO First)

1. Re-run `calculation` golden cases (`62` mathematically verified scenarios in `product_value_v1.jsonl`) and inspect deviation direction (systematic offset vs. random variance).
2. Roll back immediately if a recent release modified formatting or prompt instructions for ROI reporting; notify FinOps stakeholders if inaccurate reports were exported.

### Long-Term Prevention

1. Keep `ROI = (benefit - cost) / cost` strictly evaluated by unit-tested Python code, never mentally by the LLM.
2. Require explicit time horizon and currency labels on every ROI input and output contract.

## 6. Escalation Path

1. **L1 — On-Call SRE (`0–5 min`)**: Acknowledge page, verify alert scope in Grafana (`/d/slo-business`), inspect recent deploys.
2. **L2 — AI Quality / ML Maintainers (`15 min`)**: Escalate if mitigation has not reversed burn rate below `1.0x`.
3. **L3 — Incident Commander / Vendor Support (`30 min`)**: Declare SEV-1 for sustained critical breach; freeze non-critical releases if remaining budget drops below `10%`.

## 7. Post-Incident Checklist

- [ ] Confirm `product_value_slo_compliance{slo_id="slo-business-roi-correctness"} == 1` for at least 15 minutes and alert transitions to `resolved`.
- [ ] Record consumed error budget in the weekly SRE reliability review.
- [ ] Complete blameless postmortem using [Postmortem Template](../operations/postmortem-template.md) for `critical`/`high` events.
- [ ] Update this runbook and add regression tests covering the root cause.

## 8. Related Links

- [FinOps Cost Management](../COST_MANAGEMENT.md)
- [Golden Dataset Guide](../testing/golden-dataset-guide.md)
- [SLO Runbook: Value Calc Success](./slo-business-value-calc-success.md)
- [SLO Monitoring Guide](../monitoring/slo-guide.md)
- [Error Budget Policy](../monitoring/error-budget.md)
- [On-Call Quick Reference](./oncall-quick-reference.md)
