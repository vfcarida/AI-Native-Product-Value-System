# Runbook: Availability per LLM Adapter SLO Violation

| Field | Value |
| --- | --- |
| **SLO ID** | `slo-availability-per-adapter` |
| **Category** | `availability` |
| **Severity** | `high` |
| **Target** | `>= 99.50%` (`ratio`) |
| **Measurement Window** | `7d` |
| **Error Budget** | 0.5% (~50.4 min / 7 days per adapter) |
| **Alert Trigger** | `SLO_Availability_Per_Adapter_Violated` (`5.0x` burn rate) |
| **Recording Rule** | `product_value:availability_per_adapter:ratio:5m` |

---

## 1. Description & Symptoms

Independent request success rate per configured LLM adapter (bedrock, openai, anthropic, gemini, azure_openai, ollama).

- Alert `SLO_Availability_Per_Adapter_Violated` is firing in AlertManager / Grafana (`slo-overview` & `slo-availability`).
- Prometheus gauge `product_value_slo_compliance{slo_id="slo-availability-per-adapter"}` transitions to `0`.
- Remaining budget gauge `product_value_slo_error_budget_remaining{slo_id="slo-availability-per-adapter"}` declines toward the warning (`50%`) or deploy-freeze (`10%`) threshold.

## 2. Impact

- **User Impact**: Callers relying on the AI-Native Product Value System experience degraded `availability` outside the committed `>= 99.50%` envelope.
- **Business Impact**: Degraded adapter increases fallback latency, concentrates TPM load, and raises per-outcome cost.

## 3. Common Root Causes

- Vendor regional incident, TPM/RPM quota exhaustion, or deprecated model identifier.
- Expired or rotated API key / IAM Bedrock model entitlement regression.
- Upstream wire-contract drift (unexpected response shape).

## 4. Diagnosis Steps

### Step 1 — Inspect the Live Recording Rule Value

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value:availability_per_adapter:ratio:5m' | jq '.data.result'
```

### Step 2 — Run Primary Breakdown Query

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=sum by (adapter, status) (rate(llm_request_total[5m]))' | jq '.data.result'
```

### Step 3 — Cross-Check Correlated Signal & Error Budget

```bash
curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=sum by (adapter, error_type) (rate(llm_error_total[5m]))' | jq '.data.result'

curl -fsSG 'http://localhost:9090/api/v1/query' \
  --data-urlencode 'query=product_value_slo_error_budget_remaining{slo_id="slo-availability-per-adapter"}' | jq '.data.result'
```

### Step 4 — Inspect Structured Application Logs

```bash
# AWS ECS Fargate (CloudWatch Logs)
aws logs tail /ecs/prod-product-value-system --since 15m --filter-pattern '(?i)(RateLimitError|ThrottlingException|ModelError|NetworkError|401|429)'

# AWS EKS / Kubernetes
kubectl logs -n product-value-system -l app.kubernetes.io/name=product-value-system --tail=100 --since=15m \
  | grep -E '(?i)(RateLimitError|ThrottlingException|ModelError|NetworkError|401|429)'
```

## 5. Mitigation Steps

### Quick Fixes (Restore SLO First)

1. Inspect the offending `adapter` label from the alert payload and check the corresponding vendor status page.
2. Deprioritize or exclude the failing adapter via routing config (`config/routing_multiprovider.yaml`) so `PVS_MODEL_PROVIDER=auto` avoids it.
3. Trigger `.github/workflows/contract-tests.yml` with `run_live=true` for the affected adapter to confirm schema parity.

### Long-Term Prevention

1. Request higher TPM quota headroom or provisioned throughput on AWS Bedrock.
2. Rotate provider keys using dual-stage secret validation before cutover.

## 6. Escalation Path

1. **L1 — On-Call SRE (`0–5 min`)**: Acknowledge page, verify alert scope in Grafana (`/d/slo-availability`), inspect recent deploys.
2. **L2 — Backend / Platform Team Lead (`15 min`)**: Escalate if mitigation has not reversed burn rate below `1.0x`.
3. **L3 — Incident Commander / Vendor Support (`30 min`)**: Declare SEV-1 for sustained critical breach; freeze non-critical releases if remaining budget drops below `10%`.

## 7. Post-Incident Checklist

- [ ] Confirm `product_value_slo_compliance{slo_id="slo-availability-per-adapter"} == 1` for at least 15 minutes and alert transitions to `resolved`.
- [ ] Record consumed error budget in the weekly SRE reliability review.
- [ ] Complete blameless postmortem using [Postmortem Template](../operations/postmortem-template.md) for `critical`/`high` events.
- [ ] Update this runbook and add regression tests covering the root cause.

## 8. Related Links

- [Incident: LLM Provider Outage](./incident-llm-provider-outage.md)
- [Incident: LLM Rate Limit](./incident-llm-rate-limit.md)
- [Pact v3 Contract Testing Guide](../testing/contract-testing-guide.md)
- [SLO Monitoring Guide](../monitoring/slo-guide.md)
- [Error Budget Policy](../monitoring/error-budget.md)
- [On-Call Quick Reference](./oncall-quick-reference.md)
