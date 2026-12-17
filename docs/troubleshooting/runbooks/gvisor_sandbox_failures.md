# Runbook 14: gVisor, Seccomp & AppArmor Sandbox Failures

| Field | Value |
| :--- | :--- |
| **Category** | Security / Zero-Trust Sandbox |
| **Severity** | P0 / SEV-1 (Isolation Weakened), P1 (Pod Failed to Schedule) |
| **Error Codes** | `PVS-SEC-009`, `PVS-NET-005`, `PVS-CFG-006` |
| **CLI Filter** | `pvs-diagnose --category=integration --verbose` |

## Symptoms

- Kubernetes pod stuck in `Pending` or `CreateContainerError` with `RuntimeClass "gvisor" not found`
- Container process killed with `SIGSYS` (Seccomp syscall denied) or `EACCES` (AppArmor/readOnlyRootFilesystem)
- `ZeroTrustSandboxAuditCheck` or `HelmSecurityValuesCheck` flags missing isolation hardening
- Outbound request blocked by `NetworkFilter` (e.g., IMDS `169.254.169.254`)

## Impact

- AI workloads cannot schedule on hardened nodes, or — if downgraded to `runc` — lose kernel-level container-breakout protection (SEC-009).

## Quick Diagnosis

```bash
# Audit Zero-Trust sandbox posture and Helm security configuration
pvs-diagnose --category=integration --verbose
pvs-diagnose --category=config --verbose

# Run Zero-Trust sandbox & breakout defense test suite
pytest tests/security/test_zero_trust_sandbox.py -q
```

## Common Root Causes & Remediation

### Cause 1: Missing gVisor `RuntimeClass` on Cluster Nodes (`PVS-SEC-009`)
```bash
# Verify gVisor RuntimeClass and DaemonSet installation
kubectl get runtimeclass gvisor
kubectl get pods -n kube-system -l app=gvisor-installer
```
Install/reconcile the `gvisor` RuntimeClass manifest from `deploy/k8s/security/` before scheduling AI pods. **Never silently fall back to privileged `runc` in production.**

### Cause 2: Read-Only Root Filesystem Write Attempt (`EACCES`)
AI libraries writing caches or temporary files to `/` or `/root` fail when `readOnlyRootFilesystem: true`. Mount writable `emptyDir` volumes at `/tmp` and point `TMPDIR` / cache env vars there.

### Cause 3: Seccomp Profile Denied Required Syscall (`SIGSYS`)
Inspect `dmesg` / audit logs to identify the exact syscall number, confirm it is safe (never allow `ptrace`, `mount`, `bpf`, `kexec_load`, `init_module`), update the versioned Seccomp profile, and re-run `pytest tests/security/test_zero_trust_sandbox.py`.

## Verification & Prevention

- Review [Zero-Trust Sandbox Architecture](../../security/zero-trust-sandbox-architecture.md) and [gVisor Operations](../../security/gvisor-operations.md).
- Gate every Helm chart change with `ZeroTrustSandboxAuditCheck`.

## Escalation

If isolation degradation is suspected on a live cluster, quarantine affected workloads per [Emergency Procedures](../emergency_procedures.md) and page Platform Security.

Back to [Troubleshooting Hub](../index.md) · [Quick Reference](../quick_reference.md).
