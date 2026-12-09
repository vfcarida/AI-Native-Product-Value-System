# Runbook: Feature Comparison Accuracy SLO Violation

| Field | Value |
| --- | --- |
| **SLO ID** | `slo-business-feature-comparison` |
| **Category** | `business` |
| **Severity** | `high` |
| **Target** | `>= 95.00%` (`ratio`) |
| **Measurement Window** | `7d` |
| **Error Budget** | 5.0% inaccuracy budget over 7 days (target >= 95%) |
| **Alert Trigger** | `SLO_Business_Feature_Comparison_Violated` (`5.0x` burn rate) |
| **Recording Rule** | `product_value:business:feature_comparison:ratio:1h` |

---

## 1. Description & Symptoms

Share of multi-feature trade-off comparisons producing the expected top recommendation.

- Alert `SLO_Business_Feature_Comparison_Violated` is firing in AlertManager / Grafana (`slo-overview` & `slo-business`).
- Prometheus gauge `product_value_slo_compliance{slo_id="slo-business-feature-comparison"}` transitions to `0`.
- Remaining budget gauge `product_value_slo_error_budget_remaining{slo_id="slo-business-feature-comparison"}` declines toward the warning (`50%`) or deploy-freeze (`10%`) threshold.

## 2. Impact

- **User Impact**: Callers relying on the AI-Native Product Value System experience degraded `business` outside the committed `>= 95.00%` envelope.
- **Business Impact**: Misranked initiatives divert engineering sprint capacity away from highest-ROI features.

## 3. Common Root Causes

- Scoring weight drift (RICE/WSJF/ROI factors) or inverted sort order during refactoring.
- Tie-breaking instability when two candidate features have nearly identical value scores.
- Model position bias favoring the first option presented in comparison prompts.

## 4. Diagnosis Steps

### Step 1 — Inspect the Live Recording Rule Value

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value:business:feature_comparison:ratio:1h' | jq '.data.result'
```

### Step 2 — Run Primary Breakdown Query

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=sum by (result) (rate(product_value_comparison_total[1h]))' | jq '.data.result'
```

### Step 3 — Cross-Check Correlated Signal & Error Budget

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value:quality:correctness:ratio:1h' | jq '.data.result'

curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value_slo_error_budget_remaining{slo_id="slo-business-feature-comparison"}' | jq '.data.result'
```

### Step 4 — Inspect Structured Application Logs

```bash
# AWS ECS Fargate (CloudWatch Logs)
aws logs tail /ecs/prod-product-value-system --since 15m --filter-pattern '(?i)(comparison|ranking|tie_break|weight)'

# AWS EKS / Kubernetes
kubectl logs -n product-value-system -l app.kubernetes.io/name=product-value-system --tail=100 --since=15m \
  | grep -E '(?i)(comparison|ranking|tie_break|weight)'
```

## 5. Mitigation Steps

### Quick Fixes (Restore SLO First)

1. Run the `comparison` category subset of `tests/e2e/test_golden_regression.py` (`84` curated scenarios).
2. Revert any recent weight or comparison prompt template change.

### Long-Term Prevention

1. Compute composite numeric scores deterministically before invoking the LLM for narrative explanation.
2. Include order-invariance behavioral checks (swap Feature A / Feature B).

## 6. Escalation Path

1. **L1 — On-Call SRE (`0–5 min`)**: Acknowledge page, verify alert scope in Grafana (`/d/slo-business`), inspect recent deploys.
2. **L2 — AI Quality / ML Maintainers (`15 min`)**: Escalate if mitigation has not reversed burn rate below `1.0x`.
3. **L3 — Incident Commander / Vendor Support (`30 min`)**: Declare SEV-1 for sustained critical breach; freeze non-critical releases if remaining budget drops below `10%`.

## 7. Post-Incident Checklist

- [ ] Confirm `product_value_slo_compliance{slo_id="slo-business-feature-comparison"} == 1` for at least 15 minutes and alert transitions to `resolved`.
- [ ] Record consumed error budget in the weekly SRE reliability review.
- [ ] Complete blameless postmortem using [Postmortem Template](../operations/postmortem-template.md) for `critical`/`high` events.
- [ ] Update this runbook and add regression tests covering the root cause.

## 8. Related Links

- [Golden Dataset Guide](../testing/golden-dataset-guide.md)
- [SLO Runbook: Correctness Rate](./slo-quality-correctness.md)
- [SLO Monitoring Guide](../monitoring/slo-guide.md)
- [Error Budget Policy](../monitoring/error-budget.md)
- [On-Call Quick Reference](./oncall-quick-reference.md)
