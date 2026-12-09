# Deployment & Operations Troubleshooting Guide

| Metadata | Value |
| --- | --- |
| **Owner** | AI Platform SRE / On-Call Engineer |
| **Scope** | 24 common production & deployment failure modes across ECS, ALB, LLM providers, RDS, Redis, scaling, and security |
| **Incident Runbooks Index** | [On-Call Quick Reference](../oncall-quick-reference.md) · [Troubleshooting Flowchart](../troubleshooting-flowchart.md) |

---

## Diagnostic Decision Tree

```mermaid
flowchart TD
    A["Alert or Deploy Failure"] --> B{"Tasks Running = Desired?"}
    B -- "No" --> C["Inspect ECS stoppedReason & /ecs logs (Issues 1-5)"]
    B -- "Yes" --> D{"GET /health/ready = 200?"}
    D -- "No" --> E["Inspect failing dependency check: DB / Redis / KMS (Issues 14-19, 22)"]
    D -- "Yes" --> F{"Error Rate or Latency High?"}
    F -- "5XX / 429 from LLMs" --> G["Check provider status, quotas & Pact drift (Issues 10-13)"]
    F -- "Slow DB / Pool Full" --> H["Check RDS PI, connections & slow queries (Issues 6-9, 16-18)"]
    F -- "CPU / Memory / Evictions" --> I["Verify Auto Scaling & Redis TTLs (Issues 19-21)"]
    F -- "TLS / 401 / 403" --> J["Check ACM, OIDC JWKS & WAF/SG rules (Issues 22-24)"]
```

---

## Deployment & ECS Fargate Issues (1–5)

### Issue 1 — `CannotPullContainerError` when starting ECS tasks
- **Symptom**: Tasks remain `PROVISIONING`/`STOPPED` citing ECR timeout or `AccessDeniedException`.
- **Root Cause**: Private subnets lack NAT Gateway egress (or ECR interface endpoints), `image_tag` does not exist in ECR, or `ecs_execution` role cannot decrypt `aws_kms_key.ecr`.
- **Resolution**: Confirm image tag with `aws ecr describe-images --repository-name prod-product-value-system`, verify private route table points `0.0.0.0/0` to an `available` NAT Gateway (or set `enable_interface_endpoints = true`), and confirm `kms:Decrypt` includes `aws_kms_key.ecr`.

### Issue 2 — `ResourceInitializationError: unable to pull secrets`
- **Symptom**: Task stops before container startup referencing `secretsmanager:GetSecretValue`.
- **Root Cause**: One of the 7 Secrets Manager shells created by `main.tf` has no secret version (`AWSCURRENT`) populated yet.
- **Resolution**: Populate the missing secret out-of-band following Step 4.2 of [01-initial-deployment.md](01-initial-deployment.md) and run `aws ecs update-service --force-new-deployment`.

### Issue 3 — ECS task crashes with `Read-only file system` (`OSError: [Errno 30]`)
- **Symptom**: Application or third-party SDK attempts writing cache/temp files outside `/tmp`.
- **Root Cause**: `ecs.tf` sets `readonlyRootFilesystem = true` with only `/tmp` mounted writable.
- **Resolution**: Point cache environment variables (`TMPDIR`, `PVS_ARTIFACT_ROOT`, `HF_HOME`) to `/tmp/...` or add an ephemeral volume mount in `ecs.tf` rather than disabling `readonlyRootFilesystem`.

### Issue 4 — ALB targets stuck `unhealthy` despite task running (`HTTP 503` or timeout)
- **Symptom**: Tasks cycle every ~3 minutes with `Task failed ELB health checks`.
- **Root Cause**: Security group mismatch on port **`8000`**, `curl` mistakenly substituted into container command (lean `Dockerfile` has no `curl`), or `GET /health/ready` returning `503` because PostgreSQL/migrations are not ready.
- **Resolution**: Check `aws elbv2 describe-target-health --target-group-arn <tg-arn>` for exact `Reason`/`Description`; inspect `api/*` logs for startup tracebacks; confirm `DATABASE_URL` includes `?sslmode=require`.

