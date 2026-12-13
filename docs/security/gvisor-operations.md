# gVisor (`runsc`) Operations Guide (W7-02)

> **Scripts**: `deploy/helm/product-value-system/scripts/{install-gvisor.sh,apply-security-profiles.sh,test-sandbox-isolation.sh}`

---

## 1. Node Installation & Labeling

Run the idempotent node bootstrap script on dedicated AI sandbox worker nodes (Ubuntu/Debian or RHEL/Amazon Linux):

```bash
# Default ptrace platform (works on all cloud VMs without nested virtualization)
sudo bash deploy/helm/product-value-system/scripts/install-gvisor.sh --platform ptrace

# Bare-metal / nested-virtualization nodes (lower syscall latency)
sudo bash deploy/helm/product-value-system/scripts/install-gvisor.sh --platform kvm
```

Label and taint the gVisor-enabled node pool so only opted-in workloads schedule there:

```bash
kubectl label node <node-name> gvisor-enabled=true
kubectl taint node <node-name> gvisor-workload=true:NoSchedule
```

---

## 2. Applying Seccomp, AppArmor & Falco

```bash
# Install ai-agent-strict.json seccomp profile, load AppArmor profile, and deploy Falco DaemonSet
bash deploy/helm/product-value-system/scripts/apply-security-profiles.sh --namespace product-value-system

# Deploy Helm chart with zero-trust gVisor overlay
helm upgrade --install pvs deploy/helm/product-value-system \
  --namespace product-value-system --create-namespace \
  -f deploy/helm/product-value-system/values-security-enhanced.yaml
```

---

## 3. Platform Tuning & Performance Budgets

- **Allocated RuntimeClass Overhead (`podFixed`)**: `150Mi` memory (`7.3%` of `2Gi` limit) and `150m` CPU (`7.5%` of `2000m` limit) — safely below the `< 20%` overhead budget.
- **File Access Mode**: `file-access = "exclusive"` with `overlay = "true"` avoids cross-container filesystem lock contention while keeping rootfs read-only.
- **Debugging Safely**: Never enable `debug = true` or `strace = true` in production `runsc.toml` — both add substantial latency and log sensitive payloads.

---

## 4. Rollback Procedure

If an unexpected workload incompatibility occurs under gVisor:
1. Revert to the standard chart values (`helm upgrade pvs deploy/helm/product-value-system -f values-eks-production.yaml`) while preserving `NetworkPolicy` and `PodSecurityStandards: restricted`.
2. Inspect `kubectl describe pod <pod>` and Falco logs (`kubectl logs -n security -l app=falco`) to identify any missing seccomp syscall before re-enabling `values-security-enhanced.yaml`.
