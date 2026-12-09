# Runbook: Availability per Use Case SLO Violation

| Field | Value |
| --- | --- |
| **SLO ID** | `slo-availability-per-usecase` |
| **Category** | `availability` |
| **Severity** | `medium` |
| **Target** | `>= 99.00%` (`ratio`) |
| **Measurement Window** | `7d` |
| **Error Budget** | 1.0% (~100.8 min / 7 days per use case) |
| **Alert Trigger** | `SLO_Availability_Per_UseCase_Violated` (`10.0x` burn rate) |
| **Recording Rule** | `product_value:availability_per_usecase:ratio:5m` |

---

## 1. Description & Symptoms

Request success rate segmented by product value use case (comparison, calculation, prioritization, risk_assessment).

- Alert `SLO_Availability_Per_UseCase_Violated` is firing in AlertManager / Grafana (`slo-overview` & `slo-availability`).
- Prometheus gauge `product_value_slo_compliance{slo_id="slo-availability-per-usecase"}` transitions to `0`.
- Remaining budget gauge `product_value_slo_error_budget_remaining{slo_id="slo-availability-per-usecase"}` declines toward the warning (`50%`) or deploy-freeze (`10%`) threshold.

## 2. Impact

- **User Impact**: Callers relying on the AI-Native Product Value System experience degraded `availability` outside the committed `>= 99.00%` envelope.
- **Business Impact**: Localized workflow regression impairs a specific product decision stage while overall traffic stays green.

## 3. Common Root Causes

- Prompt template change or strict JSON output parser failure impacting one analytical workflow.
- Malformed input schema arriving from a specific caller or webhook integration (Jira/GitHub/Slack).
- Cedar authorization rule denying a tool required by the degraded `use_case`.

## 4. Diagnosis Steps

### Step 1 — Inspect the Live Recording Rule Value

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value:availability_per_usecase:ratio:5m' | jq '.data.result'
```

### Step 2 — Run Primary Breakdown Query

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=sum by (use_case, status) (rate(product_value_request_total[5m]))' | jq '.data.result'
```

### Step 3 — Cross-Check Correlated Signal & Error Budget

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value:availability_per_adapter:ratio:5m' | jq '.data.result'

curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value_slo_error_budget_remaining{slo_id="slo-availability-per-usecase"}' | jq '.data.result'
```

### Step 4 — Inspect Structured Application Logs

```bash
# AWS ECS Fargate (CloudWatch Logs)
aws logs tail /ecs/prod-product-value-system --since 15m --filter-pattern '(?i)(comparison|calculation|prioritization|risk_assessment).*error'

# AWS EKS / Kubernetes
kubectl logs -n product-value-system -l app.kubernetes.io/name=product-value-system --tail=100 --since=15m \
  | grep -E '(?i)(comparison|calculation|prioritization|risk_assessment).*error'
```

## 5. Mitigation Steps

### Quick Fixes (Restore SLO First)

1. Identify the failing `use_case` label and inspect recent commits touching `prompts/`, `schemas/`, or `policies/`.
2. Run the targeted unit/eval subset locally and roll back the offending prompt or service revision.

### Long-Term Prevention

1. Add the triggering edge case to `tests/fixtures/golden_datasets/product_value_v1.jsonl` (W2-01).
2. Enforce strict API request validation before dispatching LLM calls.

## 6. Escalation Path

1. **L1 — On-Call SRE (`0–5 min`)**: Acknowledge page, verify alert scope in Grafana (`/d/slo-availability`), inspect recent deploys.
2. **L2 — Backend / Platform Team Lead (`15 min`)**: Escalate if mitigation has not reversed burn rate below `1.0x`.
3. **L3 — Incident Commander / Vendor Support (`30 min`)**: Declare SEV-1 for sustained critical breach; freeze non-critical releases if remaining budget drops below `10%`.

## 7. Post-Incident Checklist

- [ ] Confirm `product_value_slo_compliance{slo_id="slo-availability-per-usecase"} == 1` for at least 15 minutes and alert transitions to `resolved`.
- [ ] Record consumed error budget in the weekly SRE reliability review.
- [ ] Complete blameless postmortem using [Postmortem Template](../operations/postmortem-template.md) for `critical`/`high` events.
- [ ] Update this runbook and add regression tests covering the root cause.

## 8. Related Links

- [Incident: Agent Success Drop](./incident-agent-success-drop.md)
- [Incident: High Error Rate](./incident-high-error-rate.md)
- [Golden Dataset Guide](../testing/golden-dataset-guide.md)
- [SLO Monitoring Guide](../monitoring/slo-guide.md)
- [Error Budget Policy](../monitoring/error-budget.md)
- [On-Call Quick Reference](./oncall-quick-reference.md)
