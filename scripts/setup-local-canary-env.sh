#!/usr/bin/env bash
# Bootstrap a disposable local Kubernetes (kind) cluster with Istio, Flagger, and Prometheus (W3-02).
# Prerequisites: docker, kind, kubectl, helm, curl.
#
# Usage: ./scripts/setup-local-canary-env.sh [cluster-name]

set -euo pipefail

CLUSTER_NAME="${1:-pvs-canary-local}"
ISTIO_VERSION="${ISTIO_VERSION:-1.22.3}"
FLAGGER_REF="${FLAGGER_REF:-v1.37.0}"

for cmd in docker kind kubectl helm curl; do
  command -v "${cmd}" >/dev/null 2>&1 || { echo "ERROR: Missing required CLI '${cmd}'." >&2; exit 1; }
done

if ! kind get clusters | grep -qx "${CLUSTER_NAME}"; then
  echo "Creating kind cluster '${CLUSTER_NAME}'..."
  kind create cluster --name "${CLUSTER_NAME}" --wait 120s
fi

if ! command -v istioctl >/dev/null 2>&1; then
  TMP_DIR="$(mktemp -d)"
  trap 'rm -rf "${TMP_DIR}"' EXIT
  (cd "${TMP_DIR}" && curl -fsSL https://istio.io/downloadIstio | ISTIO_VERSION="${ISTIO_VERSION}" sh -)
  ISTIOCTL="${TMP_DIR}/istio-${ISTIO_VERSION}/bin/istioctl"
else
  ISTIOCTL="$(command -v istioctl)"
fi

echo "Installing Istio (${ISTIO_VERSION}, demo profile)..."
"${ISTIOCTL}" install --set profile=demo -y

echo "Installing Flagger (${FLAGGER_REF}) + Prometheus in istio-system..."
kubectl apply -k "github.com/fluxcd/flagger//kustomize/istio?ref=${FLAGGER_REF}"
kubectl apply -k "github.com/fluxcd/flagger//kustomize/prometheus?ref=${FLAGGER_REF}"
kubectl -n istio-system rollout status deployment/flagger --timeout=5m

kubectl create namespace production --dry-run=client -o yaml | kubectl apply -f -
kubectl label namespace production istio-injection=enabled --overwrite

echo "Local canary environment ready (cluster=${CLUSTER_NAME})."
echo "Prometheus address inside cluster: http://flagger-prometheus.istio-system:9090"
