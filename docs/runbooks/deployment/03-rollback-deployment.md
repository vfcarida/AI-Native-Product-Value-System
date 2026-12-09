# Runbook 03 — Deployment Rollback Procedure

| Metadata | Value |
| --- | --- |
| **Owner** | AI Platform SRE / On-Call Engineer |
| **Stack** | AWS ECS Fargate (`infrastructure/terraform/` + `.github/workflows/rollback.yml`) |
| **Target Duration** | `< 5 minutes` (automated circuit breaker or workflow rollback) |
| **General / Helm Equivalent** | See [Kubernetes / General Rollback Procedure](../rollback-procedure.md) |

---

## Rollback Triggers

Initiate an immediate rollback—do **not** debug live in production first—when any of the following occurs after a release:

| Signal | Threshold | Severity |
| --- | --- | --- |
| ALB target `5XX` rate | `> 2%` sustained for 2 minutes (or alarm `> 5%`) | SEV-1 / SEV-2 |
| ALB `UnHealthyHostCount` | `>= 1` task failing `GET /health/ready` repeatedly | SEV-2 |
| ALB P95 response latency | `> 5.0s` or `> 2×` pre-release baseline | SEV-2 |
| ECS task startup crash loop | Tasks exiting with non-zero code or `OutOfMemoryError` (`exitCode 137`) | SEV-1 |
| Security or policy regression | Unexpected Cedar denial/bypass or audit-signing verification failure | SEV-1 |
| Failed post-deploy smoke test | `/health/ready`, `/slos`, or `/.well-known/agent.json` non-200 | SEV-2 |

---

## Tier 1 — Automatic Rollback (Zero Operator Action)

Two automated safeguards guard every deployment:
1. **ECS Deployment Circuit Breaker** (`ecs.tf`): Enabled with `rollback = true`. If replacement tasks repeatedly fail container `/health/live` or ALB `/health/ready` health checks before reaching steady state, Amazon ECS stops launching failing tasks and automatically restores the last known healthy deployment.
2. **GitHub Actions Failure Step** (`.github/workflows/deploy.yml`): If the post-deploy smoke check times out after ECS reaches steady state, the workflow immediately updates the service back to the task definition ARN recorded before rollout and waits for stability.

Inspect whether an automatic rollback already succeeded before triggering a manual one:

```bash
aws ecs describe-services \
  --cluster prod-product-value-system \
  --services prod-product-value-system-service \
  --query 'services[0].deployments[].{Status:status,RolloutState:rolloutState,TaskDef:taskDefinition,Running:runningCount,Desired:desiredCount,Reason:rolloutStateReason}' \
  --output table
```

---

## Tier 2 — Manual Rollback via GitHub Actions (Recommended, ~3 minutes)

Leaving `target_revision` empty automatically picks the most recent `ACTIVE` task definition revision different from the currently running revision (`N-1`).

```bash
# Roll back to previous ACTIVE revision (N-1)
gh workflow run rollback.yml \
  -f environment=prod \
  -f reason="INC-1234 elevated 5XX after release"

# Or pin a specific known-good revision number (e.g., 41)
gh workflow run rollback.yml \
  -f environment=prod \
  -f target_revision=41 \
  -f reason="INC-1234 revert to known-good rev 41"
```

Track execution:

```bash
gh run list --workflow=rollback.yml --limit 3
gh run watch
```

The workflow approves under the `production-ecs` environment, calls `aws ecs update-service --force-new-deployment`, waits for `services-stable`, probes `GET /health/ready`, prints an audit summary to `GITHUB_STEP_SUMMARY`, and sends an optional Slack notification.

---

## Tier 3 — Break-Glass Manual Rollback via AWS CLI (~3 minutes)

Use when GitHub Actions is degraded or unreachable:

```bash
export AWS_REGION="us-east-1"
export CLUSTER="prod-product-value-system"
export SERVICE="prod-product-value-system-service"
export FAMILY="prod-product-value-system"

# 1. List the 5 most recent ACTIVE revisions (newest first)
aws ecs list-task-definitions \
  --family-prefix "${FAMILY}" \
  --status ACTIVE \
  --sort DESC \
  --max-items 5

# 2. Verify which container image SHA a candidate revision runs
export TARGET_REV="41"
aws ecs describe-task-definition \
  --task-definition "${FAMILY}:${TARGET_REV}" \
  --query 'taskDefinition.containerDefinitions[0].image' \
  --output text

# 3. Revert service to target revision
aws ecs update-service \
  --cluster "${CLUSTER}" \
  --service "${SERVICE}" \
  --task-definition "${FAMILY}:${TARGET_REV}" \
  --force-new-deployment >/dev/null

# 4. Wait until replacement tasks pass health checks and drain the bad revision
aws ecs wait services-stable \
  --cluster "${CLUSTER}" \
  --services "${SERVICE}"
```

Confirm the ECR image referenced by `TARGET_REV` still exists (the lifecycle policy in `ecs.tf` retains the 25 most recent images specifically to guarantee rollback readiness).

---

## Handling Database Migrations During Rollback

- **Additive (expand-phase) migrations (standard case)**: **Do NOT run `alembic downgrade`.** Because `02-upgrade-deployment.md` enforces backward-compatible schema additions, reverting only the ECS application revision is faster, zero-downtime, and preserves customer writes created during the incident window.
- **Destructive or incompatible schema change (exception)**:
  1. First check whether a forward-fix patch migration can be applied safely in `< 10 minutes`.
  2. If data was corrupted or a column/table was dropped, follow Scenario 1 (PITR / Snapshot Restore) in [Runbook 04 — Disaster Recovery](04-disaster-recovery.md) using the pre-release RDS snapshot taken before upgrade.

---

## Handling Configuration & Terraform Rollbacks

- **Runtime secret regression**: Restore the prior Secrets Manager version label (`AWSPREVIOUS` → `AWSCURRENT`) via `aws secretsmanager update-secret-version-stage`, then run `aws ecs update-service --force-new-deployment`.
- **Terraform regression**: Revert the offending Git commit with `git revert <commit-sha>`, open a PR, review the `.github/workflows/infrastructure.yml` plan comment (checking that stateful data stores are NOT marked for replacement), merge, and apply.

---

## Post-Rollback Verification Checklist

- [ ] `aws ecs describe-services` shows a single `PRIMARY` deployment with `rolloutState = COMPLETED` on the target revision.
- [ ] `GET /health/live` and `GET /health/ready` return `HTTP 200`.
- [ ] `GET /slos` and `GET /health/metrics-summary` show healthy dependency checks and normal pool counts.
- [ ] All triggered CloudWatch alarms return to `OK` for at least 10 consecutive minutes.
- [ ] Communicate resolution in the incident Slack channel / status update.
- [ ] Mark the faulty Git commit/release as reverted so the next push does not accidentally re-introduce the defect.
- [ ] Open a blameless postmortem using [Postmortem Template](../../operations/postmortem-template.md) within 48 hours for SEV-1/SEV-2 events.
