# Emergency Incident Procedures (SEV-1 / P0)

Use this playbook when production availability, data security, or customer safety is actively impacted. **Contain blast radius first, collect forensic evidence second, root-cause third.**

## 1. Severity Classification & Response SLAs

| Severity | Definition | Acknowledge | Containment Target |
| :---: | :--- | :---: | :---: |
| **SEV-1 / P0** | Full outage, active secret leak, Falco container breakout alert, or uncompensated financial/data corruption | `< 5 min` | `< 15 min` |
| **SEV-2 / P1** | Partial provider outage, SLO fast-burn (> 6x), canary degradation, or elevated 429/5xx rate | `< 15 min` | `< 30 min` |
| **SEV-3 / P2** | Single non-critical check warning, cache hit degradation, or non-blocking telemetry delay | `< 4 hours` | Next business day |

## 2. Immediate Containment Actions

### A. Trigger Feature Flag Emergency Kill Switch (< 30s)
Disable a risky model, prompt template, or cognitive pattern without redeploying code:
```bash
# Disable feature flag via FlagService REST API (replace host/token/key)
curl -X PATCH "https://flags.internal/api/v1/flags/<flag-key>" \
  -H "Authorization: Bearer ${PVS_ADMIN_TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{"enabled": false, "reason": "SEV-1 emergency kill switch"}'
```
See [Feature Flag Sync Runbook](runbooks/feature_flag_sync_issues.md).

### B. Abort Canary & Restore 100% Primary Traffic (< 2 min)
```bash
# Inspect Flagger Canary state
kubectl describe canary product-value-system -n pvs

# Force immediate rollback to last known good Deployment revision
kubectl rollout undo deployment/product-value-system-primary -n pvs
kubectl rollout status deployment/product-value-system-primary -n pvs --timeout=120s
```
See [Canary Rollback Failures Runbook](runbooks/canary_rollback_failures.md).

### C. Quarantine Compromised Pod (Falco / Sandbox Alert)
Do **not** delete the pod immediately if forensic memory/logs are needed — isolate network traffic first:
```bash
# 1. Apply deny-all quarantine label
kubectl label pod <pod-name> -n pvs quarantine=true --overwrite

# 2. Capture logs and pod specification for security forensics
kubectl logs <pod-name> -n pvs --all-containers > /tmp/forensic-pod.log
kubectl describe pod <pod-name> -n pvs > /tmp/forensic-describe.txt

# 3. Terminate pod after evidence preservation
kubectl delete pod <pod-name> -n pvs --grace-period=0 --force
```
See [Falco Runtime Alerts Runbook](runbooks/falco_runtime_alerts.md) and [gVisor Sandbox Runbook](runbooks/gvisor_sandbox_failures.md).

### D. Active Credential / Secret Exposure
1. **Revoke** the exposed credential immediately in the provider console (Anthropic, OpenAI, AWS IAM, Vault).
2. **Rotate** secret in AWS Secrets Manager / External Secrets Operator and restart affected pods.
3. **Audit** access logs for unauthorized usage during the exposure window.
4. **Verify** with `pvs-diagnose --category=adapter --category=config`.

See [Secret Detection Alerts Runbook](runbooks/secret_detection_alerts.md).

### E. Distributed Saga Partial Rollback Freeze
1. Pause automated retry workers for the affected `saga_id`.
2. Dump Saga checkpoint state and dead-letter entries before manual replay.
3. Execute idempotent compensation handlers in reverse step order.

See [Saga Compensation Failures Runbook](runbooks/saga_compensation_failures.md).

## 3. Capture Snapshot Before Remediation

Always preserve a timestamped JSON diagnostic snapshot for the post-mortem:
```bash
pvs-diagnose --category=all --json > "incident-$(date -u +%Y%m%dT%H%M%SZ).json"
```

## 4. Escalation & Post-Incident Checklist

1. **Incident Commander (IC)**: Owns timeline, stakeholder updates every 15 min, and rollback approval.
2. **Security On-Call**: Mandatory for any `PVS-SEC-*`, Falco, gVisor, or credential incident.
3. **Blameless Post-Mortem**: Within 48 hours, document timeline, root cause, diagnostic gaps, and add a regression check to `src/product_value_system/diagnostics/health_checks/`.

Back to [Troubleshooting Hub](index.md) · [Quick Reference](quick_reference.md).
