# Zero-Trust Sandbox Security Testing Guide (W7-02)

---

## 1. Automated CI Policy & Simulation Suite (Offline, `$0`)

Run the four W7-02 security test suites locally or in CI without requiring a live Kubernetes cluster:

```bash
pytest tests/security/test_container_breakout.py \
       tests/security/test_privilege_escalation.py \
       tests/security/test_network_exfiltration.py \
       tests/security/test_gvisor_performance.py -v
```

### What Is Verified Offline
- **`test_container_breakout.py`**: Full `ZeroTrustSandboxAuditor` audit (rating `A`), Seccomp blocking all 20 dangerous kernel-escape syscalls, AppArmor denies on `/etc/shadow`, `/var/run/docker.sock`, `/proc/self/mem`, `/sys/fs/cgroup/**`, Falco `CRITICAL` rules firing on simulated CVE-2022-0492, CVE-2022-0847, `nsenter`, and Docker socket access, plus Bash script strict-mode checks.
- **`test_privilege_escalation.py`**: `capabilities.drop: [ALL]`, `add: []`, `allowPrivilegeEscalation: false`, UID/GID `65534`, `automountServiceAccountToken: false`, minimal RBAC (no `ClusterRole`, no `secrets`, no `pods/exec`), SELinux MCS label format, and Falco `CRITICAL` detection on `sudo`/`su`/`pkexec`/`setcap`/`chmod +s`.
- **`test_network_exfiltration.py`**: Zero-trust `NetworkPolicy` egress/ingress clauses, IMDS `169.254.169.254/32` & RFC1918 block, Istio `PeerAuthentication: STRICT`, `NetworkFilter` egress allowlist enforcement, and Falco egress anomaly rules.
- **`test_gvisor_performance.py`**: gVisor `podFixed` CPU/memory overhead ratios `< 20%`, Falco rule evaluation `< 1 ms` p95, and full chart audit `< 50 ms`.

---

## 2. Live Kubernetes Cluster Validation (Staging / Production)

When connected to a Kubernetes cluster with `gVisor` nodes installed:

```bash
# 1. Run shell smoke suite against live gVisor pod
bash deploy/helm/product-value-system/scripts/test-sandbox-isolation.sh --namespace product-value-system

# 2. Run opt-in live pytest integration checks
PVS_LIVE_K8S_GVISOR=true pytest -m integration_real \
  tests/security/test_container_breakout.py \
  tests/security/test_gvisor_performance.py -v
```

---

## 3. Adding New Syscalls Safely

1. Never switch `defaultAction` away from `SCMP_ACT_ERRNO`.
2. Add only the minimal required syscall to `deploy/helm/product-value-system/templates/seccomp-profile-configmap.yaml`.
3. Re-run `pytest tests/security/test_container_breakout.py` — `SeccompProfileValidator` automatically rejects any attempt to add syscalls in `DANGEROUS_SYSCALLS`.
