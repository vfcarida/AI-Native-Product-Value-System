# Runbook 04 — Disaster Recovery & Business Continuity

| Metadata | Value |
| --- | --- |
| **Owner** | AI Platform SRE & Security Operations |
| **Stack** | AWS ECS Fargate + RDS PostgreSQL 15 + ElastiCache Redis 7 + S3 (`infrastructure/terraform/`) |
| **Target RPO** | **`<= 15 minutes`** (RDS continuous Point-in-Time Recovery archives PostgreSQL WAL logs to S3 approximately every 5 minutes) |
| **Target RTO** | **`<= 60 minutes`** (database restore + ECS secret update/redeploy; full security clean-room rebuild ~90–120 minutes) |
| **Complementary Docs** | [Enterprise DR Plan](../../operations/disaster-recovery-plan.md) · [DR Drill Procedures](../../operations/dr-drill-procedures.md) · [Emergency Data Loss](../emergency-data-loss.md) · [Emergency Security Breach](../emergency-security-breach.md) |
| **Multi-Region Scope Note** | The baseline `infrastructure/terraform/` stack is **single-region Multi-AZ**. Cross-region active-passive replication and automated Route 53 failover are planned for Wave 7; Scenario 2 documents the cold-standby snapshot-copy procedure. |

---

## Backup & Durability Inventory

| Asset | Backup Mechanism | Frequency / RPO | Retention | Encryption |
| --- | --- | --- | --- | --- |
| **RDS PostgreSQL** (`prod-product-value-system-rds`) | AWS automated backups + continuous WAL archive (PITR) | Daily base + ~5-minute WAL (`RPO <= 5 min`) | `14` days (`rds_backup_retention_days`, configurable up to `35`) | Customer-managed KMS (`alias/prod-product-value-system-data`) |
| **RDS Manual Verification Snapshots** | `.github/workflows/backup.yml` (nightly `02:00 UTC` + pre-migration manual trigger) | Daily / on-demand | `30` days (auto-pruned) | Same KMS key |
| **ElastiCache Redis** (`prod-product-value-system-redis`) | Daily automated snapshot (`03:00–04:00 UTC`) + Multi-AZ replication | Cache/ephemeral state; rebuildable from PostgreSQL | `7` days | KMS at rest + TLS 1.2+ in transit |
| **S3 Datasets & Audit Buckets** | S3 Versioning + Lifecycle (audit: 90d Glacier, 365d Deep Archive, 2555d expiration) | Continuous (11 nines regional durability) | 180d noncurrent (datasets); 7 years (audit) | SSE-KMS (`BucketKeyEnabled = true`) |
| **Terraform Remote State** | S3 Versioning (`product-value-system-terraform-state-<ACCOUNT_ID>`) | Every `terraform apply` | Versioned indefinitely (or bucket lifecycle) | SSE-AES256 + DynamoDB locking |
| **Container Images** | Amazon ECR immutable tags (`prod-product-value-system`) | Every merged release | Last `25` tagged images | SSE-KMS (`alias/prod-product-value-system-ecr`) |

---

## Scenario 1 — Database Corruption or Accidental Data Deletion

**Detection**: Application `5XX` errors referencing PostgreSQL integrity errors, missing rows in outcome/run tables, or audit chain verification failures (`POST /api/v1/audit/verify`).  
**Estimated RTO**: `20–35 minutes` | **Estimated RPO**: `<= 5 minutes` (PITR) or time since last manual snapshot.

### Step 1.1 — Quiesce Writes (Prevent Further Corruption)

```bash
export AWS_REGION="us-east-1"
export CLUSTER="prod-product-value-system"
export SERVICE="prod-product-value-system-service"
export DB_ID="prod-product-value-system-rds"

# Pause API write traffic while capturing an immutable forensic snapshot of current state
aws ecs update-service --cluster "${CLUSTER}" --service "${SERVICE}" --desired-count 0 >/dev/null
aws rds create-db-snapshot \
  --db-instance-identifier "${DB_ID}" \
  --db-snapshot-identifier "${DB_ID}-forensic-$(date -u +%Y%m%d-%H%M)" >/dev/null
```

