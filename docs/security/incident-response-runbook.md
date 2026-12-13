# Zero-Trust Sandbox Incident Response Runbook (W7-02)

> **Alert Sources**: Falco (`security/falco-ai-sandbox` → Falcosidekick → Slack/PagerDuty), Prometheus `/metrics`, Kubernetes Audit Logs

---

## 1. Severity Classification & SLA

| Falco Rule | Priority | Severity | Initial Response SLA |
| :--- | :---: | :---: | :---: |
| `Container Escape Attempt` | `CRITICAL` | **SEV-1 (P0)** | `<= 5 minutes` |
| `Cgroup Release Agent Escape Attempt` | `CRITICAL` | **SEV-1 (P0)** | `<= 5 minutes` |
| `Privilege Escalation Attempt` | `CRITICAL` | **SEV-1 (P0)** | `<= 5 minutes` |
| `AWS IMDS Metadata Exfiltration Attempt` | `CRITICAL` | **SEV-1 (P0)** | `<= 5 minutes` |
| `Suspicious Filesystem Access` | `WARNING` | **SEV-2 (P1)** | `<= 15 minutes` |
| `Unexpected Network Connection` | `WARNING` | **SEV-2 (P1)** | `<= 15 minutes` |

---

## 2. Immediate Containment (First 5 Minutes)

1. **Isolate the Pod** (quarantine without deleting forensic state):
   ```bash
   kubectl label pod <pod-name> -n product-value-system security.pvs.io/quarantined=true app-
   ```
2. **Capture Forensic Evidence**:
   ```bash
   kubectl logs <pod-name> -n product-value-system --timestamps > incident-pod.log
   kubectl logs -n security -l app=falco --since=30m > incident-falco.log
   kubectl describe pod <pod-name> -n product-value-system > incident-describe.txt
   ```
3. **Verify Runtime Isolation Held**:
   - Confirm `spec.runtimeClassName == gvisor` on the affected pod.
   - Check host node `/var/log/runsc/` and `dmesg` for any unexpected kernel warnings.
4. **Revoke Credentials & Rotate Tokens**:
   - If `AWS IMDS Metadata Exfiltration Attempt` fired, audit IAM CloudTrail for the node role and rotate any active session tokens immediately.

---

## 3. Eradication & Recovery

1. Terminate quarantined pod (`kubectl delete pod <pod-name> -n product-value-system`).
2. Cordon and replace the host node if any kernel-level compromise is suspected (`kubectl cordon <node> && kubectl drain <node> --ignore-daemonsets`).
3. Re-run `ZeroTrustSandboxAuditor` and `test-sandbox-isolation.sh` before resuming traffic.
4. Complete a blameless postmortem documenting root cause, triggering prompt/tool payload, and new regression tests added to `tests/security/`.
