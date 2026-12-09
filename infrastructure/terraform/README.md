# AWS ECS Fargate Terraform Stack (W2-04)

Lean, single-region serverless container reference architecture for the **AI-Native Product Value System** (`Dockerfile` target `runtime`, non-root UID `10001`, port `8000`).

> For the enterprise Kubernetes topology (**AWS EKS** + Bedrock PrivateLink + Aurora pgvector + IRSA + External Secrets Operator + OpenTelemetry/Grafana/Prometheus), see [`deploy/terraform/`](../../deploy/terraform/README.md).

## Files

| File | Responsibility |
| --- | --- |
| `backend.tf` | Partial encrypted S3 + DynamoDB backend (`-backend-config=backend.hcl`) |
| `variables.tf` | Validated inputs with production HA and TLS defaults |
| `main.tf` | Providers (`terraform >= 1.5.0`, `aws ~> 5.70`), 3 rotating KMS keys, Secrets Manager shells, optional ACM/Route 53, HA `check` block |
| `vpc.tf` | 3-tier Multi-AZ VPC (public/private/isolated), NAT Gateways, locked default SG, isolated NACL, S3 Gateway endpoint, optional PrivateLink endpoints, VPC Flow Logs |
| `ecs.tf` | Immutable KMS-encrypted ECR, ECS Fargate cluster (Container Insights), API + Alembic migration task definitions (port `8000`, `urllib.request` liveness probe), rolling service with circuit-breaker rollback, CPU/Memory/ALB auto-scaling, TLS 1.3 ALB |
| `rds.tf` | RDS PostgreSQL 15 Multi-AZ (`gp3` autoscaling, KMS, AWS-managed master secret, `rds.force_ssl = 1`, PITR backups, Performance Insights, Enhanced Monitoring) |
| `elasticache.tf` | ElastiCache Redis 7 replication group (KMS at rest, required TLS in transit, Secrets Manager AUTH token, slow/engine logs) |
| `s3.tf` | Logs, golden datasets/artifacts, and 7-year compliance audit archive buckets (Block Public Access, versioning, TLS-only policy, encryption) |
| `iam.tf` | Least-privilege ECS execution/task roles (scoped S3/KMS/Bedrock), RDS monitoring, VPC Flow Logs, optional GitHub Actions OIDC deploy role |
| `cloudwatch.tf` | Encrypted log groups, SNS topic, 6-panel dashboard, 12 CloudWatch alarms, monthly AWS Budgets alert |
| `outputs.tf` | Interface Contract IC1 outputs for CI/CD and runbooks |

## Quick Usage

```bash
# 1. Bootstrap remote state (once per AWS account)
../../scripts/setup-terraform-backend.sh prod us-east-1

# 2. Prepare environment variable file (git-ignored)
cp terraform.tfvars.example terraform.tfvars

# 3. Validate, plan, and apply
terraform init -backend-config=backend.hcl
terraform fmt -check
terraform validate
terraform plan -var-file=terraform.tfvars -out=tfplan.binary
terraform apply tfplan.binary
```

Full step-by-step instructions: [`docs/DEPLOYMENT.md`](../../docs/DEPLOYMENT.md) and [`docs/runbooks/deployment/01-initial-deployment.md`](../../docs/runbooks/deployment/01-initial-deployment.md).
