#!/usr/bin/env bash
# Offline syntax and safety verification for W3-02 canary override scripts.

set -euo pipefail

SCRIPTS=(
  "scripts/canary/promote_canary.sh"
  "scripts/canary/rollback_canary.sh"
  "scripts/canary/get_canary_status.sh"
  "scripts/canary/simulate_slo_breach.sh"
  "scripts/setup-local-canary-env.sh"
  "tests/deployment/test_automated_rollback.sh"
)

for script in "${SCRIPTS[@]}"; do
  [ -f "${script}" ] || { echo "[FAIL] Missing ${script}" >&2; exit 1; }
  bash -n "${script}"
  grep -q "set -euo pipefail" "${script}" || { echo "[FAIL] Missing strict mode in ${script}" >&2; exit 1; }
  echo "[OK] ${script}"
done

# Guard against hardcoded route index 0 overwrite bug in rollback_canary.sh
grep -q 'index(false)' scripts/canary/rollback_canary.sh
# Guard against insecure production fault injection without explicit opt-in
grep -q 'ALLOW_PROD_FAULT_INJECTION' scripts/canary/simulate_slo_breach.sh

echo "All canary script checks passed (${#SCRIPTS[@]} files)."