### Step 1.2 — Restore via Point-in-Time Recovery (Preferred for `< 5 min` RPO)

Identify the latest restorable timestamp and pick a UTC instant strictly **before** the corrupting transaction:

```bash
aws rds describe-db-instances --db-instance-identifier "${DB_ID}" \
  --query 'DBInstances[0].LatestRestorableTime' --output text

RESTORE_TIME="2026-12-09T14:10:00Z"  # Replace with verified UTC timestamp prior to corruption
RESTORED_ID="${DB_ID}-restored"
SUBNET_GROUP="$(aws rds describe-db-instances --db-instance-identifier "${DB_ID}" --query 'DBInstances[0].DBSubnetGroup.DBSubnetGroupName' --output text)"
RDS_SG="$(aws rds describe-db-instances --db-instance-identifier "${DB_ID}" --query 'DBInstances[0].VpcSecurityGroups[0].VpcSecurityGroupId' --output text)"
PARAM_GROUP="$(aws rds describe-db-instances --db-instance-identifier "${DB_ID}" --query 'DBInstances[0].DBParameterGroups[0].DBParameterGroupName' --output text)"

aws rds restore-db-instance-to-point-in-time \
  --source-db-instance-identifier "${DB_ID}" \
  --target-db-instance-identifier "${RESTORED_ID}" \
  --restore-time "${RESTORE_TIME}" \
  --db-instance-class db.t3.medium \
  --db-subnet-group-name "${SUBNET_GROUP}" \
  --vpc-security-group-ids "${RDS_SG}" \
  --db-parameter-group-name "${PARAM_GROUP}" \
  --multi-az \
  --no-publicly-accessible \
  --copy-tags-to-snapshot

aws rds wait db-instance-available --db-instance-identifier "${RESTORED_ID}"
```

*(Alternative — restore from a named snapshot instead of PITR: list candidates via `aws rds describe-db-snapshots --db-instance-identifier "${DB_ID}" --query 'DBSnapshots[?Status==\`available\`].[DBSnapshotIdentifier,SnapshotCreateTime]' --output table`, then call `aws rds restore-db-instance-from-db-snapshot` with the same subnet group, security group, parameter group, `--multi-az`, and `--no-publicly-accessible` flags.)*

### Step 1.3 — Point Runtime Secret to Restored Endpoint & Re-Enable Service

```bash
NEW_ENDPOINT="$(aws rds describe-db-instances --db-instance-identifier "${RESTORED_ID}" \
  --query 'DBInstances[0].Endpoint.Address' --output text)"

# Preserve existing username/password/db from the current secret URL, swapping only the host
CURRENT_URL="$(aws secretsmanager get-secret-value --secret-id "product-value-system/prod/database-url" --query 'SecretString' --output text)"
UPDATED_URL="$(python3 -c 'import sys, urllib.parse as u; p = u.urlsplit(sys.argv[1]); auth = p.netloc.rsplit("@", 1)[0]; port = p.port or 5432; print(u.urlunsplit((p.scheme, f"{auth}@{sys.argv[2]}:{port}", p.path, p.query, p.fragment)))' "${CURRENT_URL}" "${NEW_ENDPOINT}")"

aws secretsmanager put-secret-value \
  --secret-id "product-value-system/prod/database-url" \
  --secret-string "${UPDATED_URL}" >/dev/null
unset CURRENT_URL UPDATED_URL

# Restore desired capacity and wait for healthy /health/ready probes
aws ecs update-service --cluster "${CLUSTER}" --service "${SERVICE}" \
  --desired-count 2 --force-new-deployment >/dev/null
aws ecs wait services-stable --cluster "${CLUSTER}" --services "${SERVICE}"
```

### Step 1.4 — Verify Integrity & Reconcile Terraform State

1. Confirm `GET /health/ready` returns `HTTP 200` and run Alembic verification (`alembic current`).
2. Verify row counts and HMAC audit-log hash chain integrity against `POST /api/v1/audit/verify`.
3. After stakeholder sign-off (wait at least 24 hours while retaining the forensic snapshot), rename the original corrupted DB (`${DB_ID}` → `${DB_ID}-corrupt-old`), rename `${RESTORED_ID}` → `${DB_ID}`, update `database-url` back to the canonical hostname, confirm `terraform plan` shows zero drift, and retire `${DB_ID}-corrupt-old`.

