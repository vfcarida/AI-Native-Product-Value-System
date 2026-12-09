# Runbook: Correctness Rate SLO Violation

| Field | Value |
| --- | --- |
| **SLO ID** | `slo-quality-correctness` |
| **Category** | `quality` |
| **Severity** | `critical` |
| **Target** | `>= 95.00%` (`ratio`) |
| **Measurement Window** | `7d` |
| **Error Budget** | 5.0% failure budget over 7 days (W2-01 baseline >= 95%) |
| **Alert Trigger** | `SLO_Quality_Correctness_Violated` (`5.0x` burn rate) |
| **Recording Rule** | `product_value:quality:correctness:ratio:1h` |

---

## 1. Description & Symptoms

Share of evaluated responses passing correctness checks aligned with the W2-01 golden dataset baseline.

- Alert `SLO_Quality_Correctness_Violated` is firing in AlertManager / Grafana (`slo-overview` & `slo-quality`).
- Prometheus gauge `product_value_slo_compliance{slo_id="slo-quality-correctness"}` transitions to `0`.
- Remaining budget gauge `product_value_slo_error_budget_remaining{slo_id="slo-quality-correctness"}` declines toward the warning (`50%`) or deploy-freeze (`10%`) threshold.

## 2. Impact

- **User Impact**: Callers relying on the AI-Native Product Value System experience degraded `quality` outside the committed `>= 95.00%` envelope.
- **Business Impact**: Incorrect outputs undermine roadmap investment decisions and violate the W2-01 release gate baseline.

## 3. Common Root Causes

- Silent upstream LLM model snapshot update shifting numeric reasoning or formatting.
- Prompt regression or accidental bypass of the W2-01 golden dataset evaluation gate.
- Truncated retrieval/context data producing incomplete factual answers.

## 4. Diagnosis Steps

### Step 1 — Inspect the Live Recording Rule Value

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value:quality:correctness:ratio:1h' | jq '.data.result'
```

### Step 2 — Run Primary Breakdown Query

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=sum by (category) (rate(product_value_eval_correctness_total{result="fail"}[1h]))' | jq '.data.result'
```

### Step 3 — Cross-Check Correlated Signal & Error Budget

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value:quality:hallucination:ratio:1h' | jq '.data.result'

curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value_slo_error_budget_remaining{slo_id="slo-quality-correctness"}' | jq '.data.result'
```

### Step 4 — Inspect Structured Application Logs

```bash
# AWS ECS Fargate (CloudWatch Logs)
aws logs tail /ecs/prod-product-value-system --since 15m --filter-pattern '(?i)(CorrectnessJudge|eval.*fail|regression)'

# AWS EKS / Kubernetes
kubectl logs -n product-value-system -l app.kubernetes.io/name=product-value-system --tail=100 --since=15m \
  | grep -E '(?i)(CorrectnessJudge|eval.*fail|regression)'
```

## 5. Mitigation Steps

### Quick Fixes (Restore SLO First)

1. Run `pytest tests/e2e/test_golden_regression.py -v` against the candidate model/prompt immediately.
2. Pin the adapter to the last verified dated model snapshot (avoid floating `-latest` aliases during incidents) and roll back recent prompt edits.

### Long-Term Prevention

1. Require `.github/workflows/eval-gate.yml` as a mandatory branch-protection status check on `main`.
2. Append newly discovered failing samples to `tests/fixtures/golden_datasets/product_value_v1.jsonl`.

## 6. Escalation Path

1. **L1 — On-Call SRE (`0–5 min`)**: Acknowledge page, verify alert scope in Grafana (`/d/slo-quality`), inspect recent deploys.
2. **L2 — AI Quality / ML Maintainers (`15 min`)**: Escalate if mitigation has not reversed burn rate below `1.0x`.
3. **L3 — Incident Commander / Vendor Support (`30 min`)**: Declare SEV-1 for sustained critical breach; freeze non-critical releases if remaining budget drops below `10%`.

## 7. Post-Incident Checklist

- [ ] Confirm `product_value_slo_compliance{slo_id="slo-quality-correctness"} == 1` for at least 15 minutes and alert transitions to `resolved`.
- [ ] Record consumed error budget in the weekly SRE reliability review.
- [ ] Complete blameless postmortem using [Postmortem Template](../operations/postmortem-template.md) for `critical`/`high` events.
- [ ] Update this runbook and add regression tests covering the root cause.

## 8. Related Links

- [Golden Dataset Guide](../testing/golden-dataset-guide.md)
- [Statistical Regression Detection](../testing/regression-detection.md)
- [Deployment Rollback](./deployment/03-rollback-deployment.md)
- [SLO Monitoring Guide](../monitoring/slo-guide.md)
- [Error Budget Policy](../monitoring/error-budget.md)
- [On-Call Quick Reference](./oncall-quick-reference.md)
