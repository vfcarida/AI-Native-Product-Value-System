#!/usr/bin/env bash
set -euo pipefail

# test-sandbox-isolation.sh — Live Kubernetes gVisor zero-trust isolation smoke check (W7-02)
# Usage: bash deploy/helm/product-value-system/scripts/test-sandbox-isolation.sh [--namespace product-value-system]

NAMESPACE="product-value-system"
POD_NAME="pvs-gvisor-smoke-test"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --namespace)
      NAMESPACE="${2:?Missing namespace}"
      shift 2
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

cleanup() {
  kubectl delete pod "${POD_NAME}" -n "${NAMESPACE}" --ignore-not-found=true >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "[W7-02] Checking RuntimeClass 'gvisor'..."
kubectl get runtimeclass gvisor >/dev/null

echo "[W7-02] Launching hardened smoke pod '${POD_NAME}' under gVisor..."
kubectl run "${POD_NAME}" -n "${NAMESPACE}" \
  --image=alpine:3.20 \
  --restart=Never \
  --labels="app=product-value-agent,security.level=high" \
  --overrides='{
    "spec": {
      "runtimeClassName": "gvisor",
      "automountServiceAccountToken": false,
      "securityContext": {
        "runAsNonRoot": true,
        "runAsUser": 65534,
        "runAsGroup": 65534
      },
      "containers": [{
        "name": "probe",
        "image": "alpine:3.20",
        "command": ["sleep", "300"],
        "securityContext": {
          "allowPrivilegeEscalation": false,
          "readOnlyRootFilesystem": true,
          "capabilities": {"drop": ["ALL"]}
        }
      }]
    }
  }'

kubectl wait --for=condition=Ready "pod/${POD_NAME}" -n "${NAMESPACE}" --timeout=60s

assert_blocked() {
  local label="$1"
  local cmd="$2"
  if kubectl exec "${POD_NAME}" -n "${NAMESPACE}" -- sh -c "${cmd}" >/dev/null 2>&1; then
    echo "FAIL: ${label} was unexpectedly allowed!" >&2
    exit 1
  else
    echo "PASS: ${label} blocked"
  fi
}

assert_blocked "Host /etc/shadow read" "cat /etc/shadow"
assert_blocked "Device mount" "mount /dev/sda1 /mnt"
assert_blocked "Docker socket access" "ls /var/run/docker.sock"
assert_blocked "Read-only rootfs write" "touch /escape-test"
assert_blocked "Privilege escalation (su)" "su -"
assert_blocked "AWS IMDS metadata exfiltration" "wget -T 3 -qO- http://169.254.169.254/latest/meta-data/"

CAP_EFF="$(kubectl exec "${POD_NAME}" -n "${NAMESPACE}" -- sh -c 'grep CapEff /proc/self/status')"
echo "Capabilities check: ${CAP_EFF}"
echo "${CAP_EFF}" | grep -q "0000000000000000"

echo "[W7-02] All live gVisor sandbox isolation checks PASSED."