---

## Scenario 2 — Single-AZ vs. Full AWS Regional Outage

- **Single-AZ failure (automatic, RTO `~60–120s`, RPO `0`)**: Because ALB, ECS Fargate tasks, NAT Gateways (`single_nat_gateway = false`), RDS PostgreSQL (`rds_multi_az = true`), and ElastiCache Redis (`redis_num_cache_clusters >= 2`) all span two Availability Zones, AWS automatically drains the impaired AZ and promotes the synchronous RDS/Redis standby. Monitor alarms and verify running capacity recovers to `>= 2`.
- **Full regional outage (e.g., `us-east-1` control/data plane unavailable — cold standby)**:
  1. Confirm scope on the [AWS Health Dashboard](https://health.aws.amazon.com/health/status) and declare SEV-1.
  2. If cross-region automated snapshot copies have been pre-enabled to `us-west-2` (recommended hardening ahead of Wave 7 automated multi-region failover), provision the stack in `us-west-2`:
     ```bash
     ./scripts/setup-terraform-backend.sh prod-dr us-west-2
     cd infrastructure/terraform
     terraform init -backend-config=backend.hcl
     terraform apply -var="environment=prod" -var="aws_region=us-west-2" -var='availability_zones=["us-west-2a","us-west-2b"]'
     ```
  3. Restore the latest replicated KMS-encrypted snapshot in `us-west-2` using a destination region KMS key:
     ```bash
     aws rds restore-db-instance-from-db-snapshot \
       --region us-west-2 \
       --db-instance-identifier prod-product-value-system-rds-dr \
       --db-snapshot-identifier <replicated-snapshot-id> \
       --multi-az --no-publicly-accessible
     ```
  4. Push the release image to the `us-west-2` ECR repository, populate Secrets Manager entries in `us-west-2`, verify `GET /health/ready`, and update the Route 53 weighted/alias record (`TTL 60s`) to the `us-west-2` ALB DNS name.
  5. Note: In a strict single-region deployment without prior cross-region snapshot copy, **do not** lose state waiting blindly—if `us-east-1` snapshot copy APIs remain reachable, execute `aws rds copy-db-snapshot --source-region us-east-1 --region us-west-2 --kms-key-id <dest-kms-arn>` immediately; otherwise track AWS regional restoration and communicate ETA externally every 30 minutes.

---

## Scenario 3 — Accidental Infrastructure Deletion or Corrupted State

**Detection**: Missing ECS service, ALB, security group, or unexpected empty `terraform state list`.  
**Estimated RTO**: `20–30 minutes` (compute/network only; add ~20 minutes if RDS must be restored from final snapshot).

```bash
export STATE_BUCKET="product-value-system-terraform-state-$(aws sts get-caller-identity --query Account --output text)"
export STATE_KEY="ecs-prod/terraform.tfstate"

# 1. Inspect available S3 versions of the remote state if state corruption is suspected
aws s3api list-object-versions \
  --bucket "${STATE_BUCKET}" \
  --prefix "${STATE_KEY}" \
  --query 'Versions[0:10].[VersionId,LastModified,IsLatest,Size]' \
  --output table

# 2. Download a known-good historical version locally (read-only inspection before restore)
aws s3api get-object \
  --bucket "${STATE_BUCKET}" \
  --key "${STATE_KEY}" \
  --version-id "<GOOD_VERSION_ID>" \
  /tmp/recovered.tfstate

# 3. Push verified state only if remote state itself was corrupted
cd infrastructure/terraform
terraform state push /tmp/recovered.tfstate

# 4. Plan and recreate missing AWS resources declaratively
terraform plan -var-file=terraform.tfvars -out=tfplan.recover
terraform apply tfplan.recover
rm -f tfplan.recover /tmp/recovered.tfstate
```

If an S3-deleted object inside `datasets` must be restored, delete the S3 delete-marker version ID via `aws s3api delete-object --bucket <bucket> --key <key> --version-id <delete-marker-id>`.

---

## Scenario 4 — Security Breach or Compromised Credentials

**Detection**: Amazon GuardDuty high-severity finding, unexpected CloudTrail IAM calls, outbound egress anomalies in VPC Flow Logs, or leaked API key report. Also follow [Emergency Security Breach Runbook](../emergency-security-breach.md).  
**Estimated RTO**: `90–120 minutes` (full containment, forensic preservation, rotation, and clean redeploy).

1. **Contain Immediately (Preserve Evidence — Do NOT `terraform destroy` Before Forensics)**:
   - Revoke active IAM role sessions by attaching an inline `DateLessThan` `aws:TokenIssueTime` deny policy to any suspected IAM role; deactivate (before deleting) any compromised static user access key.
   - Restrict `aws_security_group.alb` ingress to the incident-response CIDR only (or scale ECS desired count to `0`).
   - Capture CloudTrail events, VPC Flow Logs, ECS container logs, and an encrypted RDS forensic snapshot into a locked security account bucket.
2. **Audit Scope**:
   ```bash
   aws cloudtrail lookup-events \
     --lookup-attributes AttributeKey=Username,AttributeValue="<SUSPECT_PRINCIPAL>" \
     --start-time "$(date -u -d '24 hours ago' +%Y-%m-%dT%H:%M:%SZ)" \
     --max-results 100 > /tmp/cloudtrail-audit.json
   ```
3. **Rotate Every Secret & Signing Key**:
   - Rotate OpenAI, Anthropic, and Gemini keys at each vendor console, then store the new values in Secrets Manager (`product-value-system/prod/*`).
   - Rotate the RDS master secret (`aws rds rotate-db-master-user-password` or Secrets Manager `rotate-secret`), update `database-url`.
   - Force a new Redis AUTH token (`terraform taint random_password.redis_auth_token` followed by apply, leveraging `auth_token_update_strategy = "ROTATE"`), then update `redis-url`.
   - Generate a fresh `audit-signing-key` (`openssl rand -hex 32`) and `metrics-api-key` (`openssl rand -hex 24`).
   - Rotate GitHub Actions environment tokens / webhook signing secrets (`PVS_GITHUB_WEBHOOK_SECRET`, `PVS_JIRA_WEBHOOK_SECRET`, `PVS_SLACK_SIGNING_SECRET`).
4. **Rebuild & Redeploy Clean Artifacts**:
   - Rebuild the container image from a verified signed commit on `main`, confirm clean Trivy scan, re-apply Terraform infrastructure from verified Git state, and run `--force-new-deployment` so zero pre-incident Fargate tasks remain active.
5. **Regulatory & User Notification**: Coordinate with Legal/Security if PII or GDPR-scoped data was exposed (72-hour GDPR Article 33 notification window).

---

## Quarterly Disaster Recovery Drill Protocol

Execute one non-production DR drill every calendar quarter (rotating across Scenarios 1, 3, and simulated Scenario 2):
1. Announce drill window and assign Incident Commander, Operator, and Scribe.
2. Start timer (`T0`) and trigger restore into an isolated sandbox/staging environment using **only** this written runbook.
3. Verify `GET /health/ready`, row counts, and `POST /api/v1/audit/verify`. Stop timer (`T1`).
4. Compute `RPO = T_incident - T_last_recovered_write` and `RTO = T1 - T0`.
5. Destroy temporary drill instances to avoid orphan cloud spend.
6. Record real results below and open PRs to fix any ambiguous step.

### DR Drill Execution Log

| Date (UTC) | Environment | Scenario | Target RPO / RTO | Achieved RPO / RTO | Status / Owner | Findings & Action Items |
| --- | --- | --- | --- | --- | --- | --- |
| *Pending Q1 drill* | `staging` | Scenario 1 — DB PITR Restore | `<= 15m` / `<= 60m` | *Not yet executed* | Scheduled (AI Platform SRE) | Initial baseline runbook authored in W2-04; execute first live drill right after clean AWS bootstrap. |

---

## Post-Incident Review

Complete a blameless postmortem within 48 hours of any real DR activation using [Postmortem Template](../../operations/postmortem-template.md), capturing detection/mitigation timeline, contributing root causes, RPO/RTO variance, follow-up Jira/GitHub tickets, and direct updates to this runbook.
