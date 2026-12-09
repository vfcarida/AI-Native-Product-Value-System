# Comprehensive Deployment Guide — AI-Native Product Value System

This guide is the unified operational entry point for provisioning, deploying, upgrading, rolling back, scaling, hardening, monitoring, and recovering the **AI-Native Product Value System** on AWS.

---

## Table of Contents

1. [Choosing a Deployment Topology (ECS Fargate vs. EKS)](#1-choosing-a-deployment-topology-ecs-fargate-vs-eks)
2. [ECS Fargate Architecture Overview](#2-ecs-fargate-architecture-overview)
3. [Prerequisites & GitHub Actions Setup](#3-prerequisites--github-actions-setup)
4. [Quick Start (~30 Minutes Automated)](#4-quick-start-30-minutes-automated)
5. [Runbook Directory & Lifecycle Procedures](#5-runbook-directory--lifecycle-procedures)
6. [Application Interface Contracts (IC1 / IC2 / IC3)](#6-application-interface-contracts-ic1--ic2--ic3)
7. [CI/CD Automation Workflows](#7-cicd-automation-workflows)
8. [Monitoring, Alerting & AI Quality Gates](#8-monitoring-alerting--ai-quality-gates)
9. [Baseline Monthly AWS Cost Estimate](#9-baseline-monthly-aws-cost-estimate)
10. [Quick Troubleshooting & Escalation](#10-quick-troubleshooting--escalation)
11. [Current Validation Status](#11-current-validation-status)

---

## 1. Choosing a Deployment Topology (ECS Fargate vs. EKS)

The repository maintains **two complementary, 100% Infrastructure-as-Code AWS stacks** serving the same hardened multi-stage container image (`Dockerfile` target `runtime`, Python 3.12, non-root UID/GID `10001`, TCP port **`8000`**):

| Dimension | **AWS ECS Fargate (This Guide — W2-04)** | **AWS EKS Production (Existing Enterprise Stack)** |
| --- | --- | --- |
| **IaC Location** | [`infrastructure/terraform/`](../infrastructure/terraform/README.md) | [`deploy/terraform/`](../deploy/terraform/README.md) + [`deploy/helm/`](../deploy/helm/product-value-system/README.md) |
| **CI/CD Workflows** | `infrastructure.yml`, `deploy.yml`, `rollback.yml`, `backup.yml` | `terraform-eks-cd.yml`, `deploy-hardened.yml` |
| **Primary Compute** | Serverless ECS Fargate (`2–10` tasks, no node patching) | Managed EKS node groups (API, worker, web portal) |
| **Database** | RDS PostgreSQL 15 Multi-AZ (`gp3` 100–500 GiB) | Amazon Aurora PostgreSQL (`pgvector`) |
| **Cache** | ElastiCache Redis 7 replication group (TLS + AUTH) | ElastiCache Redis replication group |
| **Secrets Injection** | AWS Secrets Manager native ECS integration | IRSA + External Secrets Operator (ESO) / Vault |
| **Observability** | CloudWatch Logs, Container Insights, 6-panel dashboard, 12 alarms | OpenTelemetry Collector + Prometheus + Grafana + Jaeger |
| **Best Fit** | Fast greenfield launch (`< 30 min`), minimal SRE overhead, single-region API control plane | Regulated enterprise networks requiring mandatory Bedrock PrivateLink, Kubernetes CRDs, sandbox isolation, and full OTel stack |
| **Detailed Guide** | [Runbook 01 — Initial Deployment](runbooks/deployment/01-initial-deployment.md) | [EKS Bootstrap & Deploy Guide](operations/eks-bootstrap-and-deploy.md) |

---

## 2. ECS Fargate Architecture Overview

### Technology Stack
- **Edge & TLS**: Application Load Balancer (HTTP/2, `drop_invalid_header_fields = true`, access logs to S3, TLS 1.3 via `ELBSecurityPolicy-TLS13-1-2-2021-06`, HTTP `80 → 443` `301` redirect) with optional Route 53 alias and ACM DNS-validated certificate.
- **Compute**: Amazon ECS Fargate (`X86_64`, Linux, Container Insights enabled) running immutable KMS-encrypted images from Amazon ECR (`scan_on_push = true`, 25-image rollback retention). Each task runs read-only root filesystem, UID/GID `10001`, dropped Linux capabilities (`ALL`), Python `urllib.request` liveness probe (`/health/live`), and graceful `30s` shutdown draining.
- **Database**: Amazon RDS PostgreSQL 15 Multi-AZ (`db.t3.medium` default) in isolated subnets (`publicly_accessible = false`), KMS encryption, AWS-managed master secret in Secrets Manager (`manage_master_user_password = true`, zero password stored in Terraform state), `rds.force_ssl = 1`, `14`-day PITR backups (~5-minute RPO), Performance Insights, and Enhanced Monitoring.
- **Cache**: Amazon ElastiCache Redis 7 replication group (`cache.t3.medium`, Multi-AZ automatic failover when `num_cache_clusters >= 2`), KMS encryption at rest, mandatory TLS in transit, and rotated 40-character AUTH token in Secrets Manager.
- **Object Storage**: Three hardened S3 buckets (`logs`, `datasets`, `audit`) enforcing Block Public Access, versioning, `BucketOwnerEnforced`, encryption (SSE-KMS on `datasets`/`audit`), server access logging, TLS-only bucket policies, and 7-year Glacier/Deep Archive retention for signed compliance audit trails.
- **LLM Providers**: Pluggable adapters supporting AWS Bedrock (native IAM task role, zero static keys), OpenAI, Anthropic Claude, Google Gemini, Azure OpenAI, and Ollama.
- **Observability & Budgets**: Four KMS-encrypted CloudWatch Log Groups, encrypted SNS alert topic, 6-panel CloudWatch overview dashboard, 12 actionable metric alarms, and monthly AWS Budgets alert (`80%` actual / `100%` forecasted).

### High-Level Topology

```text
                       ┌──────────────────────────┐
                       │   Route 53 + ACM (TLS)   │
                       └────────────┬─────────────┘
                                    │ HTTPS :443 (TLS 1.3)
                       ┌────────────▼─────────────┐
                       │ Application Load Balancer│  Public Subnets
                       │  (10.0.1.0/24, 10.0.2.0) │  + Multi-AZ NAT GWs
                       └────────────┬─────────────┘
                                    │ HTTP :8000 (/health/ready)
                 ┌──────────────────┼──────────────────┐
                 ▼                  ▼                  ▼
          ┌─────────────┐    ┌─────────────┐    ┌─────────────┐
          │  ECS Task 1 │    │  ECS Task 2 │    │  ECS Task N │  Private Subnets
          │  pvs:10001  │    │  pvs:10001  │    │  (max 10)   │  (10.0.10.0/24,
          │  port 8000  │    │  port 8000  │    │ Auto-Scaled │   10.0.11.0/24)
          └──────┬──────┘    └──────┬──────┘    └──────┬──────┘
                 │                  │                  │
     ┌───────────┼──────────────────┼──────────────────┼───────────┐
     ▼           ▼                  ▼                  ▼           ▼
┌─────────┐ ┌─────────┐      ┌────────────┐     ┌───────────┐ ┌──────────┐
│   RDS   │ │  Redis  │      │ S3 Gateway │     │  Secrets  │ │   LLM    │
│ PG 15   │ │  TLS 7  │      │  Endpoint  │     │  Manager  │ │ Bedrock /│
│Multi-AZ │ │Multi-AZ │      │logs/data/  │     │  + KMS    │ │ External │
│  :5432  │ │  :6379  │      │   audit    │     │           │ │   APIs   │
└─────────┘ └─────────┘      └────────────┘     └───────────┘ └──────────┘
  Isolated Subnets (NACL,
  zero Internet/NAT route:
  10.0.20.0/24, 10.0.21.0/24)
```

### Network Segmentation (3-Tier VPC `10.0.0.0/16`)
- **Public subnets** (`cidrsubnet(vpc_cidr, 8, 1..N)`): Host the internet-facing ALB (omitted when `alb_internal = true`) and Multi-AZ NAT Gateways (`single_nat_gateway = false` in prod). `map_public_ip_on_launch = false`.
- **Private subnets** (`cidrsubnet(vpc_cidr, 8, 10..10+N-1)`): Host ECS Fargate API tasks and one-shot Alembic migration tasks (`assign_public_ip = false`). S3 traffic stays internal via a free Gateway VPC Endpoint; set `enable_interface_endpoints = true` for PrivateLink routing to Bedrock Runtime, ECR, CloudWatch Logs, and Secrets Manager.
- **Isolated subnets** (`cidrsubnet(vpc_cidr, 8, 20..20+N-1)`): Host RDS PostgreSQL and ElastiCache Redis with **zero default route** to the Internet Gateway or NAT Gateway, guarded by chained Security Groups and a restrictive Network ACL allowing only TCP `5432`/`6379` inside the VPC CIDR.

---

## 3. Prerequisites & GitHub Actions Setup

### Local Operator Tools
- **AWS CLI `2.15+`**: `aws --version` (authenticate via IAM Identity Center / SSO; avoid long-lived IAM user keys).
- **Terraform `1.5+`** (CI pins `1.9.8`): `terraform --version`.
- **Docker `24.0+`**: `docker --version`.
- **GitHub CLI `2.40+`** (optional): `gh --version`.
- **`jq` `1.6+` and OpenSSL**: JSON inspection and 256-bit key generation.

### AWS Account Requirements
- Dedicated AWS account per isolation boundary (`staging` / `prod`) with GitHub OIDC provider registered (`https://token.actions.githubusercontent.com`, audience `sts.amazonaws.com`).
- Either an existing regional ACM certificate ARN (`certificate_arn`) or a Route 53 hosted zone (`domain_name` + `route53_zone_id`).
- Bedrock model access enabled in the chosen region if invoking Claude, Nova, or Llama on AWS Bedrock, plus optional external API keys for OpenAI, Anthropic, or Gemini.

### GitHub Repository Variables, Environments & Optional Secrets

Configure under **Settings → Secrets and variables → Actions**:

| Kind | Name | Required | Purpose |
| --- | --- | --- | --- |
| Variable | `AWS_REGION` | Yes | Target AWS region (defaults to `us-east-1` if omitted) |
| Variable | `TF_STATE_BUCKET` | For `infrastructure.yml` | S3 bucket created by `scripts/setup-terraform-backend.sh` |
| Variable | `TF_STATE_LOCK_TABLE` | For `infrastructure.yml` | DynamoDB table (`product-value-system-terraform-lock`) |
| Variable | `AWS_ECS_TF_ROLE_ARN` | For `infrastructure.yml` | OIDC IAM role assumed for `terraform plan` (and apply if split role unset) |
| Variable | `AWS_ECS_TF_APPLY_ROLE_ARN` | Recommended | Dedicated OIDC IAM role scoped to manual-approved `terraform apply` |
| Variable | `AWS_ECS_DEPLOY_ROLE_ARN` | For `deploy.yml` / `rollback.yml` | OIDC IAM role exported by `output.github_oidc_deploy_role_arn` |
| Variable | `AWS_BACKUP_ROLE_ARN` | Optional | Separate OIDC role for `backup.yml` (falls back to `AWS_ECS_DEPLOY_ROLE_ARN`) |
| Variable | `ECS_SERVICE_BASE_URL` | Recommended | Canonical HTTPS base URL (e.g., `https://pvs.example.com`) probed during smoke checks |
| Environment | `staging` / `production-ecs` | Yes | Enable **Required reviewers** and branch protection on `production-ecs` |
| Secret | `SLACK_WEBHOOK_URL` | Optional | Incoming webhook for deploy, rollback, and backup failure alerts |

> None of the four W2-04 workflows rely on static `AWS_ACCESS_KEY_ID` or `AWS_SECRET_ACCESS_KEY` secrets. Unconfigured forks or clean clones safely skip AWS plan/deploy jobs while still validating `terraform fmt` and `terraform validate` at `$0`.

---

## 4. Quick Start (~30 Minutes Automated)

```bash
# 1. Authenticate AWS CLI via SSO / assumed role
aws sso login --profile pvs-prod-admin
export AWS_PROFILE="pvs-prod-admin"
export AWS_REGION="us-east-1"

# 2. Bootstrap encrypted, versioned S3 Terraform state + DynamoDB lock table
./scripts/setup-terraform-backend.sh prod us-east-1

# 3. Copy and edit environment variables (git-ignored — NO secrets in .tfvars)
cp infrastructure/terraform/terraform.tfvars.example infrastructure/terraform/terraform.tfvars

# 4. Validate and apply infrastructure (~10 min)
cd infrastructure/terraform
terraform init -backend-config=backend.hcl
terraform validate
terraform plan -var-file=terraform.tfvars -out=tfplan.binary
terraform apply tfplan.binary
rm -f tfplan.binary

# 5. Build and push immutable runtime image (port 8000, non-root UID 10001)
export ECR_URL="$(terraform output -raw ecr_repository_url)"
cd ../..
aws ecr get-login-password --region "${AWS_REGION}" \
  | docker login --username AWS --password-stdin "${ECR_URL%/*}"
docker build --target runtime -t "${ECR_URL}:v4.10.0" .
docker push "${ECR_URL}:v4.10.0"

# 6. Populate the 7 Secrets Manager values out-of-band (see Runbook 01, Step 4.2)
# 7. Run one-shot Alembic migration task and force ECS rollout (see Runbook 01, Step 5)
# 8. Verify live endpoints & audit CIS controls
curl -fsS "https://<ALB_DNS_OR_DOMAIN>/health/ready"
./scripts/validate-cis-benchmark.sh prod us-east-1
```

---

## 5. Runbook Directory & Lifecycle Procedures

| Runbook | Purpose | Target SLA | Link |
| --- | --- | --- | --- |
| **01 — Initial Deployment** | Greenfield AWS account bootstrap, backend, Terraform, ECR, Secrets Manager, Alembic, smoke checks | `< 30 min` | [01-initial-deployment.md](runbooks/deployment/01-initial-deployment.md) |
| **02 — Upgrade Deployment** | Pre-upgrade checks, expand-and-contract migrations, zero-downtime rolling rollout (`200%`/`100%`), Terraform updates | `< 10 min` | [02-upgrade-deployment.md](runbooks/deployment/02-upgrade-deployment.md) |
| **03 — Rollback Procedure** | Auto circuit-breaker verification, GitHub Actions `N-1` rollback, break-glass AWS CLI rollback, schema guidance | `< 5 min` | [03-rollback-deployment.md](runbooks/deployment/03-rollback-deployment.md) |
| **04 — Disaster Recovery** | DB PITR/snapshot restore, single-AZ vs. regional outage failover, state recovery, security breach containment, quarterly drill log | `RPO <= 15m` / `RTO <= 60m` | [04-disaster-recovery.md](runbooks/deployment/04-disaster-recovery.md) |
| **05 — Scaling & Capacity** | ECS target tracking (CPU/memory/requests), pre-warming, worker decoupling, RDS/Redis vertical scaling, scheduled off-peak saves | `2–20 min` | [05-scaling.md](runbooks/deployment/05-scaling.md) |
| **06 — Security Hardening** | Complete CIS AWS Foundations Benchmark v3.0 control matrix (automated TF vs. account bootstrap) & CLI validation | Pre-prod gate | [06-security-hardening.md](runbooks/deployment/06-security-hardening.md) |
| **Monitoring Setup** | Telemetry endpoints, 6-panel CloudWatch dashboard, 12 metric alarms, KMS log groups, Slack/PagerDuty/email routing | 5 min setup | [monitoring-setup.md](runbooks/deployment/monitoring-setup.md) |
| **Troubleshooting Guide** | Mermaid decision tree, 24 failure modes with exact fixes, CloudWatch Logs Insights queries, escalation matrix | Reduce MTTR | [troubleshooting.md](runbooks/deployment/troubleshooting.md) |

Additional repository operations guides remain authoritative for cross-cutting processes: [Deployment Process](operations/deployment-process.md), [Deployment Freeze Calendar](operations/deployment-freeze-calendar.md), [Enterprise DR Plan](operations/disaster-recovery-plan.md), [Security Policy](SECURITY.md), [Threat Model](THREAT_MODEL.md), and [FinOps Cost Management](COST_MANAGEMENT.md).

---

## 6. Application Interface Contracts (IC1 / IC2 / IC3)

### IC1 — Required Terraform Outputs (`infrastructure/terraform/outputs.tf`)
- **VPC**: `vpc_id`, `public_subnet_ids`, `private_subnet_ids`, `isolated_subnet_ids`, `ecs_tasks_security_group_id`
- **ECS / ECR / ALB**: `ecs_cluster_name`, `ecs_cluster_arn`, `ecs_service_name`, `task_definition_arn`, `migration_task_definition_arn`, `ecr_repository_url`, `load_balancer_dns`, `load_balancer_arn`
- **RDS**: `rds_identifier`, `rds_endpoint`, `rds_address`, `rds_port`, `rds_database_name`, `rds_master_user_secret_arn`
- **Redis**: `redis_endpoint`, `redis_reader_endpoint`, `redis_port`, `redis_auth_token_secret_arn`
- **S3**: `s3_bucket_logs`, `s3_bucket_datasets`, `s3_bucket_audit`
- **Ops / CI**: `app_secret_arns`, `sns_alerts_topic_arn`, `cloudwatch_dashboard_name`, `cloudwatch_log_group_ecs`, `github_oidc_deploy_role_arn`

### IC2 — Health & Readiness Endpoints (`src/product_value_system/api/health.py`)
- `GET /health` & `GET /health/live` — Liveness probe (`200 OK` when the Uvicorn event loop on port `8000` is responsive).
- `GET /ready` & `GET /health/ready` — Readiness probe (`200 OK` when PostgreSQL, sandbox, and LLM checks pass; `503 Service Unavailable` otherwise).
- `GET /health/startup` — Startup lifecycle gate.
- `GET /health/metrics-summary` — Live database connection pool telemetry.

### IC3 — Runtime Environment Variables & Secrets
- **Non-sensitive env vars** (injected by `ecs.tf`): `ENVIRONMENT`, `AWS_REGION`, `LOG_LEVEL`, `PVS_MODEL_PROVIDER`, `AWS_BEDROCK_ENABLED`, `BEDROCK_DEFAULT_MODEL`, `PVS_ALLOW_ANONYMOUS_DEV=false`, `AUDIT_S3_BUCKET`, `AUDIT_COLD_STORAGE_DAYS`, `BACKUP_S3_BUCKET`.
- **Secrets Manager ARNs** (injected as env secrets by ECS execution role): `DATABASE_URL` (`postgresql://...?sslmode=require`), `REDIS_URL` (`rediss://...`), `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `PVS_AUDIT_SIGNING_KEY`, `PVS_METRICS_API_KEY`.
- Full variable catalog: [Environment Variables Reference](reference/configuration/environment-variables.md) and `.env.example`.

---

## 7. CI/CD Automation Workflows

| Workflow | Trigger | Auth & Guards | Responsibilities |
| --- | --- | --- | --- |
| `.github/workflows/infrastructure.yml` | PR/push on `infrastructure/terraform/**`, manual dispatch | Offline validate (`$0`); OIDC for plan/apply; manual approval on `production-ecs` | `terraform fmt -check`, `terraform validate`, SHA-256-digested plan + idempotent PR comment (`<!-- pvs-ecs-tf-plan -->`), digest-verified `terraform apply` |
| `.github/workflows/deploy.yml` | Push on `main` (when `AWS_ECS_DEPLOY_ROLE_ARN` set) or manual dispatch | GitHub OIDC (`id-token: write`) + `production-ecs` approval | Build `Dockerfile --target runtime`, Trivy SARIF scan (`CRITICAL,HIGH`), push immutable SHA to ECR, run Alembic migration task, roll out ECS, verify `/health/live`, `/health/ready`, `/.well-known/agent.json`, and `/slos`, auto-rollback on failure |
| `.github/workflows/rollback.yml` | Manual `workflow_dispatch` with mandatory `reason` | GitHub OIDC + `production-ecs` approval | Revert ECS service to specified revision or previous `ACTIVE` (`N-1`), wait for stability, verify `/health/ready`, emit `GITHUB_STEP_SUMMARY` audit entry + optional Slack alert |
| `.github/workflows/backup.yml` | Nightly cron `02:00 UTC` (when role set) + manual dispatch | GitHub OIDC | Create tagged manual RDS snapshot, wait until `available`, prune workflow-created snapshots older than `retention_days` (default `30`), alert Slack on failure |

---

## 8. Monitoring, Alerting & AI Quality Gates

- **Infrastructure & API**: 6-panel CloudWatch dashboard (`<env>-product-value-system`), Container Insights, RDS Performance Insights, and 12 CloudWatch alarms plus AWS Budgets (`$600/mo` default) routed through KMS-encrypted SNS. Full setup: [monitoring-setup.md](runbooks/deployment/monitoring-setup.md).
- **SLOs**: Defined in [Production SLOs & Alerting](operations/slos.md) and surfaced at `GET /slos`.
- **Automated Quality & Contract Gates**:
  - [Golden Dataset Eval Gate (W2-01)](testing/eval-gate-integration.md) — 260 stratified interactions, 4 async judges, Yates chi-square regression gate (`>= 95%`).
  - [Real Integration Tests & VCR Replay (W2-02)](testing/real-integration-tests-guide.md) — 43 sanitized VCR.py cassettes and P50/P95/P99 latency benchmarks.
  - [Pact v3 Contract Tests (W2-03)](testing/contract-testing-guide.md) — 6 LLM adapters (`41` interactions), recursive breaking-change detection (`0%` false positives), compatibility matrix.

---

## 9. Baseline Monthly AWS Cost Estimate

Illustrative `us-east-1` on-demand estimates for the default **production Multi-AZ** profile (`terraform.tfvars.example`, excluding variable LLM API token usage):

| Component | Default Sizing | Est. Monthly Cost (USD) |
| --- | --- | ---: |
| **ECS Fargate** | 2 tasks × 1 vCPU × 2 GiB (730 h/mo) | ~$72 |
| **Application Load Balancer** | 1 ALB + ~10 LCU-hours/hr baseline | ~$35 |
| **NAT Gateways (Multi-AZ)** | 2 NAT GWs + ~100 GB processed *(~$40 less in staging with `single_nat_gateway = true`)* | ~$70 |
| **RDS PostgreSQL Multi-AZ** | `db.t3.medium` Multi-AZ + 100 GiB `gp3` + 100 GiB backup | ~$135 |
| **ElastiCache Redis Multi-AZ** | 2 × `cache.t3.medium` nodes *(~$50 with 1 node in staging)* | ~$100 |
| **KMS + Secrets Manager** | 3 CMKs ($3) + 8 secrets ($3.20) | ~$7 |
| **S3 Storage** | Access logs + datasets + audit archive (~100 GB mixed tiers) | ~$4 |
| **CloudWatch Logs / Metrics / Alarms** | Container Insights + ~25 GB logs/mo + 12 alarms + dashboard | ~$28 |
| **Data Transfer (internet egress)** | ~200 GB/mo outbound | ~$18 |
| **Estimated Baseline Total** | **Production Multi-AZ (on-demand)** | **~$469 / month** |

**Budget guardrail**: `aws_budgets_budget.monthly` alerts at `80%` actual ($480) and `100%` forecasted ($600). After 30 days of steady-state telemetry, 1-year Compute Savings Plans and RDS/ElastiCache Reserved Instances typically lower baseline spend by `30–40%`. Note that enabling `enable_interface_endpoints = true` adds ~$73/mo (`5 endpoints × 2 AZs × ~$7.30/mo`) while reducing NAT Gateway data-processing charges.

---

## 10. Quick Troubleshooting & Escalation

| Symptom | First Check | Detailed Section |
| --- | --- | --- |
| Task stopped with `unable to pull secrets` | Populate all 7 Secrets Manager values out-of-band | [Issue 2](runbooks/deployment/troubleshooting.md#issue-2--resourceinitializationerror-unable-to-pull-secrets) |
| ALB target unhealthy on port `8000` | Check `describe-target-health` & `GET /health/ready` logs | [Issue 4](runbooks/deployment/troubleshooting.md#issue-4--alb-targets-stuck-unhealthy-despite-task-running-http-503-or-timeout) |
| HTTP returns `426 Upgrade Required` | Supply `certificate_arn` or `domain_name` + `route53_zone_id` | [Issue 22](runbooks/deployment/troubleshooting.md#issue-22--http-requests-receive-http-426-upgrade-required-instead-of-301-redirect) |
| Alembic migration aborted rollout | Inspect `migrations/*` stream in CloudWatch Logs | [Issue 15](runbooks/deployment/troubleshooting.md#issue-15--alembic-migration-fails-mid-deploy-exitcode--0) |
| Upstream LLM `429` throttling | Inspect provider TPM quota / failover via `PVS_MODEL_PROVIDER=auto` | [Issue 10](runbooks/deployment/troubleshooting.md#issue-10--upstream-http-429-ratelimiterror--bedrock-throttlingexception) |
| Deploy stuck or 5XX spike `> 5%` | Run `gh workflow run rollback.yml -f environment=prod -f reason="..."` | [Runbook 03](runbooks/deployment/03-rollback-deployment.md) |

Full escalation matrix (L1 SRE → L2 Maintainers → L3 Security → External Support): [troubleshooting.md](runbooks/deployment/troubleshooting.md#escalation-matrix).

---

## 11. Current Validation Status

- **Completed in repository**: All Terraform HCL templates (`infrastructure/terraform/`), 4 GitHub Actions OIDC workflows, 2 idempotent bash helpers (`scripts/setup-terraform-backend.sh`, `scripts/validate-cis-benchmark.sh`), 8 deployment runbooks + this guide, YAML syntax checks, relative Markdown link validation, secret scans, and offline structural contract assertions (`tests/unit/test_deployment_artifacts.py`).
- **Pending live AWS account execution**: First-time `terraform validate`/`plan`/`apply` against a clean AWS account (`terraform` CLI and AWS credentials are not provisioned in the offline authoring host; `terraform fmt -check` and `terraform validate` run automatically on PR in `.github/workflows/infrastructure.yml`), end-to-end timed `< 30 min` bootstrap validation, live `./scripts/validate-cis-benchmark.sh` report, and Q1 staging DR drill recorded in [04-disaster-recovery.md](runbooks/deployment/04-disaster-recovery.md#dr-drill-execution-log).
