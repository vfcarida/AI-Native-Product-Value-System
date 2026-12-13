#!/usr/bin/env bash
set -euo pipefail

# install-gvisor.sh — Install and configure gVisor (runsc) on Linux Kubernetes worker nodes (W7-02)
# Usage: sudo bash deploy/helm/product-value-system/scripts/install-gvisor.sh [--platform ptrace|kvm]

GVISOR_PLATFORM="ptrace"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --platform)
      GVISOR_PLATFORM="${2:?Missing platform value (ptrace or kvm)}"
      shift 2
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

if [[ "${GVISOR_PLATFORM}" != "ptrace" && "${GVISOR_PLATFORM}" != "kvm" ]]; then
  echo "Invalid gVisor platform '${GVISOR_PLATFORM}': expected 'ptrace' or 'kvm'" >&2
  exit 1
fi

echo "[W7-02] Installing gVisor (runsc) runtime with platform=${GVISOR_PLATFORM}..."

if [[ ! -f /etc/os-release ]]; then
  echo "Cannot detect Linux OS (/etc/os-release missing)." >&2
  exit 1
fi

# shellcheck disable=SC1091
source /etc/os-release
OS_ID="${ID:-unknown}"
ARCH="$(uname -m)"

case "${OS_ID}" in
  ubuntu|debian)
    echo "Installing gVisor via APT repository on ${OS_ID}..."
    curl -fsSL https://gvisor.dev/archive.key | sudo gpg --dearmor -o /usr/share/keyrings/gvisor-archive-keyring.gpg
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/gvisor-archive-keyring.gpg] https://storage.googleapis.com/gvisor/releases release main" \
      | sudo tee /etc/apt/sources.list.d/gvisor.list > /dev/null
    sudo apt-get update
    sudo apt-get install -y runsc
    ;;
  rhel|centos|fedora|amzn)
    echo "Installing gVisor binaries on ${OS_ID} (${ARCH})..."
    BASE_URL="https://storage.googleapis.com/gvisor/releases/release/latest/${ARCH}"
    TMP_DIR="$(mktemp -d)"
    trap 'rm -rf "${TMP_DIR}"' EXIT
    curl -fsSL "${BASE_URL}/runsc" -o "${TMP_DIR}/runsc"
    curl -fsSL "${BASE_URL}/runsc.sha512" -o "${TMP_DIR}/runsc.sha512"
    curl -fsSL "${BASE_URL}/containerd-shim-runsc-v1" -o "${TMP_DIR}/containerd-shim-runsc-v1"
    curl -fsSL "${BASE_URL}/containerd-shim-runsc-v1.sha512" -o "${TMP_DIR}/containerd-shim-runsc-v1.sha512"
    (cd "${TMP_DIR}" && sha512sum -c runsc.sha512 -c containerd-shim-runsc-v1.sha512)
    sudo install -m 0755 "${TMP_DIR}/runsc" /usr/local/bin/runsc
    sudo install -m 0755 "${TMP_DIR}/containerd-shim-runsc-v1" /usr/local/bin/containerd-shim-runsc-v1
    ;;
  *)
    echo "Unsupported OS: ${OS_ID}" >&2
    exit 1
    ;;
esac

runsc --version

echo "[W7-02] Writing containerd runsc configuration..."
sudo mkdir -p /etc/containerd /var/log/runsc

cat <<EOF | sudo tee /etc/containerd/runsc.toml > /dev/null
[runsc_config]
  platform = "${GVISOR_PLATFORM}"
  network = "sandbox"
  file-access = "exclusive"
  overlay = "true"
  debug = false
  debug-log = "/var/log/runsc/"
  strace = false
  log-packets = false
EOF

if ! grep -q 'runtimes.runsc' /etc/containerd/config.toml 2>/dev/null; then
  cat <<'EOF' | sudo tee -a /etc/containerd/config.toml > /dev/null

[plugins."io.containerd.grpc.v1.cri".containerd.runtimes.runsc]
  runtime_type = "io.containerd.runsc.v1"

[plugins."io.containerd.grpc.v1.cri".containerd.runtimes.runsc.options]
  TypeUrl = "io.containerd.runsc.v1.options"
  ConfigPath = "/etc/containerd/runsc.toml"
EOF
fi

sudo systemctl restart containerd
echo "[W7-02] gVisor installation complete."
echo "Next steps:"
echo "  1. kubectl label node <node-name> gvisor-enabled=true"
echo "  2. kubectl taint node <node-name> gvisor-workload=true:NoSchedule"
echo "  3. helm upgrade --install pvs deploy/helm/product-value-system -f deploy/helm/product-value-system/values-security-enhanced.yaml"
