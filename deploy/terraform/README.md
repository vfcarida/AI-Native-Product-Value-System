# Terraform Infrastructure Modules — AWS EKS Internal Engineering Platform (v4.3.0)

Production-hardened, self-contained Terraform (`>= 1.8`, AWS Provider `~> 5.80`) modules provisioning the complete AWS infrastructure, **EKS Observability Stack** (OpenTelemetry Collector + Prometheus + Alertmanager + Grafana + Tempo), and **GitHub Actions OIDC CD** required by [deploy/helm/product-value-system/values-eks-production.yaml](../helm/product-value-system/values-eks-production.yaml) with **zero third-party registry dependencies** and **zero static secrets in Terraform state or GitHub Secrets**.

## Module Architecture

| Module | Path | Provisions |
|---|---|---|
| **VPC & PrivateLink** | [`modules/vpc-privatelink`](modules/vpc-privatelink) | 3-tier Multi-AZ VPC (`public`, `private`, `data`), NAT Gateways, CloudWatch Flow Logs, S3 Gateway Endpoint, and **PrivateLink Interface Endpoints** (`bedrock-runtime`, `secretsmanager`, `ecr.api`, `ecr.dkr`, `sts`, `logs`) |
| **Amazon EKS** | [`modules/eks`](modules/eks) | KMS-encrypted EKS control plane, OIDC IRSA provider, VPC CNI with native `NetworkPolicy`, **General NodeGroup** (`m6i/m6a`), and **Tainted Sandbox NodeGroup** (`pvs.io/sandbox=true:NoSchedule`, IMDSv2 `hop_limit = 1`) |
| **Aurora PostgreSQL + pgvector** | [`modules/aurora-pgvector`](modules/aurora-pgvector) | Multi-AZ Aurora PostgreSQL 16 Serverless v2, KMS encryption, `rds.force_ssl=1`, RDS-managed master secret (`manage_master_user_password = true`), SG locked to EKS nodes |
| **ElastiCache Redis 7** | [`modules/elasticache-redis`](modules/elasticache-redis) | Multi-AZ Redis 7 with automatic failover, TLS in transit + KMS at rest, generated AUTH token stored in Secrets Manager, SG locked to EKS nodes |
| **Least-Privilege IRSA** | [`modules/irsa`](modules/irsa) | OIDC-scoped IAM roles for **Bedrock** (`pvs-prod:pvs-product-value-system`, approved models only), **ESO** (scoped to runtime secret + CMK), and **AWS Load Balancer Controller** |
| **ESO & Sandbox Bootstrap** | [`modules/eso-bootstrap`](modules/eso-bootstrap) | Restricted PSS namespace (`pvs-prod`), ESO ServiceAccount, pinned External Secrets Operator Helm release, `gvisor` `RuntimeClass`, and ready-to-apply `SecretStore`/`ExternalSecret` YAML |
| **EKS Observability Stack** | [`modules/observability-eks`](modules/observability-eks) | Dedicated `observability` namespace, `kube-prometheus-stack` (Prometheus + Alertmanager + Grafana with KMS Secrets Manager admin credentials & cross-namespace `ServiceMonitor`/`PrometheusRule`/dashboard auto-discovery), **Grafana Tempo**, **OpenTelemetry Collector** (`otel-collector.observability.svc.cluster.local:4317`), zero-trust `NetworkPolicy`, and GenAI/Bedrock Grafana Dashboard |
| **GitHub Actions OIDC** | [`modules/github-oidc`](modules/github-oidc) | AWS IAM OIDC Identity Provider for `token.actions.githubusercontent.com` + separated **Read-Only Plan Role** (PRs & `main`) and **Environment-Locked Apply Role** (exclusively assumable from protected GitHub Environment `eks-production`) |

## Step 1 — One-Time Remote State & GitHub Actions OIDC Bootstrap

Run once to provision the KMS-encrypted S3 remote state bucket, DynamoDB lock table, and OIDC IAM roles (eliminating static `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` secrets):

```bash
cd deploy/terraform/environments/github-oidc-bootstrap
cp terraform.tfvars.example terraform.tfvars
# Edit github_org, github_repo, aws_region, name_prefix
terraform init
terraform apply

# Configure GitHub Repository / Environment Variables printed by Terraform
terraform output -raw gh_cli_setup_commands
```

In GitHub **Settings → Environments**:
1. Create environment `eks-production-plan` (optional branch protection; used for read-only plans).
2. Create protected environment **`eks-production`** with **Required Reviewers** (Platform / SRE owners) and restrict deployment branches to `main` only.

## Step 2 — Automated OIDC Terraform CD Pipeline (Recommended)

