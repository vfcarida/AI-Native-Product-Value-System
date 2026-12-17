# Runbook 17: Canary Deployment & Rollback Failures

| Field | Value |
| :--- | :--- |
| **Category** | Progressive Delivery (Istio / Flagger) |
| **Severity** | P0 / SEV-1 (Failed Auto-Rollback), P2 (Clean Auto-Rollback) |
| **Error Codes** | `PVS-DLV-003` |
| **CLI Filter** | `pvs-diagnose --category=config --verbose` |

## Symptoms

- Flagger Canary status shows `Failed`, `Progressing` stuck at 5%/25%/50%, or traffic fails to drain back to 0% on rollback
- Istio `VirtualService` still routes percentage weight to unhealthy canary pods
- Canary analysis fails Prometheus SLO metric check (`request-success-rate`, `request-duration`, or quality score)

## Impact

- Either a bad release continues serving a fraction of production traffic, or valid releases are blocked from promoting cleanly.

## Quick Diagnosis

```bash
# Inspect Flagger Canary events and Istio VirtualService weights
kubectl describe canary product-value-system -n pvs
kubectl get virtualservice -n pvs -o yaml

# Validate deployment manifests & progressive delivery tests locally
pytest tests/deployment/ -q
```

## Common Root Causes & Remediation

### Cause 1: Canary Failed Quality Gate and Needs Verification of 0% Weight
Confirm Flagger restored 100% traffic to `product-value-system-primary`. If stuck, force manual rollback:

```bash
# Force immediate rollback to primary and scale down bad canary
kubectl patch virtualservice product-value-system -n pvs --type=merge \
  -p '{"spec":{"http":[{"route":[{"destination":{"host":"product-value-system-primary"},"weight":100},{"destination":{"host":"product-value-system-canary"},"weight":0}]}]}}'
kubectl rollout undo deployment/product-value-system-primary -n pvs
```

### Cause 2: Prometheus Metric Template Query Returning Empty Data
Low traffic in staging or mismatched label selectors cause Flagger's Prometheus queries to return `no values found`. Verify `MetricTemplate` PromQL expressions and send synthetic load during canary analysis.

### Cause 3: Pod Readiness Probe Failing on New Release
Inspect `kubectl logs -n pvs -l app=product-value-system-canary --tail=100` and run `pvs-diagnose --category=all --json` inside the container image in CI before retrying promotion.

## Verification & Prevention

- Review [Progressive Delivery Guide](../../deployment/progressive-delivery-guide.md) and [Rollback Playbook](../../deployment/rollback-playbook.md).
- Test automated rollback behavior during quarterly Chaos GameDays.

## Escalation

If Istio control plane (`istiod`) fails to push Envoy route updates during a SEV-1 rollback, page Platform Mesh / SRE On-Call immediately.

Back to [Troubleshooting Hub](../index.md) · [Quick Reference](../quick_reference.md).