### Issue 5 — ECS deployment stuck `IN_PROGRESS` or repeatedly rolled back by circuit breaker
- **Symptom**: `deploy.yml` times out or ECS reports `ECS deployment circuit breaker: rolling back`.
- **Root Cause**: New revision exits non-zero on boot (syntax/import error, missing env var, or `exitCode 137` OOM) before passing `healthy_threshold = 2`.
- **Resolution**: Inspect the stopped task reason:
  ```bash
  aws ecs list-tasks --cluster prod-product-value-system --desired-status STOPPED --max-items 3
  aws ecs describe-tasks --cluster prod-product-value-system --tasks <task-arn> \
    --query 'tasks[0].{StoppedReason:stoppedReason,Code:containers[0].exitCode,ContainerReason:containers[0].reason}'
  ```
  If the previous revision did not automatically recover, run [03-rollback-deployment.md](03-rollback-deployment.md).

---

## Performance & Latency Issues (6–9)

### Issue 6 — `alb-latency-p95-high` (`TargetResponseTime > 5.0s`)
- **Symptom**: Elevated P95/P99 latency across API endpoints.
- **Resolution**: Separate fast control-plane paths (`/health/metrics-summary`, `/api/v1/agents`) from LLM-bound requests using CloudWatch Logs Insights (Query #2 below). If non-LLM routes are slow, check RDS CPU and locks; if only LLM routes are slow, inspect provider status and prompt caching hit rates. See [High Latency Runbook](../incident-high-latency.md).

### Issue 7 — `HTTP 504 Gateway Timeout` on long-running LLM or SSE streams
- **Symptom**: ALB terminates streaming responses at exactly `120s`.
- **Root Cause**: `aws_lb.main.idle_timeout` defaults to `120` seconds while a multi-step agent turn stays silent past 2 minutes.
- **Resolution**: Ensure SSE streams emit periodic heartbeat comments, offload long pipelines to async runs (`POST /api/v1/runs` + worker queue), or cautiously raise `idle_timeout` in `ecs.tf`.

### Issue 8 — Container terminated with `OutOfMemoryKilled` (`exitCode 137`)
- **Symptom**: Sudden task restarts accompanied by memory climbing toward `2048 MiB`.
- **Root Cause**: Enabling `SECRET_DETECTION_USE_ML=true` (loads spaCy `en_core_web_sm` + Presidio engines per worker) on a `2048 MiB` task or buffering large prompts concurrently.
- **Resolution**: Upgrade task sizing to `2048 CPU / 4096 MiB` per [05-scaling.md](05-scaling.md). See [OOM Kill Runbook](../incident-oom-kill.md).

### Issue 9 — High ECS CPU (`> 80%`) with flat request volume
- **Symptom**: CPU alarm fires without a matching ALB `RequestCount` spike.
- **Root Cause**: Runaway embedded background worker retry loop (`PVS_ENABLE_WORKER=true`) or heavy regex backtracking on oversized user payloads.
- **Resolution**: Tail `api/*` logs for tight retry cycles, decouple `pvs worker` to a dedicated internal service, and follow [High CPU Usage Runbook](../incident-high-cpu-usage.md).

---

## LLM Provider Issues (10–13)

### Issue 10 — Upstream `HTTP 429` (`RateLimitError` / Bedrock `ThrottlingException`)
- **Symptom**: Spike in retries or degraded agent turnaround times from a single vendor.
- **Resolution**: Confirm rate-limit tier and token-per-minute (TPM) quota on the provider dashboard, route fallback traffic across another configured provider via `PVS_MODEL_PROVIDER=auto`, enable Anthropic `cache_control` / Bedrock `cachePoint` caching, and inspect [LLM Rate Limit Runbook](../incident-llm-rate-limit.md).

### Issue 11 — Full external LLM provider outage (`HTTP 500` / `503` / `529`)
- **Symptom**: Elevated errors isolated to OpenAI, Anthropic, or Gemini.
- **Resolution**: Check vendor status pages and switch `PVS_MODEL_PROVIDER` to `bedrock` (in-region AWS Runtime) or a healthy secondary adapter. See [LLM Provider Outage Runbook](../incident-llm-provider-outage.md).

### Issue 12 — AWS Bedrock `AccessDeniedException` on foundation model invocation
- **Symptom**: `BedrockAdapter` rejects requests even though IAM role `ecs_task` allows `bedrock:InvokeModel`.
- **Root Cause**: Model access not enabled in the target AWS region, cross-region inference profile ARN required, or SCP restriction.
- **Resolution**: Verify `aws_region` and model entitlement in Amazon Bedrock console (or set `BEDROCK_DEFAULT_MODEL` to an authorized cross-region inference profile).

### Issue 13 — Unexpected JSON schema parse errors after provider release
- **Symptom**: Adapter logs `KeyError` / contract validation exceptions with `HTTP 200` upstream replies.
- **Resolution**: Trigger `.github/workflows/contract-tests.yml` with `run_live=true` for the affected provider (see `scripts/verify_provider.py`), confirm the breaking payload delta, patch the adapter, and update Pact baselines under `tests/contracts/pacts/`.

---

## Database (RDS PostgreSQL) & Migration Issues (14–18)

### Issue 14 — PostgreSQL SSL handshake rejected (`no pg_hba.conf entry ... no encryption`)
- **Symptom**: API or Alembic exits immediately on connect.
- **Root Cause**: `rds.tf` strictly enforces `rds.force_ssl = 1`.
- **Resolution**: Append `?sslmode=require` (or `sslmode=verify-full` with AWS RDS CA bundle) to the `product-value-system/<env>/database-url` secret in Secrets Manager.

### Issue 15 — Alembic migration fails mid-deploy (`exitCode != 0`)
- **Symptom**: `deploy.yml` aborts cleanly *before* shifting ECS traffic.
- **Resolution**: Read the migration stream logs under prefix `migrations/` in `/ecs/prod-product-value-system`. Resolve lock timeouts (long-running query holding `AccessExclusiveLock`) or schema mismatch, never run destructive `alembic downgrade` blindly in prod, and fix forward.

### Issue 16 — `rds-connections-high` / `FATAL: remaining connection slots are reserved`
- **Symptom**: Requests fail acquiring pooled connections; `GET /health/metrics-summary` shows pool exhaustion.
- **Resolution**: Check for leaked idle-in-transaction sessions (automatically killed at `60s` by `idle_in_transaction_session_timeout = 60000`), lower per-task SQLAlchemy pool size, temporarily inspect queries, and plan RDS Proxy / vertical upgrade. See [DB Connection Exhaustion Runbook](../incident-database-connection-exhaustion.md).

### Issue 17 — Slow PostgreSQL queries degrading API latency
- **Symptom**: RDS `CPUUtilization` or `ReadLatency` spikes; statements logged with duration `>= 1000ms`.
- **Resolution**: Open **RDS Performance Insights** (`7`-day retention enabled in `rds.tf`) to isolate top SQL wait events and add concurrent indexes (`CREATE INDEX CONCURRENTLY`) in a non-blocking migration. See [Slow Queries Runbook](../incident-slow-queries.md).

### Issue 18 — `rds-free-storage-low` (`< 15 GiB`)
- **Symptom**: Storage alarm fires prior to or near the `500 GiB` autoscaling ceiling.
- **Resolution**: Verify RDS storage autoscaling is not inside its 6-hour cooldown window, inspect table/WAL bloat (`pg_stat_user_tables`), archive expired audit records to `s3_bucket_audit`, and raise `rds_max_allocated_storage` in `terraform.tfvars`.

---

## Cache (Redis) & Auto-Scaling Issues (19–21)

### Issue 19 — Redis connection refused or `NOAUTH Authentication required`
- **Symptom**: Rate-limiter/cache client emits TLS handshake or auth errors.
- **Root Cause**: `elasticache.tf` requires TLS (`rediss://`, double `s`) and a 40-character `AUTH` token.
- **Resolution**: Verify `product-value-system/<env>/redis-url` begins with `rediss://:` and matches `aws_secretsmanager_secret.redis_auth_token`.

### Issue 20 — `redis-evictions-high` (`Evictions > 0`)
- **Symptom**: Cache hit rate drops while `DatabaseMemoryUsagePercentage` approaches `100%`.
- **Root Cause**: Unbounded keys missing TTLs or undersized `cache.t3.medium` node under traffic growth.
- **Resolution**: Audit key prefixes/TTLs via Redis slow-log telemetry and scale `redis_node_type` per [05-scaling.md](05-scaling.md). See [Cache Degradation Runbook](../incident-cache-degradation.md).

### Issue 21 — ECS Auto Scaling not launching extra tasks during traffic surge
- **Symptom**: CPU exceeds `70%` for several minutes while `desiredCount` stays flat.
- **Resolution**: Confirm `desiredCount` has not hit `ecs_max_count`, inspect `describe-scaling-activities` for AWS Fargate vCPU quota errors (`LimitExceededException`), and check that subnet IP pools in `private` subnets (`251` usable IPs each per `/24`) are not exhausted.

---

## Security, IAM & TLS Issues (22–24)

### Issue 22 — HTTP requests receive `HTTP 426 Upgrade Required` instead of `301` redirect
- **Symptom**: Fresh deployment hits `426` on port `80` with no listener on port `443`.
- **Root Cause**: Intended fail-closed default in `ecs.tf` when neither `certificate_arn` nor `domain_name` is supplied.
- **Resolution**: Set `certificate_arn` (or `domain_name` + `route53_zone_id`) in `terraform.tfvars` and re-apply Terraform.

### Issue 23 — `HTTP 401 Unauthorized` across Control Plane API calls or `GET /metrics`
- **Symptom**: Clients rejected after fresh deploy or IdP key rotation.
- **Resolution**: Confirm `PVS_JWT_ISSUER`, `PVS_JWT_AUDIENCE`, and `PVS_JWKS_URL` match the identity provider metadata and that the ECS private subnets can reach the JWKS HTTPS endpoint; for `/metrics`, pass the value stored in `product-value-system/<env>/metrics-api-key`. (Never set `PVS_ALLOW_ANONYMOUS_DEV=true` in staging or prod.)

### Issue 24 — Terraform fails with `Error acquiring the state lock` or `InvalidClientTokenId`
- **Symptom**: `infrastructure.yml` stops during `terraform init` or `plan`.
- **Root Cause**: Concurrent apply holds a row in DynamoDB `product-value-system-terraform-lock` (or an aborted runner crashed mid-apply), or the GitHub OIDC role trust policy does not allow the calling branch/environment `sub` claim.
- **Resolution**: Confirm zero live Terraform pipeline runs exist before releasing a stale lock (`terraform force-unlock <LOCK_ID>`). For OIDC errors, verify `github_repository` in `terraform.tfvars` matches `org/repo` (case-sensitive) and inspect `aws_iam_role.github_oidc_deploy` trust conditions in `iam.tf`. Also review [Audit Tamper Alert Runbook](../incident-audit-tamper-alert.md) if HMAC integrity alarms coincide with IAM errors.

---

## CloudWatch Logs Insights Query Cookbook

**1. Top 20 application errors (last 1 hour)** on `/ecs/prod-product-value-system`:
```text
fields @timestamp, @logStream, @message
| filter @message like /(?i)(error|exception|traceback|critical)/
| sort @timestamp desc
| limit 20
```

**2. Slow HTTP requests (duration >= 2000ms)** on `/ecs/prod-product-value-system`:
```text
fields @timestamp, path, status_code, duration_ms, request_id
| filter duration_ms >= 2000
| stats count() as hits, pct(duration_ms, 95) as p95_ms by path
| sort p95_ms desc
```

**3. Rejected VPC traffic (debugging Security Group / NACL blocks)** on `/aws/vpc/flow-logs/prod-product-value-system`:
```text
fields @timestamp, srcAddr, dstAddr, dstPort, protocol, action
| filter action = "REJECT" and dstPort in [5432, 6379, 8000, 443]
| stats count() as drops by srcAddr, dstAddr, dstPort
| sort drops desc
| limit 25
```

---

## Escalation Matrix

| Tier | Role / Channel | Engage When | Target Response |
| --- | --- | --- | --- |
| **L1** | On-Call Platform SRE (`#pvs-prod-alerts` / PagerDuty) | Any alarm firing, deploy failure, or `5XX` spike | `< 15 min` (SEV-1/2) |
| **L2** | Application / AI Platform Maintainers | Adapter parsing bug, eval-gate failure, Alembic migration issue | `< 30 min` (SEV-1) |
| **L3** | Cloud Security & Incident Response | GuardDuty high severity, suspected credential leak, audit tamper alert | `< 15 min` (SEV-1) |
| **External** | AWS Enterprise Support / LLM Vendor Status | Regional AWS outage, account quota emergency, upstream API outage | Per support SLA |
