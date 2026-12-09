# Monitoring, Logging & Alerting Setup Guide (ECS Fargate)

| Metadata | Value |
| --- | --- |
| **Owner** | AI Platform SRE |
| **IaC Definition** | `infrastructure/terraform/cloudwatch.tf` |
| **SLO Targets** | [Production SLOs & Alerting](../../operations/slos.md) · [Alerting Runbook](../alerting.md) |
| **EKS / Prometheus Equivalent** | [Enterprise Monitoring (OTel + Grafana + Prometheus)](../../operations/monitoring.md) |
| **Quality Regression Gate** | [W2-01 Golden Dataset Eval Gate](../../testing/eval-gate-integration.md) |

---

## 1. Application Telemetry Endpoints (Port `8000`)

The FastAPI composition root (`src/product_value_system/api/health.py` & `app_factory.py`) exposes real operational routes out of the box—no sidecar required for basic ECS observability:

| Endpoint | Auth | Response Codes | Purpose |
| --- | --- | --- | --- |
| `GET /health` / `GET /health/live` | Public (ALB internal target) | `200` | Liveness probe invoked by ECS container `healthCheck` (`urllib.request`) |
| `GET /health/startup` | Public (ALB internal target) | `200` / `503` | Startup gate while database lifespan initializes |
| `GET /ready` / `GET /health/ready` | Public (ALB internal target) | `200` / `503` | Deep readiness probe validating PostgreSQL, sandbox, and LLM checks (used by ALB target group) |
| `GET /health/metrics-summary` | Authenticated / internal | `200` | Live PostgreSQL connection pool sizing, checked-out connections, and queue telemetry |
| `GET /slos` | Public / internal | `200` | Current service SLO targets and burn indicators |
| `GET /metrics` | `PVS_METRICS_API_KEY` header | `200` / `401` | Prometheus exposition text format (scrapeable by ADOT/AMP when extending beyond CloudWatch) |
| `GET /devx` | Authenticated / internal | `200` | Non-punitive SPACE & DORA delivery metrics |

---

## 2. CloudWatch Overview Dashboard

Terraform provisions **`<env>-product-value-system`** automatically with six core widgets across three rows:
1. **Row 1 — Compute**: `ECS Fargate — CPU & Memory Utilization (%)` and `Running vs. Desired Tasks` (Container Insights enabled).
2. **Row 2 — Edge & API**: `ALB — Target Response Latency (P50 / P95 / P99, seconds)` and `Requests, 4XX & 5XX Counts`.
3. **Row 3 — Data Tier**: `RDS PostgreSQL — CPU (%) & Active Connections` (dual Y-axis) and `ElastiCache Redis — Engine CPU (%) & Memory Usage (%)`.

Export or inspect the deployed dashboard definition via CLI:

```bash
aws cloudwatch get-dashboard \
  --dashboard-name prod-product-value-system \
  --query 'DashboardBody' --output text | jq .
```

To publish optional custom application metrics into namespace `ProductValueSystem/<env>` (already permitted by `aws_iam_role_policy.ecs_task_runtime` in `iam.tf`), emit LLM token cost, provider latency, circuit-breaker trips, and scheduled eval-gate pass rates via Embedded Metric Format (EMF) JSON lines to stdout.

---

## 3. Configured CloudWatch Alarms (12 Production Alerts + Budget)

All 12 alarms in `cloudwatch.tf` publish both `ALARM` and `OK` recovery transitions to the KMS-encrypted SNS topic `<env>-product-value-system-alerts`:

| # | Alarm Suffix | Metric / Expression | Threshold & Window | Linked Incident Runbook |
| ---: | --- | --- | --- | --- |
| 1 | `-ecs-cpu-high` | `AWS/ECS` `CPUUtilization` (Avg) | `> 80%` for `5 × 1m` (`breaching` if missing) | [High CPU Usage](../incident-high-cpu-usage.md) |
| 2 | `-ecs-memory-high` | `AWS/ECS` `MemoryUtilization` (Avg) | `> 80%` for `5 × 1m` (`breaching` if missing) | [OOM Kill](../incident-oom-kill.md) |
| 3 | `-ecs-running-tasks-low` | `ECS/ContainerInsights` `RunningTaskCount` (Min) | `< ecs_min_count` for `2 × 1m` | [Pod/Task CrashLoop](../incident-pod-crashloop.md) |
| 4 | `-alb-5xx-rate-high` | `(Target_5XX / RequestCount) * 100` | `> 5%` for `5 × 1m` | [High Error Rate](../incident-high-error-rate.md) |
| 5 | `-alb-latency-p95-high` | `TargetResponseTime` (`p95`) | `> 5.0s` for `5 × 1m` | [High Latency](../incident-high-latency.md) |
| 6 | `-alb-unhealthy-hosts` | `UnHealthyHostCount` (Max) | `>= 1` for `2 × 1m` | [API Unavailable](../incident-api-unavailable.md) |
| 7 | `-rds-cpu-high` | `AWS/RDS` `CPUUtilization` (Avg) | `> 80%` for `5 × 1m` | [Slow Queries](../incident-slow-queries.md) |
| 8 | `-rds-connections-high` | `AWS/RDS` `DatabaseConnections` (Avg) | `> 320` (default) for `5 × 1m` | [DB Connection Exhaustion](../incident-database-connection-exhaustion.md) |
| 9 | `-rds-free-storage-low` | `AWS/RDS` `FreeStorageSpace` (Min) | `< 15 GiB` for `3 × 5m` | [Disk Full](../incident-disk-full.md) |
| 10 | `-rds-freeable-memory-low` | `AWS/RDS` `FreeableMemory` (Min) | `< 512 MiB` for `5 × 1m` | [DB Primary Down](../incident-database-primary-down.md) |
| 11 | `-redis-cpu-high` | `AWS/ElastiCache` `EngineCPUUtilization` (Avg) | `> 75%` for `5 × 1m` | [Cache Degradation](../incident-cache-degradation.md) |
| 12 | `-redis-evictions-high` | `AWS/ElastiCache` `Evictions` (Sum) | `> 0` for `3 × 5m` | [Cache Degradation](../incident-cache-degradation.md) |
| — | `*-monthly-budget` | AWS Budgets (`user:Project` tag) | `80%` actual & `100%` forecasted (`$600` default) | [Budget Exhaustion](../incident-budget-exhaustion.md) |

