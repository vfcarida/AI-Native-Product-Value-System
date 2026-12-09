# Runbook 02 — Zero-Downtime Upgrade Deployment

| Metadata | Value |
| --- | --- |
| **Owner** | AI Platform SRE |
| **Stack** | AWS ECS Fargate (`infrastructure/terraform/` + `.github/workflows/deploy.yml`) |
| **Target Duration** | ~6–10 minutes (automated rolling update, zero downtime) |
| **Default Strategy** | ECS rolling update (`deployment_maximum_percent = 200`, `deployment_minimum_healthy_percent = 100`) with automatic circuit-breaker rollback |
| **Reference Policies** | [Deployment Process](../../operations/deployment-process.md) · [Deployment Freeze Calendar](../../operations/deployment-freeze-calendar.md) · [Eval Gate CI/CD](../../testing/eval-gate-integration.md) |

---

## Overview

Application upgrades replace running Fargate tasks immutably—containers are never patched in place. Because `deployment_minimum_healthy_percent` is `100` and `deployment_maximum_percent` is `200`, ECS spins up the full replacement task set (`N` new tasks running port `8000`), confirms both container `/health/live` and ALB `/health/ready` checks pass twice consecutively, shifts live traffic, drains existing connections (`deregistration_delay = 30s`, `stopTimeout = 30s`), and only then terminates old tasks.

---

## Pre-Upgrade Checklist

1. **Freeze Window Check**: Confirm the release is not inside an active blackout window documented in [Deployment Freeze Calendar](../../operations/deployment-freeze-calendar.md).
2. **CI Quality Gates Green on `main`**:
   - Standard test suite & coverage (`ci.yml`)
   - Golden Dataset Evaluation Gate — pass rate `>= 95%`, zero statistically significant regression (`eval-gate.yml`)
   - Pact v3 Consumer Contracts & Breaking-Change Gate across all 6 LLM adapters (`contract-tests.yml`)
   - Trivy/pip-audit/CodeQL security checks (`security-scan.yml`)
3. **Database Schema Compatibility (Expand-and-Contract)**:
   - Because old (`vN`) and new (`vN+1`) ECS tasks coexist briefly during the rolling update, every Alembic migration executed prior to rollout **must** be backward-compatible with `vN`.
   - Never drop columns, rename tables, or tighten `NOT NULL` constraints without defaults in the same release that removes application reads/writes. Split breaking schema edits across two deployments (expand → backfill & release code → contract).
4. **Pre-Release Backup (Mandatory When Migrations Are Present)**:
   Trigger an on-demand RDS snapshot before applying schema changes:
   ```bash
   gh workflow run backup.yml -f environment=prod -f retention_days=30
   ```
5. **Baseline Telemetry Snapshot**: Open CloudWatch dashboard `prod-product-value-system` and note current ALB P95 latency, 5XX count, ECS CPU/memory, and RDS `DatabaseConnections`. Confirm zero active alarms.

---

## Option A — Automated Upgrade via GitHub Actions (Recommended)

### 1. Stage First

Merging a PR touching `src/`, `Dockerfile`, `pyproject.toml`, `alembic/`, or `config/` triggers `.github/workflows/deploy.yml` when `vars.AWS_ECS_DEPLOY_ROLE_ARN` is configured. To deploy explicitly to `staging` first:

```bash
gh workflow run deploy.yml \
  -f environment=staging \
  -f run_migrations=true
```

Pipeline stages executed automatically via GitHub OIDC:
1. **`build-and-scan`**: Builds `Dockerfile --target runtime`, tags `<env>-product-value-system:<git-sha>` (immutable), scans with Trivy (`CRITICAL,HIGH`, uploads SARIF to GitHub Security), and pushes to Amazon ECR.
2. **Rollback Capture**: Persists the currently active ECS task definition ARN before modifying anything.
3. **One-Shot Alembic Migration** (when `run_migrations=true`): Registers the migration task definition referencing the new immutable SHA image, launches it in the private subnets, waits for `tasks-stopped`, and aborts the rollout if `exitCode != 0`.
4. **ECS Rolling Rollout**: Renders the API task definition with the new image URI and runs `amazon-ecs-deploy-task-definition@v2` with `wait-for-service-stability: true`.
5. **Post-Deploy Verification**: Polls `GET /health/live` and `GET /health/ready` (up to 30 attempts × 10s), validates `GET /.well-known/agent.json` contains `.name`, and probes `GET /slos`.
6. **Automatic Recovery**: If any deploy or smoke-check step fails, ECS rolls back automatically via either the deployment circuit breaker or the workflow's rollback step reverting to the captured task definition ARN.

