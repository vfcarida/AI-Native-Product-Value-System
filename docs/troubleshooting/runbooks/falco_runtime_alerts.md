# Runbook 15: Falco Runtime Security Alerts

| Field | Value |
| :--- | :--- |
| **Category** | Security / Runtime Threat Detection |
| **Severity** | P0 / SEV-1 (Critical Security Event) |
| **Error Codes** | `PVS-SEC-010` |
| **CLI Filter** | `pvs-diagnose --category=performance --verbose` |

## Symptoms

- Falco emits a CRITICAL or HIGH alert (e.g., interactive shell spawned in AI container, `/etc/shadow` or Kubernetes service-account token read, `ptrace`/container-escape syscall, or connection to AWS IMDS `169.254.169.254`)
- `TelemetrySnapshot.falco_alert_count > 0` flagged by `RootCauseAnalyzer`
- `FalcoRuleLatencyCheck` detects missing or degraded Falco ruleset

## Impact

- Potential active container compromise, prompt-injection-driven RCE, or credential exfiltration attempt.

## Quick Diagnosis

```bash
# Inspect local Falco ruleset health and latency
pvs-diagnose --category=performance --verbose

# Query recent Falco alerts in EKS
kubectl logs -n falco -l app.kubernetes.io/name=falco --since=15m | grep -i "pvs\|critical\|error"
```

## Common Root Causes & Remediation

### Cause 1: Confirmed Malicious Activity / Breakout Attempt
Execute containment immediately — **do not delete the pod before isolating it and capturing logs**:

```bash
# 1. Quarantine pod network traffic
kubectl label pod <pod-name> -n pvs quarantine=true --overwrite

# 2. Preserve forensic artifacts
kubectl logs <pod-name> -n pvs --all-containers > /tmp/falco-forensic.log
kubectl describe pod <pod-name> -n pvs > /tmp/falco-pod.txt

# 3. Terminate pod and rotate any credentials accessible to that ServiceAccount
kubectl delete pod <pod-name> -n pvs --grace-period=0 --force
```

### Cause 2: Authorized `kubectl exec` Debugging Triggered Shell Alert
Verify against change-management / break-glass ticket records. Prefer `pvs-diagnose` and read-only telemetry over interactive shells in production containers.

### Cause 3: Falco Ruleset Missing or Out of Sync
Validate custom Falco YAML rules via `pytest tests/security/test_zero_trust_sandbox.py -k falco -q` and redeploy the ConfigMap.

## Verification & Prevention

- Correlate Falco alerts with [Incident Response Runbook](../../security/incident-response-runbook.md) and [Emergency Procedures](../emergency_procedures.md).
- Keep `automountServiceAccountToken: false` on pods that do not require Kubernetes API access.

## Escalation

All unapproved production Falco CRITICAL alerts are automatic **SEV-1 Security Incidents** — page SOC and Security Incident Commander immediately.

Back to [Troubleshooting Hub](../index.md) · [Quick Reference](../quick_reference.md).
