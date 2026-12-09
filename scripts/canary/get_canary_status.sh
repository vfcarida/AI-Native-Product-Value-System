#!/usr/bin/env bash
# Display current Flagger canary phase, traffic split, failed checks, events, and pods (W3-02).
# Usage: ./scripts/canary/get_canary_status.sh [namespace] [canary-name]

set -euo pipefail

NAMESPACE="${1:-production}"
CANARY_NAME="${2:-product-value-system}"

echo "Canary Status — ${CANARY_NAME} (namespace: ${NAMESPACE})"
echo "================================================================"

PHASE="$(kubectl get canary "${CANARY_NAME}" -n "${NAMESPACE}" -o jsonpath='{.status.phase}')"
CANARY_WEIGHT="$(kubectl get canary "${CANARY_NAME}" -n "${NAMESPACE}" -o jsonpath='{.status.canaryWeight}')"
FAILED_CHECKS="$(kubectl get canary "${CANARY_NAME}" -n "${NAMESPACE}" -o jsonpath='{.status.failedChecks}')"
ITERATIONS="$(kubectl get canary "${CANARY_NAME}" -n "${NAMESPACE}" -o jsonpath='{.status.iterations}')"
CANARY_NUM="${CANARY_WEIGHT:-0}"

echo "Phase         : ${PHASE:-Unknown}"
echo "Primary Weight: $((100 - CANARY_NUM))%"
echo "Canary Weight : ${CANARY_NUM}%"
echo "Failed Checks : ${FAILED_CHECKS:-0}"
echo "Iterations    : ${ITERATIONS:-0}"

echo ""
echo "Conditions:"
kubectl get canary "${CANARY_NAME}" -n "${NAMESPACE}" -o jsonpath='{.status.conditions}' | jq .

echo ""
echo "Recent Flagger Events:"
kubectl get events -n "${NAMESPACE}" \
  --field-selector "involvedObject.name=${CANARY_NAME}" \
  --sort-by='.lastTimestamp' | tail -n 10

echo ""
echo "Pods:"
kubectl get pods -n "${NAMESPACE}" -l "app.kubernetes.io/name=${CANARY_NAME}" -o wide
