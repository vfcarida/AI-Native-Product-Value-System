#!/usr/bin/env bash
# Idempotent emergency rollback reverting 100% of Istio VirtualService traffic to primary/stable (W3-02).
# Usage: ./scripts/canary/rollback_canary.sh [namespace] [canary-name]

set -euo pipefail

NAMESPACE="${1:-production}"
CANARY_NAME="${2:-product-value-system}"

echo "EMERGENCY ROLLBACK: Reverting '${CANARY_NAME}' in namespace '${NAMESPACE}' to 100% stable..."

if kubectl get canary "${CANARY_NAME}" -n "${NAMESPACE}" >/dev/null 2>&1; then
  PHASE="$(kubectl get canary "${CANARY_NAME}" -n "${NAMESPACE}" -o jsonpath='{.status.phase}')"
  echo "Current Flagger phase: ${PHASE:-Unknown}"
  kubectl patch canary "${CANARY_NAME}" -n "${NAMESPACE}" --type=merge \
    -p='{"spec":{"suspend":true}}' >/dev/null || true
fi

# Dynamically locate the default weighted HTTP route (the entry without a header `match` block)
# so header-override routes (x-canary-test: true) at index 0 are never overwritten.
VS_JSON="$(kubectl get virtualservice "${CANARY_NAME}" -n "${NAMESPACE}" -o json)"
ROUTE_IDX="$(printf '%s' "${VS_JSON}" | jq '[.spec.http[] | has("match")] | index(false)')"
if [ -z "${ROUTE_IDX}" ] || [ "${ROUTE_IDX}" = "null" ]; then
  ROUTE_IDX=0
fi

kubectl patch virtualservice "${CANARY_NAME}" -n "${NAMESPACE}" --type=json -p="[
  {\"op\": \"replace\", \"path\": \"/spec/http/${ROUTE_IDX}/route/0/weight\", \"value\": 100},
  {\"op\": \"replace\", \"path\": \"/spec/http/${ROUTE_IDX}/route/1/weight\", \"value\": 0}
]"

# Scale down canary Deployment (works for both Flagger-managed `<name>` and static `<name>-canary`)
for dep in "${CANARY_NAME}-canary" "${CANARY_NAME}"; do
  if kubectl get deployment "${CANARY_NAME}-primary" -n "${NAMESPACE}" >/dev/null 2>&1 && [ "${dep}" = "${CANARY_NAME}" ]; then
    kubectl scale deployment "${dep}" -n "${NAMESPACE}" --replicas=0 >/dev/null 2>&1 || true
  elif [ "${dep}" = "${CANARY_NAME}-canary" ] && kubectl get deployment "${dep}" -n "${NAMESPACE}" >/dev/null 2>&1; then
    kubectl scale deployment "${dep}" -n "${NAMESPACE}" --replicas=0 >/dev/null 2>&1 || true
  fi
done

STABLE_W="$(kubectl get virtualservice "${CANARY_NAME}" -n "${NAMESPACE}" -o jsonpath="{.spec.http[${ROUTE_IDX}].route[0].weight}")"
CANARY_W="$(kubectl get virtualservice "${CANARY_NAME}" -n "${NAMESPACE}" -o jsonpath="{.spec.http[${ROUTE_IDX}].route[1].weight}")"
echo "Verified VirtualService route[${ROUTE_IDX}]: primary/stable=${STABLE_W}% canary=${CANARY_W}%"

if [ "${STABLE_W}" != "100" ] || [ "${CANARY_W}" != "0" ]; then
  echo "ERROR: Unexpected post-rollback weights; inspect VirtualService immediately." >&2
  exit 1
fi

if [ -n "${PAGERDUTY_INTEGRATION_KEY:-}" ]; then
  PD_BODY="$(jq -nc \
    --arg key "${PAGERDUTY_INTEGRATION_KEY}" \
    --arg summary "Emergency canary rollback executed for ${CANARY_NAME} (${NAMESPACE})" \
    '{routing_key:$key,event_action:"trigger",payload:{summary:$summary,severity:"critical",source:"rollback_canary.sh"}}')"
  curl -fsS -X POST https://events.pagerduty.com/v2/enqueue \
    -H "Content-Type: application/json" \
    --data "${PD_BODY}" >/dev/null || echo "WARNING: Failed sending PagerDuty notification." >&2
fi

echo "Rollback complete: 100% traffic routed to stable/primary."
echo "Reminder: unsuspend Flagger (spec.suspend=false) via Helm after fixing the faulty revision."
