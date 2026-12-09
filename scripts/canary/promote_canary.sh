#!/usr/bin/env bash
# Manually accelerate promotion of an active Flagger canary to 100% traffic (W3-02).
# Usage: ./scripts/canary/promote_canary.sh [namespace] [canary-name]

set -euo pipefail

NAMESPACE="${1:-production}"
CANARY_NAME="${2:-product-value-system}"

echo "Manually promoting canary '${CANARY_NAME}' in namespace '${NAMESPACE}' to 100%..."

CURRENT_PHASE="$(kubectl get canary "${CANARY_NAME}" -n "${NAMESPACE}" -o jsonpath='{.status.phase}')"
echo "Current phase: ${CURRENT_PHASE:-Unknown}"

if [ "${CURRENT_PHASE}" = "Succeeded" ] || [ "${CURRENT_PHASE}" = "Initialized" ]; then
  echo "Canary is already settled (${CURRENT_PHASE}); no active rollout to promote."
  exit 0
fi

# Capture original stepWeights so the operator can restore the gradual schedule afterward.
ORIG_WEIGHTS="$(kubectl get canary "${CANARY_NAME}" -n "${NAMESPACE}" -o jsonpath='{.spec.analysis.stepWeights}')"
echo "Recorded prior stepWeights: ${ORIG_WEIGHTS}"

kubectl patch canary "${CANARY_NAME}" -n "${NAMESPACE}" --type=json \
  -p='[{"op": "replace", "path": "/spec/analysis/stepWeights", "value": [100]}]'

echo "Waiting for Flagger controller to advance weight..."
for _ in $(seq 1 12); do
  NEW_PHASE="$(kubectl get canary "${CANARY_NAME}" -n "${NAMESPACE}" -o jsonpath='{.status.phase}')"
  WEIGHT="$(kubectl get canary "${CANARY_NAME}" -n "${NAMESPACE}" -o jsonpath='{.status.canaryWeight}')"
  echo "  phase=${NEW_PHASE:-Unknown} canaryWeight=${WEIGHT:-0}%"
  if [ "${WEIGHT:-0}" = "100" ] || [ "${NEW_PHASE}" = "Promoting" ] || [ "${NEW_PHASE}" = "Succeeded" ]; then
    echo "Promotion accepted by Flagger (phase=${NEW_PHASE}, weight=${WEIGHT:-0}%)."
    echo "Reminder: restore stepWeights [5, 25, 50, 100] via Helm after promotion completes."
    exit 0
  fi
  sleep 5
done

echo "Promotion patch applied; monitor remaining progression with scripts/canary/get_canary_status.sh."
