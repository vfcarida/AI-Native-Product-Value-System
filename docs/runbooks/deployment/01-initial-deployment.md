# Runbook 01 — Initial AWS Deployment (ECS Fargate)

| Metadata | Value |
| --- | --- |
| **Owner** | AI Platform SRE |
| **Stack** | AWS ECS Fargate + ALB (TLS 1.3) + RDS PostgreSQL 15 + ElastiCache Redis 7 + S3 (`infrastructure/terraform/`) |
| **Target Duration** | ~25–30 minutes (automated Terraform + container rollout) |
| **RPO / RTO** | N/A (greenfield provisioning) |
| **Runtime Image** | Multi-stage `Dockerfile` target `runtime` (non-root user `pvs` UID/GID `10001`, TCP port `8000`) |
| **Alternative Topology** | For enterprise **AWS EKS** + Bedrock PrivateLink + Aurora pgvector + IRSA + ESO, follow [EKS Bootstrap and Deploy Guide](../../operations/eks-bootstrap-and-deploy.md) |
| **Validation Status** | Pending execution on a clean AWS account (`terraform` CLI and live AWS credentials absent in local authoring environment) |

---

## Prerequisites

1. **AWS Account Access**: Clean AWS account (or isolated environment account) with an IAM Identity Center (SSO) administrator session for initial bootstrap. Avoid creating long-lived static root or administrator IAM access keys in production.
2. **Local Tooling**:
   - AWS CLI `2.15+` (`aws --version`)
   - Terraform `1.5+` (CI pins `1.9.8`, `terraform --version`)
   - Docker `24.0+` (`docker --version`)
   - `jq` `1.6+` and OpenSSL (`jq --version`)
   - Optional: GitHub CLI `2.40+` (`gh --version`) for triggering workflows from the terminal
