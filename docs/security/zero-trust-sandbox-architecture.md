# Zero-Trust Sandbox Architecture Guide (W7-02 / SEC-009)

> **Release**: `v4.26.0` · **Compliance Alignment**: CIS Kubernetes Benchmark v1.8, NIST SP 800-190, NSA/CISA Hardening Guidance, SOC 2 Type II, PCI DSS, GDPR

---

## 1. Defense-in-Depth Architecture

Untrusted AI agent workloads execute behind **six independent zero-trust isolation layers** so that compromising any single layer cannot escalate to the host kernel, cluster control plane, or adjacent tenants:

```mermaid
flowchart TB
    Gateway["API Gateway (mTLS STRICT)"] --> NetPol["Layer 1: Zero-Trust NetworkPolicy\nIngress: api-gateway:8080 only\nEgress: DNS 53, HTTPS 443 (IMDS/RFC1918 blocked), Prometheus 9090"]
    NetPol --> Pod["Layer 2: Hardened Pod & RBAC\nUID/GID 65534, readOnlyRootFilesystem, drop ALL caps\nautomountServiceAccountToken=false, host* = false"]
    Pod --> MAC["Layer 3: Seccomp + AppArmor + SELinux MCS\nSCMP_ACT_ERRNO deny-by-default (~100 syscalls allowed)\nAppArmor ai-agent-strict + SELinux s0:c123,c456"]
    MAC --> GVisor["Layer 4: gVisor User-Space Kernel (runsc)\nIntercepts syscalls before host Linux kernel\nMitigates CVE-2022-0492, CVE-2022-0847, runc escapes"]
    GVisor --> Falco["Layer 5: Falco Runtime Security (modern_ebpf)\n6 AI-specific rules: escape, priv-esc, IMDS, cgroup, fs, net"]
    Falco --> Verifier["Layer 6: Continuous Policy-as-Code Auditor\nproduct_value_system.sandbox.ZeroTrustSandboxAuditor"]
```

---

## 2. Artifact Inventory

| Layer | Artifact | Purpose |
| :--- | :--- | :--- |
| Helm Values | `deploy/helm/product-value-system/values-security-enhanced.yaml` | Enables `global.security.mode: zero-trust`, `runtime.class: gvisor`, hardened contexts, Falco, strict mTLS |
| gVisor Runtime | `deploy/helm/product-value-system/templates/gvisor-runtime-class.yaml` | `RuntimeClass` `gvisor` (`handler: runsc`, `150Mi`/`150m` overhead) + `gvisor-config` `runsc.toml` |
| Secure Workload | `deploy/helm/product-value-system/templates/deployment-secure.yaml` | Hardened `Deployment` scheduled onto `gvisor-enabled: "true"` nodes with memory-backed `/tmp` |
| Least-Privilege RBAC | `deploy/helm/product-value-system/templates/service-account-limited.yaml` | `ServiceAccount` (`automountServiceAccountToken: false`) + read-only ConfigMap `Role` |
| Syscall Filter | `deploy/helm/product-value-system/templates/seccomp-profile-configmap.yaml` | Deny-by-default `ai-agent-strict.json` (`SCMP_ACT_ERRNO`, 0 escape syscalls permitted) |
| MAC Policy | `deploy/helm/product-value-system/templates/apparmor-profile-configmap.yaml` | `ai-agent-strict` AppArmor profile denying `/etc/shadow`, `/var/run/docker.sock`, `/proc/self/mem`, `/sys/fs/cgroup/**` |
| Zero-Trust Network | `deploy/helm/product-value-system/templates/network-policy-zero-trust.yaml` | `NetworkPolicy` blocking IMDS `169.254.169.254/32` & RFC1918 + Istio `PeerAuthentication` (`STRICT`) |
| Runtime Detection | `deploy/helm/product-value-system/falco/{falco-rules-ai-agent,falco-config,falco-daemonset}.yaml` | 6 AI-specific Falco rules, `modern_ebpf` engine config, and hardened `DaemonSet` |
| Policy Auditor | `src/product_value_system/sandbox/zero_trust.py` | Python verifier validating Seccomp, AppArmor/SELinux, Falco rules, and complete Helm posture in CI |

---

## 3. Threat Coverage Matrix

| Threat / CVE | Primary Blocking Layer | Runtime Detection Layer |
| :--- | :--- | :--- |
| **CVE-2022-0492** (cgroup `release_agent` escape) | gVisor user-space kernel + `drop ALL` + AppArmor `/sys/fs/cgroup/** w` deny | Falco `Cgroup Release Agent Escape Attempt` (`CRITICAL`) |
| **CVE-2022-0847** (Dirty Pipe / `/proc/self/mem`) | gVisor user-space kernel + AppArmor `/proc/self/mem w` deny | Falco `Cgroup Release Agent Escape Attempt` (`CRITICAL`) |
| **CVE-2019-5736 / CVE-2021-30465** (`runc` escape) | Replaced `runc` with `runsc` (`RuntimeClass: gvisor`) + read-only rootfs | Falco `Container Escape Attempt` (`CRITICAL`) |
| **Docker/containerd socket hijack** | Host paths not mounted + AppArmor `/var/run/docker.sock` deny | Falco `Container Escape Attempt` (`CRITICAL`) |
| **Privilege escalation (`sudo`, `setcap`, `ptrace`)** | `allowPrivilegeEscalation: false`, `runAsUser: 65534`, Seccomp blocks `ptrace`/`setuid`/`capset` | Falco `Privilege Escalation Attempt` (`CRITICAL`) |
| **AWS IMDS credential theft (`169.254.169.254`)** | NetworkPolicy `except: [169.254.169.254/32]` + `NetworkFilter` | Falco `AWS IMDS Metadata Exfiltration Attempt` (`CRITICAL`) |
