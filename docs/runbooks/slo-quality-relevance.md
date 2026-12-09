# Runbook: Relevance Score SLO Violation

| Field | Value |
| --- | --- |
| **SLO ID** | `slo-quality-relevance` |
| **Category** | `quality` |
| **Severity** | `medium` |
| **Target** | `>= 90.00%` (`ratio`) |
| **Measurement Window** | `7d` |
| **Error Budget** | Tolerance -0.05 (target >= 0.90, alert < 0.85; <= 10% violations / 7d) |
| **Alert Trigger** | `SLO_Quality_Relevance_Violated` (tolerance ceiling (`1.0x`)) |
| **Recording Rule** | `product_value:quality:relevance:avg:1h` |

---

## 1. Description & Symptoms

Mean relevance judge score (0.0-1.0) verifying outputs directly address user prompts.

- Alert `SLO_Quality_Relevance_Violated` is firing in AlertManager / Grafana (`slo-overview` & `slo-quality`).
- Prometheus gauge `product_value_slo_compliance{slo_id="slo-quality-relevance"}` transitions to `0`.
- Remaining budget gauge `product_value_slo_error_budget_remaining{slo_id="slo-quality-relevance"}` declines toward the warning (`50%`) or deploy-freeze (`10%`) threshold.

## 2. Impact

- **User Impact**: Callers relying on the AI-Native Product Value System experience degraded `quality` outside the committed `>= 90.00%` envelope.
- **Business Impact**: Off-topic recommendations force manual rework and lower stakeholder adoption.

## 3. Common Root Causes

- Distribution drift in incoming user questions outside documented prompt templates.
- Intent router dispatching prompts to an overly generic fallback agent.
- Stale cached semantic response served for a distinct user query (threshold too loose).

## 4. Diagnosis Steps

### Step 1 — Inspect the Live Recording Rule Value

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value:quality:relevance:avg:1h' | jq '.data.result'
```

### Step 2 — Run Primary Breakdown Query

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=avg(product_value_eval_relevance_score)' | jq '.data.result'
```

### Step 3 — Cross-Check Correlated Signal & Error Budget

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value:quality:intent_accuracy:ratio:1h' | jq '.data.result'

curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value_slo_error_budget_remaining{slo_id="slo-quality-relevance"}' | jq '.data.result'
```

### Step 4 — Inspect Structured Application Logs

```bash
# AWS ECS Fargate (CloudWatch Logs)
aws logs tail /ecs/prod-product-value-system --since 15m --filter-pattern '(?i)(RelevanceJudge|off_topic|intent)'

# AWS EKS / Kubernetes
kubectl logs -n product-value-system -l app.kubernetes.io/name=product-value-system --tail=100 --since=15m \
  | grep -E '(?i)(RelevanceJudge|off_topic|intent)'
```

## 5. Mitigation Steps

### Quick Fixes (Restore SLO First)

1. Sample 10–20 low-scoring anonymized traces to distinguish routing drift vs. overly aggressive semantic caching.
2. Tighten semantic cache similarity threshold in `config/caching.yaml` if cross-query bleed appears.

### Long-Term Prevention

1. Expand few-shot examples in `prompts/` for newly emerging product-management intents.
2. Recalibrate relevance judge thresholds alongside human spot reviews.

## 6. Escalation Path

1. **L1 — On-Call SRE (`0–5 min`)**: Acknowledge page, verify alert scope in Grafana (`/d/slo-quality`), inspect recent deploys.
2. **L2 — AI Quality / ML Maintainers (`15 min`)**: Escalate if mitigation has not reversed burn rate below `1.0x`.
3. **L3 — Incident Commander / Vendor Support (`30 min`)**: Declare SEV-1 for sustained critical breach; freeze non-critical releases if remaining budget drops below `10%`.

## 7. Post-Incident Checklist

- [ ] Confirm `product_value_slo_compliance{slo_id="slo-quality-relevance"} == 1` for at least 15 minutes and alert transitions to `resolved`.
- [ ] Record consumed error budget in the weekly SRE reliability review.
- [ ] Complete blameless postmortem using [Postmortem Template](../operations/postmortem-template.md) for `critical`/`high` events.
- [ ] Update this runbook and add regression tests covering the root cause.

## 8. Related Links

- [Golden Dataset Guide](../testing/golden-dataset-guide.md)
- [SLO Runbook: Intent Accuracy](./slo-quality-intent-accuracy.md)
- [SLO Monitoring Guide](../monitoring/slo-guide.md)
- [Error Budget Policy](../monitoring/error-budget.md)
- [On-Call Quick Reference](./oncall-quick-reference.md)
