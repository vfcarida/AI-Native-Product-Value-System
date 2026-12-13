#!/usr/bin/env bash
set -euo pipefail

# apply-security-profiles.sh — Install Seccomp + AppArmor profiles and deploy Falco rules (W7-02)
# Usage: bash deploy/helm/product-value-system/scripts/apply-security-profiles.sh [--namespace product-value-system]

NAMESPACE="product-value-system"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CHART_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
SECCOMP_DEST="/var/lib/kubelet/seccomp/profiles"
APPARMOR_DEST="/etc/apparmor.d/ai-agent-strict"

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

echo "[W7-02] Applying seccomp profile to ${SECCOMP_DEST}/ai-agent-strict.json..."
if [[ -w "/var/lib/kubelet" ]] || command -v sudo >/dev/null 2>&1; then
  sudo mkdir -p "${SECCOMP_DEST}"
  python3 - "${CHART_DIR}/templates/seccomp-profile-configmap.yaml" "${SECCOMP_DEST}/ai-agent-strict.json" <<'PY'
import pathlib, re, sys
raw = pathlib.Path(sys.argv[1]).read_text(encoding="utf-8")
m = re.search(r"ai-agent-strict\.json:\s*\|\n(.*?)(?:\n\{\{- end \}\}|\Z)", raw, re.S)
if not m:
    raise SystemExit("Failed to extract ai-agent-strict.json from ConfigMap template")
lines = [line[4:] if line.startswith("    ") else line for line in m.group(1).splitlines()]
pathlib.Path(sys.argv[2]).write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
PY
  echo "  Installed seccomp profile."
fi

if command -v apparmor_parser >/dev/null 2>&1; then
  echo "[W7-02] Loading AppArmor profile ai-agent-strict..."
  python3 - "${CHART_DIR}/templates/apparmor-profile-configmap.yaml" "/tmp/ai-agent-strict.apparmor" <<'PY'
import pathlib, re, sys
raw = pathlib.Path(sys.argv[1]).read_text(encoding="utf-8")
m = re.search(r"ai-agent-strict:\s*\|\n(.*?)(?:\n\{\{- end \}\}|\Z)", raw, re.S)
if not m:
    raise SystemExit("Failed to extract ai-agent-strict profile")
lines = [line[4:] if line.startswith("    ") else line for line in m.group(1).splitlines()]
pathlib.Path(sys.argv[2]).write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
PY
  sudo install -m 0644 /tmp/ai-agent-strict.apparmor "${APPARMOR_DEST}"
  sudo apparmor_parser -r -W "${APPARMOR_DEST}"
  rm -f /tmp/ai-agent-strict.apparmor
  echo "  Loaded AppArmor profile."
else
  echo "[W7-02] apparmor_parser not present on this host (skipping local AppArmor load)."
fi

if command -v kubectl >/dev/null 2>&1; then
  echo "[W7-02] Applying Falco ConfigMaps and DaemonSet in namespace 'security'..."
  kubectl create namespace security --dry-run=client -o yaml | kubectl apply -f -
  kubectl create configmap falco-config \
    --from-file=falco.yaml="${CHART_DIR}/falco/falco-config.yaml" \
    -n security --dry-run=client -o yaml | kubectl apply -f -
  kubectl create configmap falco-ai-rules \
    --from-file=falco-rules-ai-agent.yaml="${CHART_DIR}/falco/falco-rules-ai-agent.yaml" \
    -n security --dry-run=client -o yaml | kubectl apply -f -
  kubectl apply -f "${CHART_DIR}/falco/falco-daemonset.yaml"
  echo "[W7-02] Security profiles and Falco monitoring applied (namespace=${NAMESPACE})."
fi