3. **TLS Certificate or Domain**: Either an existing AWS Certificate Manager (ACM) certificate ARN in the target region **or** a Route 53 hosted zone ID plus domain name so Terraform can issue and DNS-validate a certificate automatically. Without TLS configured, the ALB HTTP listener safely responds `HTTP 426 Upgrade Required` rather than serving unencrypted plaintext traffic.
4. **LLM Provider Credentials**: Obtain API keys only for the providers you plan to activate (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`). AWS Bedrock invokes foundation models via the ECS task IAM role with zero static keys.
5. **AWS Account Service Quotas**: Confirm regional headroom for at least 1 VPC (default 5), 20 Fargate vCPUs, 2 Multi-AZ NAT Gateways (2 Elastic IPs), 1 RDS PostgreSQL Multi-AZ instance, and 2 ElastiCache Redis nodes.

---

## Step 1 — Authenticate & Bootstrap Terraform Remote State (5 minutes)

### 1.1 Authenticate AWS CLI (Recommended: AWS SSO / Assumed Role)

```bash
aws sso login --profile pvs-prod-admin
export AWS_PROFILE="pvs-prod-admin"
export AWS_REGION="us-east-1"
aws sts get-caller-identity
```

Confirm the returned `Account` ID matches the intended target account before modifying any resource.

### 1.2 Create the Encrypted S3 State Bucket and DynamoDB Lock Table

Run the idempotent bootstrap script from the repository root:

```bash
chmod +x scripts/setup-terraform-backend.sh
./scripts/setup-terraform-backend.sh prod us-east-1
```

This script performs five hardened setup actions:
1. Creates `product-value-system-terraform-state-<ACCOUNT_ID>` (or reuses it if already present).
2. Enables all four S3 Block Public Access flags.
3. Turns on S3 bucket versioning (enables rollback of corrupted state files).
4. Configures default server-side encryption with Bucket Keys and enforces a TLS-only bucket policy (`aws:SecureTransport = false` denied).
5. Provisions a `PAY_PER_REQUEST`, SSE-encrypted DynamoDB table `product-value-system-terraform-lock` and writes the git-ignored file `infrastructure/terraform/backend.hcl`.

### 1.3 Register the GitHub Actions OIDC Provider (Once per AWS Account)

If the account does not yet trust GitHub OIDC (`token.actions.githubusercontent.com`), register it so `.github/workflows/deploy.yml`, `rollback.yml`, `backup.yml`, and `infrastructure.yml` run with short-lived federated tokens instead of static IAM keys:

```bash
aws iam create-open-id-connect-provider \
  --url https://token.actions.githubusercontent.com \
  --client-id-list sts.amazonaws.com
```

---

## Step 2 — Configure Terraform Variables (3 minutes)

Copy the tracked template into a local git-ignored file:

```bash
cp infrastructure/terraform/terraform.tfvars.example infrastructure/terraform/terraform.tfvars
```

Edit `infrastructure/terraform/terraform.tfvars` and verify:
- `environment = "prod"` (use `"staging"` with `single_nat_gateway = true` and `enable_deletion_protection = false` for non-production validation).
- `aws_region = "us-east-1"` and at least two `availability_zones`.
- `domain_name` + `route53_zone_id` **or** `certificate_arn` for HTTPS TLS 1.3 termination.
- `container_image_tag` set to the release tag or commit SHA you will push in Step 4 (for example `v4.10.0`).
- `alarm_email` set to your on-call distribution list and `monthly_budget_usd` set to your target guardrail (default `600`).
- `github_repository` set to `<org>/AI-Native-Product-Value-System` to create the scoped OIDC deployment role automatically.

> **Never place API keys, tokens, or database credentials inside `terraform.tfvars`.** Terraform only creates encrypted empty Secrets Manager containers; values are injected out-of-band in Step 4.

---

## Step 3 — Provision AWS Infrastructure with Terraform (10 minutes)

```bash
cd infrastructure/terraform
terraform init -backend-config=backend.hcl
terraform fmt -check
terraform validate
terraform plan -var-file=terraform.tfvars -out=tfplan.binary
```

Carefully review the plan output before applying. Expected core resource groups:
- **VPC (`vpc.tf`)**: 3-tier Multi-AZ topology (`public`, `private`, `isolated` subnets), locked default security group, isolated data-tier NACL, S3 Gateway VPC endpoint, NAT Gateways, and KMS-encrypted VPC Flow Logs.
- **Security & KMS (`main.tf`, `iam.tf`)**: 3 customer-managed KMS keys with annual rotation (`logs`, `data`, `ecr`), 7 Secrets Manager shells, ECS execution/task roles, RDS monitoring role, VPC Flow Logs role, and optional GitHub OIDC deploy role.
- **Compute & Ingress (`ecs.tf`)**: KMS-encrypted immutable ECR repository, ECS Fargate cluster with Container Insights, API and Alembic migration task definitions (port `8000`, non-root `10001:10001`, read-only root filesystem, Python `urllib.request` liveness probe), ALB with TLS 1.3 policy (`ELBSecurityPolicy-TLS13-1-2-2021-06`), target group probing `/health/ready`, circuit-breaker ECS service, and 3 Application Auto Scaling policies (CPU, memory, ALB request count).
- **Data & Storage (`rds.tf`, `elasticache.tf`, `s3.tf`)**: RDS PostgreSQL 15 Multi-AZ (`gp3` autoscaling `100–500 GiB`, `rds.force_ssl = 1`, `manage_master_user_password = true`), ElastiCache Redis 7 replication group (KMS at rest, required TLS in transit, rotated AUTH token in Secrets Manager), and 3 hardened S3 buckets (`logs`, `datasets`, `audit`).
- **Observability & Budgets (`cloudwatch.tf`)**: 4 encrypted log groups, encrypted SNS alert topic, 6-panel CloudWatch overview dashboard, 12 CloudWatch alarms, and monthly AWS Budgets alert at 80% actual / 100% forecasted spend.

Apply the reviewed binary plan:

```bash
terraform apply tfplan.binary
rm -f tfplan.binary
```

Capture key outputs into shell variables for subsequent steps:

```bash
export ECR_URL="$(terraform output -raw ecr_repository_url)"
export CLUSTER_NAME="$(terraform output -raw ecs_cluster_name)"
export SERVICE_NAME="$(terraform output -raw ecs_service_name)"
export MIGRATION_TD="$(terraform output -raw migration_task_definition_arn)"
export ALB_DNS="$(terraform output -raw load_balancer_dns)"
export RDS_ENDPOINT="$(terraform output -raw rds_endpoint)"
export RDS_DB="$(terraform output -raw rds_database_name)"
export RDS_MASTER_SECRET="$(terraform output -raw rds_master_user_secret_arn)"
export REDIS_ENDPOINT="$(terraform output -raw redis_endpoint)"
export REDIS_AUTH_SECRET="$(terraform output -raw redis_auth_token_secret_arn)"
export PRIVATE_SUBNETS="$(terraform output -json private_subnet_ids | jq -r 'join(",")')"
export ECS_SG="$(terraform output -raw ecs_tasks_security_group_id)"
export SNS_TOPIC_ARN="$(terraform output -raw sns_alerts_topic_arn)"
export DEPLOY_ROLE_ARN="$(terraform output -raw github_oidc_deploy_role_arn)"
cd ../..
```

---

## Step 4 — Populate Runtime Secrets & Push Container Image (6 minutes)

### 4.1 Build and Push the Hardened Runtime Image to Amazon ECR

Note that the ECR repository defaults to `IMMUTABLE` tags (`var.ecr_image_tag_mutability = "IMMUTABLE"`). Tag every image with its immutable Git release tag or full commit SHA matching `container_image_tag`:

```bash
export IMAGE_TAG="v4.10.0"
export ECR_REGISTRY="${ECR_URL%/*}"

aws ecr get-login-password --region "${AWS_REGION}" \
  | docker login --username AWS --password-stdin "${ECR_REGISTRY}"

docker build --target runtime -t "${ECR_URL}:${IMAGE_TAG}" .
docker push "${ECR_URL}:${IMAGE_TAG}"
```

### 4.2 Populate AWS Secrets Manager Values (Out-of-Band, No Shell History Leaks)

Derive `DATABASE_URL` and `REDIS_URL` directly from the AWS-managed secrets without printing secret plaintext to terminal logs:

```bash
DB_USER="$(aws secretsmanager get-secret-value --secret-id "${RDS_MASTER_SECRET}" --query 'SecretString' --output text | jq -r '.username')"
DB_PASS="$(aws secretsmanager get-secret-value --secret-id "${RDS_MASTER_SECRET}" --query 'SecretString' --output text | jq -r '.password')"
REDIS_TOKEN="$(aws secretsmanager get-secret-value --secret-id "${REDIS_AUTH_SECRET}" --query 'SecretString' --output text)"

aws secretsmanager put-secret-value \
  --secret-id "product-value-system/prod/database-url" \
  --secret-string "postgresql://${DB_USER}:${DB_PASS}@${RDS_ENDPOINT}/${RDS_DB}?sslmode=require" >/dev/null

aws secretsmanager put-secret-value \
  --secret-id "product-value-system/prod/redis-url" \
  --secret-string "rediss://:${REDIS_TOKEN}@${REDIS_ENDPOINT}:6379/0" >/dev/null

aws secretsmanager put-secret-value \
  --secret-id "product-value-system/prod/audit-signing-key" \
  --secret-string "$(openssl rand -hex 32)" >/dev/null

aws secretsmanager put-secret-value \
  --secret-id "product-value-system/prod/metrics-api-key" \
  --secret-string "$(openssl rand -hex 24)" >/dev/null

unset DB_USER DB_PASS REDIS_TOKEN
```

Enter LLM API keys interactively (enter `disabled` for any provider not enabled):

```bash
for key_name in openai-api-key anthropic-api-key gemini-api-key; do
  read -rsp "Enter secret value for product-value-system/prod/${key_name}: " secret_val && echo
  aws secretsmanager put-secret-value \
    --secret-id "product-value-system/prod/${key_name}" \
    --secret-string "${secret_val}" >/dev/null
  unset secret_val
done
```

---

## Step 5 — Run Database Migrations & Start ECS Service (4 minutes)

Run the dedicated one-shot Alembic migration task inside the private VPC subnets before serving production traffic:

```bash
MIG_TASK_ARN="$(aws ecs run-task \
  --cluster "${CLUSTER_NAME}" \
  --launch-type FARGATE \
  --task-definition "${MIGRATION_TD}" \
  --network-configuration "awsvpcConfiguration={subnets=[${PRIVATE_SUBNETS}],securityGroups=[${ECS_SG}],assignPublicIp=DISABLED}" \
  --query 'tasks[0].taskArn' \
  --output text)"

aws ecs wait tasks-stopped --cluster "${CLUSTER_NAME}" --tasks "${MIG_TASK_ARN}"
aws ecs describe-tasks --cluster "${CLUSTER_NAME}" --tasks "${MIG_TASK_ARN}" \
  --query 'tasks[0].containers[0].{Name:name,ExitCode:exitCode,Reason:reason}'
```

Confirm `ExitCode` is `0`. Then force a fresh ECS deployment so tasks pick up the newly populated secrets and pushed image:

```bash
aws ecs update-service \
  --cluster "${CLUSTER_NAME}" \
  --service "${SERVICE_NAME}" \
  --force-new-deployment >/dev/null

aws ecs wait services-stable \
  --cluster "${CLUSTER_NAME}" \
  --services "${SERVICE_NAME}"
```

---

## Step 6 — Verify Health, Smoke Endpoints & Alerting (3 minutes)

Set `SERVICE_URL` to your configured custom domain (`https://pvs.example.com`) or `https://${ALB_DNS}`:

```bash
export SERVICE_URL="https://${ALB_DNS}"

# 1. Confirm ECS service desired == running across both AZs
aws ecs describe-services --cluster "${CLUSTER_NAME}" --services "${SERVICE_NAME}" \
  --query 'services[0].{Status:status,Running:runningCount,Desired:desiredCount,Pending:pendingCount}'

# 2. Liveness & readiness probes (port 8000 behind TLS 1.3 ALB)
curl -fsS "${SERVICE_URL}/health/live" | jq .
curl -fsS "${SERVICE_URL}/health/ready" | jq .

# 3. Operational & protocol smoke checks (real Control Plane routes)
curl -fsS "${SERVICE_URL}/slos" | jq .
curl -fsS "${SERVICE_URL}/.well-known/agent.json" | jq '{name, version}'

# 4. Confirm CloudWatch alarms are registered (12 alarms expected)
aws cloudwatch describe-alarms --alarm-name-prefix "${CLUSTER_NAME}" \
  --query 'MetricAlarms[].[AlarmName,StateValue]' --output table
```

Confirm the pending email confirmation link delivered by AWS SNS for `alarm_email`.

### Configure GitHub Actions Repository Variables

In **GitHub → Settings → Secrets and variables → Actions**:
- **Variables**: `AWS_REGION`, `AWS_ECS_DEPLOY_ROLE_ARN` (`${DEPLOY_ROLE_ARN}`), `AWS_ECS_TF_ROLE_ARN`, `TF_STATE_BUCKET`, `TF_STATE_LOCK_TABLE`, and optionally `ECS_SERVICE_BASE_URL` (your HTTPS FQDN).
- **Environments**: Create `staging` and `production-ecs` (enable **Required reviewers** on `production-ecs`).
- **Optional Secret**: `SLACK_WEBHOOK_URL` for deploy, rollback, and backup failure notifications.

---

## Post-Deployment Checklist

- [ ] Remote state stored in encrypted, versioned S3 bucket with DynamoDB lock table (`backend.hcl` NOT committed)
- [ ] `ECS` service `ACTIVE` with `runningCount == desiredCount >= 2` across at least 2 Availability Zones
- [ ] One-shot Alembic migration task exited with status `0`
- [ ] `GET /health/live` and `GET /health/ready` return `HTTP 200` over HTTPS (TLS 1.3); HTTP port 80 redirects `301` → `443`
- [ ] `GET /slos` and `GET /.well-known/agent.json` respond with valid JSON
- [ ] All 12 CloudWatch alarms exist and settle into `OK` state
- [ ] SNS alert subscription confirmed and AWS Budgets monthly alert visible
- [ ] Complete [Runbook 06 — Security Hardening](06-security-hardening.md) and `./scripts/validate-cis-benchmark.sh prod us-east-1`
- [ ] Review repository-wide release checklist in [Deployment Checklist](../deployment-checklist.md)

---

## Next Steps

1. Harden account-level security controls using [06-security-hardening.md](06-security-hardening.md).
2. Wire Slack/PagerDuty receivers using [monitoring-setup.md](monitoring-setup.md).
3. Review upgrade and rollback flows in [02-upgrade-deployment.md](02-upgrade-deployment.md) and [03-rollback-deployment.md](03-rollback-deployment.md).
4. Schedule the first quarterly DR drill using [04-disaster-recovery.md](04-disaster-recovery.md).
