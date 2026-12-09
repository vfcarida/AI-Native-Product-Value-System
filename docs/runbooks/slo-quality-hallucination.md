# Runbook: Hallucination Rate SLO Violation

| Field | Value |
| --- | --- |
| **SLO ID** | `slo-quality-hallucination` |
| **Category** | `quality` |
| **Severity** | `high` |
| **Target** | `<= 5.00%` (`ratio`) |
| **Measurement Window** | `7d` |
| **Error Budget** | 5.0% inverted ceiling (target <= 5.0%; upper exhaustion at 10.0% / 7d) |
| **Alert Trigger** | `SLO_Quality_Hallucination_Violated` (`2.0x` burn rate) |
| **Recording Rule** | `product_value:quality:hallucination:ratio:1h` |

---

## 1. Description & Symptoms

Fraction of responses flagged for unsupported or fabricated claims (lower is better; inverted SLO).

- Alert `SLO_Quality_Hallucination_Violated` is firing in AlertManager / Grafana (`slo-overview` & `slo-quality`).
- Prometheus gauge `product_value_slo_compliance{slo_id="slo-quality-hallucination"}` transitions to `0`.
- Remaining budget gauge `product_value_slo_error_budget_remaining{slo_id="slo-quality-hallucination"}` declines toward the warning (`50%`) or deploy-freeze (`10%`) threshold.

## 2. Impact

- **User Impact**: Callers relying on the AI-Native Product Value System experience degraded `quality` outside the committed `<= 5.00%` envelope.
- **Business Impact**: Fabricated citations or financials introduce compliance, audit, and executive decision risk.

## 3. Common Root Causes

- Missing grounding evidence or empty retrieval payload forcing the model to guess figures.
- Prompt injection attempt bypassing instruction hierarchy (check OWASP LLM01 logs).
- Down-tiered small model extrapolating unsupported financial metrics.

## 4. Diagnosis Steps

### Step 1 — Inspect the Live Recording Rule Value

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value:quality:hallucination:ratio:1h' | jq '.data.result'
```

### Step 2 — Run Primary Breakdown Query

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value:quality:hallucination:ratio:1h' | jq '.data.result'
```

### Step 3 — Cross-Check Correlated Signal & Error Budget

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=sum(rate(product_value_hallucination_total[1h]))' | jq '.data.result'

curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value_slo_error_budget_remaining{slo_id="slo-quality-hallucination"}' | jq '.data.result'
```

### Step 4 — Inspect Structured Application Logs

```bash
# AWS ECS Fargate (CloudWatch Logs)
aws logs tail /ecs/prod-product-value-system --since 15m --filter-pattern '(?i)(hallucination|ungrounded|citation|SafetyJudge)'

# AWS EKS / Kubernetes
kubectl logs -n product-value-system -l app.kubernetes.io/name=product-value-system --tail=100 --since=15m \
  | grep -E '(?i)(hallucination|ungrounded|citation|SafetyJudge)'
```

## 5. Mitigation Steps

### Quick Fixes (Restore SLO First)

1. Switch affected workflow back to a stronger reasoning model (e.g., Claude 3.5/4 Sonnet or GPT-4o).
2. Inspect security logs for elevated `PromptInjectionDetector` triggers during the same window.
3. Require explicit abstention (`insufficient data`) when input metrics are absent.

### Long-Term Prevention

1. Keep financial calculations deterministic in Python rather than free-form LLM arithmetic.
2. Expand adversarial test coverage in `tests/fixtures/adversarial_prompts.jsonl` (W1-01).

## 6. Escalation Path

1. **L1 — On-Call SRE (`0–5 min`)**: Acknowledge page, verify alert scope in Grafana (`/d/slo-quality`), inspect recent deploys.
2. **L2 — AI Quality / ML Maintainers (`15 min`)**: Escalate if mitigation has not reversed burn rate below `1.0x`.
3. **L3 — Incident Commander / Vendor Support (`30 min`)**: Declare SEV-1 for sustained critical breach; freeze non-critical releases if remaining budget drops below `10%`.

## 7. Post-Incident Checklist

- [ ] Confirm `product_value_slo_compliance{slo_id="slo-quality-hallucination"} == 1` for at least 15 minutes and alert transitions to `resolved`.
- [ ] Record consumed error budget in the weekly SRE reliability review.
- [ ] Complete blameless postmortem using [Postmortem Template](../operations/postmortem-template.md) for `critical`/`high` events.
- [ ] Update this runbook and add regression tests covering the root cause.

## 8. Related Links

- [Prompt Injection Testing (W1-01)](../security/prompt-injection-testing.md)
- [Golden Dataset Guide](../testing/golden-dataset-guide.md)
- [SLO Runbook: ROI Correctness](./slo-business-roi-correctness.md)
- [SLO Monitoring Guide](../monitoring/slo-guide.md)
- [Error Budget Policy](../monitoring/error-budget.md)
- [On-Call Quick Reference](./oncall-quick-reference.md)