---

## 4. Centralized Encrypted Log Groups

| Log Group | Stream Prefix / Source | Default Retention | KMS Key |
| --- | --- | ---: | --- |
| `/ecs/<env>-product-value-system` | `api/*` (Uvicorn/FastAPI stdout/stderr) and `migrations/*` (Alembic) | `30` days | `alias/<env>-product-value-system-logs` |
| `/aws/vpc/flow-logs/<env>-product-value-system` | All VPC ENI `ACCEPT`/`REJECT` packets (60s) | `90` days | `alias/<env>-product-value-system-logs` |
| `/aws/elasticache/<env>-product-value-system/slow-log` | Redis commands exceeding slowlog threshold (JSON) | `30` days | `alias/<env>-product-value-system-logs` |
| `/aws/elasticache/<env>-product-value-system/engine-log` | Redis failover & replication lifecycle events (JSON) | `30` days | `alias/<env>-product-value-system-logs` |
| `/aws/rds/instance/<env>-product-value-system-rds/*` | `postgresql` (queries `>= 1000ms`, connects/disconnects) & `upgrade` | AWS default (set 30d as needed) | Managed |

Tail live API logs during rollouts:

```bash
aws logs tail /ecs/prod-product-value-system --follow --since 10m --filter-pattern "ERROR"
```

---

## 5. Alert Routing Integrations (Email, Slack & PagerDuty)

1. **Email (Built-In)**: Set `alarm_email = "ops-team@example.com"` in `terraform.tfvars` and click the confirmation email sent by AWS SNS.
2. **Slack (AWS Chatbot — Zero Custom Code)**:
   - Open **AWS Chatbot** (Amazon Q Developer in chat applications) → configure your Slack workspace and `#pvs-prod-alerts` channel.
   - Attach an IAM read-only CloudWatch role and subscribe the channel directly to `terraform output -raw sns_alerts_topic_arn`.
   - For CI/CD deployment, rollback, and nightly backup notifications, also add repository secret `SLACK_WEBHOOK_URL`.
3. **PagerDuty**:
   - In PagerDuty, add the **Amazon CloudWatch** integration to your AI-Native Product Value System service and copy its HTTPS integration URL.
   - Subscribe the HTTPS endpoint to the SNS topic:
     ```bash
     aws sns subscribe \
       --topic-arn "$(cd infrastructure/terraform && terraform output -raw sns_alerts_topic_arn)" \
       --protocol https \
       --notification-endpoint "https://events.pagerduty.com/integration/<INTEGRATION_KEY>/enqueue"
     ```
4. **Synthetic Verification Test** (verify end-to-end delivery after initial setup):
   ```bash
   aws cloudwatch set-alarm-state \
     --alarm-name prod-product-value-system-alb-latency-p95-high \
     --state-value ALARM \
     --state-reason "Synthetic alert routing test after initial deploy"
   ```
   Wait for the alert to arrive in Email/Slack/PagerDuty, then reset to `OK` (or let the next 5-minute evaluation window recover it automatically).

---

## 6. Linking Operational Metrics with AI Quality Gates

Infrastructure alarms catch latency, crashes, and saturation, while quality regressions are caught separately:
- **Pre-merge quality**: `.github/workflows/eval-gate.yml` enforces `>= 95%` pass rate and chi-square non-regression on the 260-sample golden dataset (`tests/fixtures/golden_datasets/product_value_v1.jsonl`).
- **API wire drift**: `.github/workflows/contract-tests.yml` runs Pact v3 consumer checks on every PR and nightly live verification across all 6 LLM adapters (opening a P0 issue on drift).
- **Distributed tracing (optional)**: To export OpenTelemetry spans (`OTEL_EXPORTER_OTLP_ENDPOINT`), add an AWS Distro for OpenTelemetry (ADOT) sidecar container forwarding traces to AWS X-Ray or Grafana Tempo.
