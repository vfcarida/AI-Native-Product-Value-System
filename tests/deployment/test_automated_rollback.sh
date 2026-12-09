#!/usr/bin/env bash
# Opt-in E2E canary rollback test against a live Istio + Flagger cluster (W3-02).
# Usage: bash tests/deployment/test_automated_rollback.sh [namespace] [canary-name]

set -euo pipefail

NAMESPACE="${1:-staging}"
CANARY_NAME="${2:-product-value-system}"
CANARY_IMAGE_TAG="${CANARY_IMAGE_TAG:-canary-test}"
TIMEOUT_SECONDS="${ROLLBACK_TIMEOUT_SECONDS:-300}"

echo "Deploying canary candidate (${CANARY_IMAGE_TAG}) in namespace '${NAMESPACE}'..."
helm upgrade "${CANARY_NAME}" deploy/helm/product-value-system \
  --namespace "${NAMESPACE}" \
  --reuse-values \
  --set "image.tag=${CANARY_IMAGE_TAG}" \
  --set "canary.enabled=true"

echo "Waiting for Flagger canary weight >= 5%..."
for _ in $(seq 1 20); do
  WEIGHT="$(kubectl get canary "${CANARY_NAME}" -n "${NAMESPACE}" -o jsonpath='{.status.canaryWeight}')"
  if [ "${WEIGHT:-0}" -ge 5 ]; then
    echo "Canary receiving ${WEIGHT}% traffic."
    break
  fi
  sleep 15
done

echo "Injecting temporary Istio HTTP 503 aborts against canary service..."
bash scripts/canary/simulate_slo_breach.sh "${NAMESPACE}" 120 50 "${CANARY_NAME}" &
FAULT_PID=$!
trap 'kill "${FAULT_PID}" 2>/dev/null || true' EXIT

START_TS="$(date +%s)"
while true; do
  ELAPSED="$(( $(date +%s) - START_TS ))"
  PHASE="$(kubectl get canary "${CANARY_NAME}" -n "${NAMESPACE}" -o jsonpath='{.status.phase}')"
  if [ "${PHASE}" = "Failed" ]; then
    echo "Automated rollback triggered in ${ELAPSED}s (phase=Failed)."
    break
  fi
  if [ "${ELAPSED}" -gt "${TIMEOUT_SECONDS}" ]; then
    echo "ERROR: Rollback not observed within ${TIMEOUT_SECONDS}s (last phase=${PHASE})." >&2
    exit 1
  fi
  sleep 10
done

FINAL_WEIGHT="$(kubectl get canary "${CANARY_NAME}" -n "${NAMESPACE}" -o jsonpath='{.status.canaryWeight}')"
[ "${FINAL_WEIGHT:-0}" -eq 0 ] || { echo "ERROR: Expected canaryWeight=0, got ${FINAL_WEIGHT}" >&2; exit 1; }
echo "PASS: Automated rollback returned 100% traffic to primary."
