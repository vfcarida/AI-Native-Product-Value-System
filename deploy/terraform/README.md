# Terraform Infrastructure Modules — AWS EKS Internal Engineering Platform (v4.1.0)

Production-hardened, self-contained Terraform (`>= 1.8`, AWS Provider `~> 5.80`) modules provisioning the complete AWS infrastructure required by [deploy/helm/product-value-system/values-eks-production.yaml](../helm/product-value-system/values-eks-production.yaml) with **zero third-party registry dependencies** and **zero static secrets in Terraform state**.

## Module Architecture

| Module | Path | Provisions |
|---|---|---|
| **VPC & PrivateLink** | [`modules/vpc-privatelink`](modules/vpc-privatelink) | 3-tier Multi-AZ VPC (`public`, `private`, `data`), NAT Gateways, CloudWatch Flow Logs, S3 Gateway Endpoint, and **PrivateLink Interface Endpoints** (`bedrock-runtime`, `secretsmanager`, `ecr.api`, `ecr.dkr`, `sts`, `logs`) |
| **Amazon EKS** | [`modules/eks`](modules/eks) | KMS-encrypted EKS control plane, OIDC IRSA provider, VPC CNI with native `NetworkPolicy`, **General NodeGroup** (`m6i/m6a`), and **Tainted Sandbox NodeGroup** (`pvs.io/sandbox=true:NoSchedule`, IMDSv2 `hop_limit = 1`) |
| **Aurora PostgreSQL + pgvector** | [`modules/aurora-pgvector`](modules/aurora-pgvector) | Multi-AZ Aurora PostgreSQL 16 Serverless v2, KMS encryption, `rds.force_ssl=1`, RDS-managed master secret (`manage_master_user_password = true`), SG locked to EKS nodes |
| **ElastiCache Redis 7** | [`modules/elasticache-redis`](modules/elasticache-redis) | Multi-AZ Redis 7 with automatic failover, TLS in transit + KMS at rest, generated AUTH token stored in Secrets Manager, SG locked to EKS nodes |
| **Least-Privilege IRSA** | [`modules/irsa`](modules/irsa) | OIDC-scoped IAM roles for **Bedrock** (`pvs-prod:pvs-product-value-system`, approved models only), **ESO** (scoped to runtime secret + CMK), and **AWS Load Balancer Controller** |
| **ESO & Sandbox Bootstrap** | [`modules/eso-bootstrap`](modules/eso-bootstrap) | Restricted PSS namespace (`pvs-prod`), ESO ServiceAccount, pinned External Secrets Operator Helm release, `gvisor` `RuntimeClass`, and ready-to-apply `SecretStore`/`ExternalSecret` YAML |

## End-to-End Provisioning & Helm Deployment

```bash
cd deploy/terraform/environments/eks-production

# 1. Configure remote encrypted S3 + DynamoDB state and environment variables
cp backend.tf.example backend.tf
cp terraform.tfvars.example terraform.tfvars
# Edit backend.tf and terraform.tfvars with your AWS account, ACM cert ARN, and OIDC tenant

# 2. Initialize, validate, plan, and apply
terraform init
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

# 6. Export generated Helm override values and deploy the PVS Platform Helm Chart
terraform output -raw helm_override_values_yaml > values-prod-override.yaml
helm upgrade --install pvs ../../../helm/product-value-system \
  --namespace pvs-prod --create-namespace \
  -f ../../../helm/product-value-system/values-eks-production.yaml \
  -f values-prod-override.yaml \
  --atomic --timeout 10m
```

## Security Invariants (Verified Automatically in CI & Pytest)
- **Zero Static Secrets in State**: Aurora uses `manage_master_user_password = true`; runtime API/OIDC/webhook secrets live solely in AWS Secrets Manager (`pvs/<env>/runtime-secrets`) synced via ESO.
- **Zero Public Database/Cache/Endpoint Exposure**: Aurora (`5432`), Redis (`6379`), and PrivateLink (`443`) Security Groups never allow `0.0.0.0/0` ingress.
- **Defense-in-Depth Sandbox IMDS Blocking**: Launch templates enforce **IMDSv2** with `http_put_response_hop_limit = 1` on top of the Helm `pvs-sandboxes` `NetworkPolicy` blocking `169.254.169.254/32`.
- **Encryption Everywhere**: Dedicated Customer-Managed KMS Key with annual key rotation (`enable_key_rotation = true`) across EKS etcd secrets, EBS volumes, Aurora, ElastiCache, and Secrets Manager.

For full Day-1 onboarding and post-deploy verification steps, see [docs/operations/eks-bootstrap-and-deploy.md](../../docs/operations/eks-bootstrap-and-deploy.md).
