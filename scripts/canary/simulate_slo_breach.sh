#!/usr/bin/env bash
# Inject temporary Istio HTTP 503 fault aborts against the canary service to verify
# Flagger automated SLO rollback without exposing any debug backdoor in application code (W3-02).
#
# Usage: ./scripts/canary/simulate_slo_breach.sh [namespace] [duration_seconds] [abort_percent] [canary_name]

set -euo pipefail

NAMESPACE="${1:-production}"
DURATION="${2:-120}"
ABORT_PERCENT="${3:-50}"
CANARY_NAME="${4:-product-value-system}"
FAULT_VS="${CANARY_NAME}-slo-fault-sim"

if [ "${NAMESPACE}" = "production" ] && [ "${ALLOW_PROD_FAULT_INJECTION:-0}" != "1" ]; then
  echo "Refusing fault injection in 'production' without ALLOW_PROD_FAULT_INJECTION=1." >&2
  exit 1
fi

cleanup() {
  echo "Removing temporary Istio fault-injection VirtualService '${FAULT_VS}'..."
  kubectl delete virtualservice "${FAULT_VS}" -n "${NAMESPACE}" --ignore-not-found >/dev/null 2>&1 || true
}
trap cleanup EXIT INT TERM

echo "Applying ${ABORT_PERCENT}% HTTP 503 fault injection to '${CANARY_NAME}-canary' for ${DURATION}s..."
cat <<EOF | kubectl apply -n "${NAMESPACE}" -f -
apiVersion: networking.istio.io/v1beta1
kind: VirtualService
metadata:
  name: ${FAULT_VS}
  labels:
    app.kubernetes.io/managed-by: simulate-slo-breach
spec:
  hosts:
    - ${CANARY_NAME}-canary
  http:
    - fault:
        abort:
          percentage:
            value: ${ABORT_PERCENT}
          httpStatus: 503
      route:
        - destination:
            host: ${CANARY_NAME}-canary
            port:
              number: 8000
EOF

echo "Fault active. In another shell run: ./scripts/canary/get_canary_status.sh ${NAMESPACE} ${CANARY_NAME}"
sleep "${DURATION}"
echo "Fault window elapsed; cleanup triggered automatically."
