# SLO Alerting & AlertManager Routing Guide (W3-01)

Alerts are generated from **two complementary layers** with identical IC2 label/annotation metadata (`alertname`, `severity`, `slo_id`, `category`, `summary`, `description`, `runbook_url`):
1. **Prometheus alerting rules** ([`config/prometheus/alerting_rules.yml`](../../config/prometheus/alerting_rules.yml)): `15` per-SLO violation rules plus `2` error-budget threshold alerts (`50%` consumed warning, `90%` consumed freeze).
2. **`SLOAlertManager`** (`src/product_value_system/monitoring/alert_manager.py`): Posts directly to AlertManager **v2** (`/api/v2/alerts`, compatible with `prom/alertmanager:v0.27.0`), retries with exponential backoff, deduplicates inside a configurable window, buffers undelivered alerts locally up to `buffer_ttl_seconds = 300s` during AlertManager outages (EH2), and logs structured fallback warnings locally.

## Routing Tree (`config/alertmanager/alertmanager.yml`)

| Severity | Receiver(s) | Channel / Destination | Group Wait / Repeat | Mute Interval |
| --- | --- | --- | --- | --- |
| `critical` | `pagerduty-critical` (`continue: true`) + `slack-sre-alerts` | PagerDuty on-call page + `#sre-alerts` | `15s` / `1h` | Never muted |
| `high` | `slack-sre-alerts` | `#sre-alerts` | `30s` / `4h` | Never muted |
| `medium` / `low` | `slack-sre-warnings` | `#sre-warnings` | `30s` / `4h` | `off-hours-low-priority` (weekends) |
| fallback | `default` | `#sre-general` | `30s` / `4h` | None |

Inhibition suppresses `high`, `medium`, and `low` alerts sharing the same `slo_id` whenever a `critical` alert is actively firing.

## Secret Mounting (Zero Credentials in Git)

`config/alertmanager/alertmanager.yml` uses AlertManager's `api_url_file` and `service_key_file` directives. Mount secrets read-only at runtime via Docker Secrets, Kubernetes External Secrets (`ESO`), or AWS Secrets Manager CSI:
- `/etc/alertmanager/secrets/slack_webhook_url`
- `/etc/alertmanager/secrets/pagerduty_service_key`

## Testing Alert Delivery

```bash
# Dry-run payload inspection (offline)
python scripts/monitoring/simulate_slo_violation.py \
  --slo-id slo-latency-p95 \
  --inject-failures 50 \
  --dry-run

# Live delivery against a running local AlertManager v2 instance
python scripts/monitoring/simulate_slo_violation.py \
  --slo-id slo-latency-p95 \
  --alertmanager-url http://localhost:9093
```

See also: [General Alerting Runbook](../runbooks/alerting.md) · [On-Call Quick Reference](../runbooks/oncall-quick-reference.md).