[`.github/workflows/terraform-eks-cd.yml`](../../.github/workflows/terraform-eks-cd.yml) enforces a 4-stage zero-trust pipeline:
1. **`terraform-validate`** — `terraform fmt -check`, `terraform validate` (both stacks), and PVS Hybrid ML secret scan (no AWS credentials).
2. **`terraform-plan`** — Assumes **Read-Only OIDC Plan Role**, generates `tfplan.binary`, computes a tamper-proof **SHA-256 digest**, uploads the artifact (3-day retention), and posts/updates a PR plan comment.
3. **`terraform-apply`** — Runs only on `push` to `main` or manual `workflow_dispatch` (`action=apply`), pauses for **Manual Approval** in GitHub Environment `eks-production`, enforces `scripts/deployment/check-freeze.sh`, assumes the **Environment-Locked OIDC Apply Role**, verifies the downloaded `tfplan.binary` matches the exact approved SHA-256 digest, and applies the plan.
4. **`verify-observability`** — Optional post-apply rollout check confirming `otel-collector`, `kube-prometheus-stack-grafana`, and `kube-prometheus-stack-operator` readiness in namespace `observability`.

## Step 3 — Manual Local Provisioning & Helm Deployment

```bash
cd deploy/terraform/environments/eks-production

# 1. Configure partial S3 backend and environment variables
cp backend.tf.example backend.hcl
cp terraform.tfvars.example terraform.tfvars
# Edit backend.hcl and terraform.tfvars with your AWS account, ACM cert ARN, and OIDC tenant

# 2. Initialize, validate, plan, and apply
terraform init -backend-config=backend.hcl
terraform fmt -check -recursive ../..
terraform validate
terraform plan -out tfplan
terraform apply tfplan

# 3. Configure kubectl for the new EKS cluster
aws eks update-kubeconfig --region us-east-1 --name "$(terraform output -raw cluster_name)"

# 4. Populate AWS Secrets Manager secret (`pvs/prod/runtime-secrets`) out-of-band
#    (See docs/operations/eks-bootstrap-and-deploy.md for the exact 12 keys & Aurora pvs_user SQL)

# 5. Apply External Secrets Operator SecretStore + ExternalSecret
terraform output -raw eso_manifests_yaml | kubectl apply -f -

# 6. Export generated Helm override values (includes IRSA, PrivateLink Bedrock, OTel endpoint & dashboards)
terraform output -raw helm_override_values_yaml > values-prod-override.yaml
helm upgrade --install pvs ../../../helm/product-value-system \
  --namespace pvs-prod --create-namespace \
  -f ../../../helm/product-value-system/values-eks-production.yaml \
  -f values-prod-override.yaml \
  --atomic --timeout 10m

# 7. Access Grafana (retrieve KMS-encrypted admin password from Secrets Manager)
aws secretsmanager get-secret-value \
  --secret-id "$(terraform output -raw grafana_admin_secret_arn)" \
  --query SecretString --output text
kubectl port-forward -n observability svc/kube-prometheus-stack-grafana 3001:80
```

## Security Invariants (Verified Automatically in CI & Pytest)
- **Zero Static Secrets Anywhere**: Zero AWS IAM user keys in GitHub Actions (pure OIDC federation), zero static DB/Grafana passwords in Terraform code (`manage_master_user_password = true`, `random_password` persisted KMS-encrypted in Secrets Manager), and runtime secrets synced exclusively via ESO.
- **Separation of Duties & Tamper-Proof Plans**: PRs only ever assume `ReadOnlyAccess` + state locking; the Apply Role trust policy strictly requires `token.actions.githubusercontent.com:sub == repo:<org>/<repo>:environment:eks-production`, and `terraform-apply` verifies the exact SHA-256 digest of the reviewed plan binary.
- **Zero Public Database/Cache/Endpoint Exposure**: Aurora (`5432`), Redis (`6379`), PrivateLink (`443`), and OpenTelemetry Collector (`4317`/`4318`) enforce strict VPC/namespace isolation with zero `0.0.0.0/0` ingress.
- **Defense-in-Depth Sandbox IMDS Blocking**: Launch templates enforce **IMDSv2** with `http_put_response_hop_limit = 1` on top of the Helm `pvs-sandboxes` `NetworkPolicy` blocking `169.254.169.254/32`.
- **Encryption Everywhere**: Dedicated Customer-Managed KMS Keys with annual rotation (`enable_key_rotation = true`) across S3 remote state, DynamoDB locks, EKS etcd secrets, EBS volumes, Aurora, ElastiCache, and Secrets Manager.

For full Day-1 onboarding and post-deploy verification steps, see [docs/operations/eks-bootstrap-and-deploy.md](../../docs/operations/eks-bootstrap-and-deploy.md).
