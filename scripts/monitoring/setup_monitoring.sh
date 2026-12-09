#!/usr/bin/env bash
# Validate SLO definitions and launch the local Prometheus + AlertManager + Grafana stack (W3-01).
#
# Usage:
#   ./scripts/monitoring/setup_monitoring.sh [--with-slo-engine]

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
WITH_ENGINE="${1:-}"

cd "${REPO_ROOT}"

echo "1/3 Validating 15 SLO definitions..."
python3 scripts/monitoring/validate_slos.py --config config/slo/slo_definitions.yaml --check-hash

echo "2/3 Checking Docker daemon..."
docker info >/dev/null

echo "3/3 Starting monitoring stack via docker-compose.monitoring.yml..."
if [ "${WITH_ENGINE}" = "--with-slo-engine" ]; then
  docker compose -f docker-compose.monitoring.yml --profile slo-engine up -d
else
  docker compose -f docker-compose.monitoring.yml up -d
fi

echo ""
echo "Stack started:"
echo "  - API /metrics  : http://localhost:8000/metrics"
echo "  - Prometheus    : http://localhost:9090"
echo "  - AlertManager  : http://localhost:9093"
echo "  - Grafana       : http://localhost:3000"
if [ "${WITH_ENGINE}" = "--with-slo-engine" ]; then
  echo "  - SLO Engine    : http://localhost:8001/metrics"
fi
echo "Next: ./scripts/monitoring/import_dashboards.sh"
