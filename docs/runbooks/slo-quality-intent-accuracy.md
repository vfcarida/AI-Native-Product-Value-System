# Runbook: Intent Accuracy SLO Violation

| Field | Value |
| --- | --- |
| **SLO ID** | `slo-quality-intent-accuracy` |
| **Category** | `quality` |
| **Severity** | `high` |
| **Target** | `>= 95.00%` (`ratio`) |
| **Measurement Window** | `7d` |
| **Error Budget** | 5.0% misclassification budget over 7 days (target >= 95%) |
| **Alert Trigger** | `SLO_Quality_Intent_Accuracy_Violated` (`5.0x` burn rate) |
| **Recording Rule** | `product_value:quality:intent_accuracy:ratio:1h` |

---

## 1. Description & Symptoms

Share of incoming requests routed to the intended analytical workflow and agent.

- Alert `SLO_Quality_Intent_Accuracy_Violated` is firing in AlertManager / Grafana (`slo-overview` & `slo-quality`).
- Prometheus gauge `product_value_slo_compliance{slo_id="slo-quality-intent-accuracy"}` transitions to `0`.
- Remaining budget gauge `product_value_slo_error_budget_remaining{slo_id="slo-quality-intent-accuracy"}` declines toward the warning (`50%`) or deploy-freeze (`10%`) threshold.

## 2. Impact

- **User Impact**: Callers relying on the AI-Native Product Value System experience degraded `quality` outside the committed `>= 95.00%` envelope.
- **Business Impact**: Misclassified intents invoke inappropriate agents, wasting LLM budget and returning unhelpful artifacts.

## 3. Common Root Causes

- New product feature keywords or multilingual phrasing confusing the complexity/intent classifier.
- Threshold edit in `config/routing.yaml` skewing class boundaries.
- Ambiguous adversarial prompts triggering misroutes.

## 4. Diagnosis Steps

### Step 1 — Inspect the Live Recording Rule Value

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value:quality:intent_accuracy:ratio:1h' | jq '.data.result'
```

### Step 2 — Run Primary Breakdown Query

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value:quality:intent_accuracy:ratio:1h' | jq '.data.result'
```

### Step 3 — Cross-Check Correlated Signal & Error Budget

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=sum by (use_case) (rate(product_value_request_total[1h]))' | jq '.data.result'

curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value_slo_error_budget_remaining{slo_id="slo-quality-intent-accuracy"}' | jq '.data.result'
```

### Step 4 — Inspect Structured Application Logs

```bash
# AWS ECS Fargate (CloudWatch Logs)
aws logs tail /ecs/prod-product-value-system --since 15m --filter-pattern '(?i)(intent|classifier|route_decision|ambigu)'

# AWS EKS / Kubernetes
kubectl logs -n product-value-system -l app.kubernetes.io/name=product-value-system --tail=100 --since=15m \
  | grep -E '(?i)(intent|classifier|route_decision|ambigu)'
```

## 5. Mitigation Steps

### Quick Fixes (Restore SLO First)

1. Diff recent changes in `config/routing.yaml` and revert miscalibrated thresholds.
2. Check confusion counts across `comparison`, `calculation`, `prioritization`, and `risk_assessment`.

### Long-Term Prevention

1. Add misclassified anonymized inputs into the regression evaluation suite.
2. Return clarifying follow-up prompts whenever top-2 intent confidence margin is narrow.

## 6. Escalation Path

1. **L1 — On-Call SRE (`0–5 min`)**: Acknowledge page, verify alert scope in Grafana (`/d/slo-quality`), inspect recent deploys.
2. **L2 — AI Quality / ML Maintainers (`15 min`)**: Escalate if mitigation has not reversed burn rate below `1.0x`.
3. **L3 — Incident Commander / Vendor Support (`30 min`)**: Declare SEV-1 for sustained critical breach; freeze non-critical releases if remaining budget drops below `10%`.

## 7. Post-Incident Checklist

- [ ] Confirm `product_value_slo_compliance{slo_id="slo-quality-intent-accuracy"} == 1` for at least 15 minutes and alert transitions to `resolved`.
- [ ] Record consumed error budget in the weekly SRE reliability review.
- [ ] Complete blameless postmortem using [Postmortem Template](../operations/postmortem-template.md) for `critical`/`high` events.
- [ ] Update this runbook and add regression tests covering the root cause.

## 8. Related Links

- [SLO Runbook: Relevance Score](./slo-quality-relevance.md)
- [SLO Runbook: Availability per Use Case](./slo-availability-per-usecase.md)
- [SLO Monitoring Guide](../monitoring/slo-guide.md)
- [Error Budget Policy](../monitoring/error-budget.md)
- [On-Call Quick Reference](./oncall-quick-reference.md)
