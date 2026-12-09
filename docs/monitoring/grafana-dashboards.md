# Grafana SLO Dashboards Guide (W3-01)

Seven Grafana 10/11 (`schemaVersion: 39`) JSON dashboards live in `dashboards/`, using a portable `${DS_PROMETHEUS}` datasource variable and cross-dashboard navigation links:

| File | UID | Title | Primary Audience |
| --- | --- | --- | --- |
| `dashboards/slo_overview.json` | `slo-overview` | SLO Overview | Leadership & On-Call (all 15 SLO compliance gauges with runbook links, error budget remaining, burn rate, 4 category SLI trends, firing alerts table) |
| `dashboards/slo_availability.json` | `slo-availability` | SLO Detail — Availability | SRE (overall, per-adapter, and per-use-case ratios + budgets) |
| `dashboards/slo_latency.json` | `slo-latency` | SLO Detail — Latency | SRE & Backend (`p50`, `p95`, `p99`, `p100` gauges + target reference lines) |
| `dashboards/slo_quality.json` | `slo-quality` | SLO Detail — Quality | ML Engineers (correctness, relevance, coherence, inverted hallucination rate, intent accuracy) |
| `dashboards/slo_business.json` | `slo-business` | SLO Detail — Business Outcomes | Product & FinOps (value calc success, feature comparison accuracy, ROI ±10% correctness) |
| `dashboards/error_budget_tracking.json` | `slo-error-budget` | SLO Error Budget Tracking | Release Managers & SRE (sorted remaining budget bar gauge, `< 10%` freeze counter, burn-down curves, 24h violation volume) |
| `dashboards/alert_dashboard.json` | `slo-alerts` | SLO Active Alerts | On-Call Responders (severity counters, filterable firing table with clickable `runbook_url`, 24h firing timeline) |

## Importing Dashboards

Set credentials via environment variables (or a Grafana service-account token) and run:

```bash
export GRAFANA_API_TOKEN="<service-account-token>"
./scripts/monitoring/import_dashboards.sh \
  --dashboards-dir dashboards \
  --grafana-url http://localhost:3000
```

When using `docker-compose.monitoring.yml`, the repository also mounts `./dashboards` read-only at `/var/lib/grafana/dashboards/slo`.

*(Existing repository DevX and GenAI dashboards remain untouched under `dashboards/devx_dashboard.json`, `monitoring/grafana/dashboards/`, and `grafana/dashboards/slo-dashboard.json`.)*
