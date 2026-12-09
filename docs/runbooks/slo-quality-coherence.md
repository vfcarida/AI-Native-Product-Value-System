# Runbook: Coherence Score SLO Violation

| Field | Value |
| --- | --- |
| **SLO ID** | `slo-quality-coherence` |
| **Category** | `quality` |
| **Severity** | `medium` |
| **Target** | `>= 90.00%` (`ratio`) |
| **Measurement Window** | `7d` |
| **Error Budget** | Tolerance -0.05 (target >= 0.90, alert < 0.85; <= 10% violations / 7d) |
| **Alert Trigger** | `SLO_Quality_Coherence_Violated` (tolerance ceiling (`1.0x`)) |
| **Recording Rule** | `product_value:quality:coherence:avg:1h` |

---

## 1. Description & Symptoms

Mean coherence judge score (0.0-1.0) confirming metric-to-recommendation logical consistency.

- Alert `SLO_Quality_Coherence_Violated` is firing in AlertManager / Grafana (`slo-overview` & `slo-quality`).
- Prometheus gauge `product_value_slo_compliance{slo_id="slo-quality-coherence"}` transitions to `0`.
- Remaining budget gauge `product_value_slo_error_budget_remaining{slo_id="slo-quality-coherence"}` declines toward the warning (`50%`) or deploy-freeze (`10%`) threshold.

## 2. Impact

- **User Impact**: Callers relying on the AI-Native Product Value System experience degraded `quality` outside the committed `>= 90.00%` envelope.
- **Business Impact**: Contradictory rankings erode executive trust in generated specification artifacts.

## 3. Common Root Causes

- Response truncation (`finish_reason=length`) cutting off justifications or tables mid-sentence.
- Elevated `temperature` parameter introducing erratic ranking justifications.
- Conflicting system and developer instructions merged during prompt assembly.

## 4. Diagnosis Steps

### Step 1 — Inspect the Live Recording Rule Value

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value:quality:coherence:avg:1h' | jq '.data.result'
```

### Step 2 — Run Primary Breakdown Query

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=avg(product_value_eval_coherence_score)' | jq '.data.result'
```

### Step 3 — Cross-Check Correlated Signal & Error Budget

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value:quality:correctness:ratio:1h' | jq '.data.result'

curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value_slo_error_budget_remaining{slo_id="slo-quality-coherence"}' | jq '.data.result'
```

### Step 4 — Inspect Structured Application Logs

```bash
# AWS ECS Fargate (CloudWatch Logs)
aws logs tail /ecs/prod-product-value-system --since 15m --filter-pattern '(?i)(CoherenceJudge|contradict|truncated|max_tokens)'

# AWS EKS / Kubernetes
kubectl logs -n product-value-system -l app.kubernetes.io/name=product-value-system --tail=100 --since=15m \
  | grep -E '(?i)(CoherenceJudge|contradict|truncated|max_tokens)'
```

## 5. Mitigation Steps

### Quick Fixes (Restore SLO First)

1. Check `finish_reason` distributions for `length` truncation and raise `max_tokens` headroom if needed.
2. Revert temperature settings to deterministic analytical values (`<= 0.2`) for scoring tasks.

### Long-Term Prevention

1. Validate structured output schemas (JSON Schema under `schemas/`) prior to rendering Markdown prose.
2. Add monotonic ranking assertions to every new product-value workflow.

## 6. Escalation Path

1. **L1 — On-Call SRE (`0–5 min`)**: Acknowledge page, verify alert scope in Grafana (`/d/slo-quality`), inspect recent deploys.
2. **L2 — AI Quality / ML Maintainers (`15 min`)**: Escalate if mitigation has not reversed burn rate below `1.0x`.
3. **L3 — Incident Commander / Vendor Support (`30 min`)**: Declare SEV-1 for sustained critical breach; freeze non-critical releases if remaining budget drops below `10%`.

## 7. Post-Incident Checklist

- [ ] Confirm `product_value_slo_compliance{slo_id="slo-quality-coherence"} == 1` for at least 15 minutes and alert transitions to `resolved`.
- [ ] Record consumed error budget in the weekly SRE reliability review.
- [ ] Complete blameless postmortem using [Postmortem Template](../operations/postmortem-template.md) for `critical`/`high` events.
- [ ] Update this runbook and add regression tests covering the root cause.

## 8. Related Links

- [Golden Dataset Guide](../testing/golden-dataset-guide.md)
- [SLO Runbook: Correctness Rate](./slo-quality-correctness.md)
- [SLO Monitoring Guide](../monitoring/slo-guide.md)
- [Error Budget Policy](../monitoring/error-budget.md)
- [On-Call Quick Reference](./oncall-quick-reference.md)
