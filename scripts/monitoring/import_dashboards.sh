#!/usr/bin/env bash
# Import W3-01 Grafana SLO dashboards via the Grafana HTTP API (W3-01).
# Authenticate via either GRAFANA_API_TOKEN or GRAFANA_ADMIN_USER + GRAFANA_ADMIN_PASSWORD.
#
# Usage:
#   ./scripts/monitoring/import_dashboards.sh [--dashboards-dir dashboards/] [--grafana-url http://localhost:3000]

set -euo pipefail

DASHBOARDS_DIR="dashboards"
GRAFANA_URL="${GRAFANA_URL:-http://localhost:3000}"

while [ "$#" -gt 0 ]; do
  case "$1" in
    --dashboards-dir) DASHBOARDS_DIR="$2"; shift 2 ;;
    --grafana-url) GRAFANA_URL="$2"; shift 2 ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done

GRAFANA_URL="${GRAFANA_URL%/}"
AUTH_ARGS=()
if [ -n "${GRAFANA_API_TOKEN:-}" ]; then
  AUTH_ARGS=(-H "Authorization: Bearer ${GRAFANA_API_TOKEN}")
elif [ -n "${GRAFANA_ADMIN_USER:-}" ] && [ -n "${GRAFANA_ADMIN_PASSWORD:-}" ]; then
  AUTH_ARGS=(-u "${GRAFANA_ADMIN_USER}:${GRAFANA_ADMIN_PASSWORD}")
else
  echo "ERROR: Export GRAFANA_API_TOKEN or GRAFANA_ADMIN_USER and GRAFANA_ADMIN_PASSWORD." >&2
  exit 1
fi

COUNT=0
for file in "${DASHBOARDS_DIR}"/slo_*.json "${DASHBOARDS_DIR}/error_budget_tracking.json" "${DASHBOARDS_DIR}/alert_dashboard.json"; do
  [ -f "${file}" ] || continue
  PAYLOAD="$(jq -c '{dashboard: (. | .id = null), overwrite: true, folderId: 0}' "${file}")"
  curl -fsS -X POST "${AUTH_ARGS[@]}" \
    -H "Content-Type: application/json" \
    --data "${PAYLOAD}" \
    "${GRAFANA_URL}/api/dashboards/db" >/dev/null
  echo "[OK] Imported $(basename "${file}") -> ${GRAFANA_URL}"
  COUNT=$((COUNT + 1))
done

echo "Imported ${COUNT} SLO dashboard(s)."