### 2. Promote to Production

After validating staging (typically 15–30 minutes of clean telemetry and no elevated error logs):

```bash
TARGET_SHA="$(git rev-parse HEAD)"
gh workflow run deploy.yml \
  -f environment=prod \
  -f run_migrations=true \
  -f image_tag="${TARGET_SHA}"
```

Approve the pending deployment gate on GitHub environment **`production-ecs`** after verifying reviewer sign-off.

---

## Option B — Controlled CLI Upgrade (Break-Glass When GitHub Actions Is Unavailable)

```bash
export AWS_REGION="us-east-1"
export ENV="prod"
export CLUSTER="${ENV}-product-value-system"
export SERVICE="${ENV}-product-value-system-service"
export FAMILY="${ENV}-product-value-system"
export IMAGE_TAG="$(git rev-parse HEAD)"
export ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
export IMAGE_URI="${ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com/${FAMILY}:${IMAGE_TAG}"

# 1. Record current revision before changing anything
PREV_TD="$(aws ecs describe-services --cluster "${CLUSTER}" --services "${SERVICE}" \
  --query 'services[0].taskDefinition' --output text)"
echo "Rollback revision: ${PREV_TD}"

# 2. Build and push immutable image
aws ecr get-login-password --region "${AWS_REGION}" \
  | docker login --username AWS --password-stdin "${ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com"
docker build --target runtime -t "${IMAGE_URI}" .
docker push "${IMAGE_URI}"

# 3. Register new task definition revision preserving existing env, secrets, and hardening
aws ecs describe-task-definition --task-definition "${FAMILY}" \
  --query 'taskDefinition | del(.taskDefinitionArn,.revision,.status,.requiresAttributes,.compatibilities,.registeredAt,.registeredBy)' \
  > /tmp/td-base.json
jq --arg img "${IMAGE_URI}" '.containerDefinitions[0].image = $img' /tmp/td-base.json > /tmp/td-new.json
NEW_TD="$(aws ecs register-task-definition --cli-input-json file:///tmp/td-new.json \
  --query 'taskDefinition.taskDefinitionArn' --output text)"
rm -f /tmp/td-base.json /tmp/td-new.json

# 4. Roll out new revision and block until stable
aws ecs update-service --cluster "${CLUSTER}" --service "${SERVICE}" --task-definition "${NEW_TD}" >/dev/null
aws ecs wait services-stable --cluster "${CLUSTER}" --services "${SERVICE}"
```

---

## Upgrading Terraform Infrastructure

For changes under `infrastructure/terraform/`:
1. Open a pull request. `.github/workflows/infrastructure.yml` automatically validates `terraform fmt`/`validate` and posts a SHA-256-digested plan comment (`<!-- pvs-ecs-tf-plan -->`).
2. Confirm no unintended `destroy`/`replace` actions affect `aws_db_instance.main`, `aws_elasticache_replication_group.main`, or `aws_s3_bucket.audit` (`enable_deletion_protection = true` blocks accidental production drops).
3. Merge to `main` and approve the `production-ecs` environment gate; the apply job re-verifies the binary plan's SHA-256 digest before executing `terraform apply`.

---

## Progressive Delivery Note (Blue/Green & Canary)

The baseline W2-04 ECS stack uses `deployment_controller = ECS` rolling updates with circuit-breaker auto-rollback. For weighted canary traffic shifting (`5% → 25% → 50% → 100%`) with automated CloudWatch alarm baking (Wave 3 progressive delivery / ADR-012), attach a second ALB green target group and switch the service deployment controller to `CODE_DEPLOY` with `CodeDeployDefault.ECSCanary10Percent5Minutes`.

---

## Post-Upgrade Observation (15 Minutes)

Monitor during the 15-minute bake window after `services-stable`:
- [ ] All running tasks report the exact new `<git-sha>` task definition revision.
- [ ] ALB `HTTPCode_Target_5XX_Count` remains below `1%` (alarm trips at `5%`).
- [ ] ALB `TargetResponseTime` P95 remains within baseline (alarm trips at `5.0s`).
- [ ] `/ecs/prod-product-value-system` shows zero crash loops, import errors, or DB pool timeouts.
- [ ] No regression in `GET /health/metrics-summary` connection pool utilization.

If any breach persists beyond 2 minutes, abort observation and execute [Runbook 03 — Rollback Deployment](03-rollback-deployment.md).
