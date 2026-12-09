# Runbook 06 — Security Hardening & CIS AWS Benchmark Checklist

| Metadata | Value |
| --- | --- |
| **Owner** | Security Engineering & AI Platform SRE |
| **Framework** | CIS AWS Foundations Benchmark v3.0 · OWASP LLM & Agentic Top 10 · AWS Well-Architected Security Pillar |
| **Audit Script** | `scripts/validate-cis-benchmark.sh <env> <region>` (read-only AWS CLI verification) |
| **Related Docs** | [Security Policy](../../SECURITY.md) · [Threat Model](../../THREAT_MODEL.md) · [SOC2 Controls](../../compliance/soc2-controls.md) · [GDPR Compliance](../../compliance/gdpr-compliance.md) |

---

## Overview

Application-scoped controls (VPC isolation, KMS rotation, TLS 1.3, Secrets Manager scoping, non-root immutable containers, and VPC Flow Logs) are **codified directly in `infrastructure/terraform/`**. Account-wide governance services (root MFA, IAM password policy, multi-region CloudTrail, GuardDuty, Security Hub, and AWS Config) belong at the AWS Account / Organizations landing-zone layer and must be completed once per account before processing production data.

---

## 1. CIS AWS Foundations Benchmark v3.0 Control Matrix

### Section 1 — Identity & Access Management (IAM)

- [ ] **CIS 1.4 — Zero root access keys** *(Account bootstrap)*: Delete any root API access keys immediately after account creation.
- [ ] **CIS 1.5 / 1.6 — Hardware MFA on root user** *(Account bootstrap)*: Enroll phishing-resistant FIDO2/WebAuthn hardware MFA on the AWS root account and store recovery credentials in a break-glass vault.
- [ ] **CIS 1.7 — No daily root usage** *(Account bootstrap)*: Use AWS IAM Identity Center (SSO) roles with session duration `<= 4h`.
- [ ] **CIS 1.8 / 1.9 — Strong IAM password policy** *(Account bootstrap)*: Require minimum length `14` characters and prevent reuse of the last `24` passwords.
- [ ] **CIS 1.10 / 1.12 — MFA for console users & disable unused credentials (>45 days)** *(Account bootstrap)*.
- [x] **CIS 1.16 / 1.17 — Short-lived federated workload & CI/CD credentials** *(Automated in `iam.tf`)*: ECS tasks authenticate via `aws_iam_role.ecs_task` (with `aws:SourceAccount` trust condition); GitHub Actions authenticates via OIDC `sts:AssumeRoleWithWebIdentity` (`aws_iam_role.github_oidc_deploy`) restricted to `main` and `staging*`/`production*` environments—zero static AWS keys in GitHub Secrets.
- [x] **CIS 1.22 — Least-privilege IAM policies** *(Automated in `iam.tf`)*: Separate `ecs_execution` and `ecs_task` roles; `secretsmanager:GetSecretValue` and `kms:Decrypt` are scoped exclusively to stack resource ARNs; S3 buckets are scoped per bucket ARN; `cloudwatch:PutMetricData` is conditioned on `cloudwatch:namespace = ProductValueSystem/<env>`.

### Section 2 — Storage & Data Encryption

- [x] **CIS 2.1.1 — Enforce HTTPS-only S3 transport** *(Automated in `s3.tf`)*: Bucket policies on `logs`, `datasets`, and `audit` explicitly `Deny` `s3:*` whenever `aws:SecureTransport` is `false`.
- [x] **CIS 2.1.2 — S3 encryption at rest & versioning** *(Automated in `s3.tf`)*: `datasets` and `audit` use SSE-KMS with S3 Bucket Keys; `logs` uses SSE-AES256 (required by AWS ALB log delivery); versioning and `BucketOwnerEnforced` (ACLs disabled) are enabled on all three buckets.
- [x] **CIS 2.1.3 — S3 server access logging** *(Automated in `s3.tf`)*: Both `datasets` and `audit` ship server access logs to the dedicated `logs` bucket under distinct prefixes.
- [ ] **CIS 2.1.4 — Account-level S3 Block Public Access** *(Account bootstrap + automated per-bucket in `s3.tf`)*: Enable account-wide Block Public Access via CLI below (all 3 stack buckets already enforce all 4 flags individually).
- [x] **CIS 2.2.1 — RDS storage encryption at rest** *(Automated in `rds.tf`)*: `storage_encrypted = true` and Performance Insights encrypted using customer-managed KMS key `alias/<env>-product-value-system-data`. Master password is managed and rotatable natively inside AWS Secrets Manager (`manage_master_user_password = true`), keeping credentials out of Terraform state.
- [x] **CIS 2.2.2 — RDS auto minor version upgrades** *(Automated in `rds.tf`)*: `auto_minor_version_upgrade = true`.
- [x] **CIS 2.2.3 — RDS not publicly accessible** *(Automated in `rds.tf`)*: `publicly_accessible = false` in isolated subnets with zero Internet/NAT route; `rds.force_ssl = 1` enforced in `aws_db_parameter_group.postgres15`.
- [x] **ElastiCache Redis hardening** *(Automated in `elasticache.tf`)*: `at_rest_encryption_enabled = true` (KMS), `transit_encryption_enabled = true` (`transit_encryption_mode = "required"`), and 40-character `auth_token` stored in Secrets Manager with `ROTATE` strategy.

### Section 3 — Logging & Key Lifecycle

- [ ] **CIS 3.1 / 3.2 / 3.3 / 3.4 — Multi-region CloudTrail with log file validation** *(Account bootstrap)*: Capture management events and S3/Secrets Manager data events across all regions with KMS encryption and digest integrity validation.
- [ ] **CIS 3.5 — AWS Config recorder & conformance packs** *(Account bootstrap)*: Record all supported resources and attach the Operational Best Practices for CIS AWS v3.0 conformance pack.
- [x] **CIS 3.7 — Annual KMS key rotation** *(Automated in `main.tf`)*: `enable_key_rotation = true` and `deletion_window_in_days = 30` on all three customer-managed KMS keys (`logs`, `data`, `ecr`).
- [x] **CIS 3.9 — VPC Flow Logs active** *(Automated in `vpc.tf`)*: `traffic_type = "ALL"` delivered at 60-second aggregation to KMS-encrypted CloudWatch log group `/aws/vpc/flow-logs/<env>-product-value-system` (90-day retention).
- [x] **ALB access logs** *(Automated in `ecs.tf`)*: Enabled to `s3://<logs-bucket>/alb-access-logs` with `drop_invalid_header_fields = true`.

### Section 4 — Threat Detection & Continuous Monitoring

- [ ] **CIS 4.x — CloudTrail metric filters & alarms** *(Account bootstrap)*: Alert on unauthorized API calls, root sign-in, IAM policy mutation, CloudTrail configuration changes, KMS disable/delete, and security group ingress edits.
- [ ] **Amazon GuardDuty** *(Account bootstrap)*: Enable GuardDuty with Runtime Monitoring (ECS Fargate) and S3/RDS Protection plugins.
- [ ] **AWS Security Hub** *(Account bootstrap)*: Enable AWS Foundational Security Best Practices (FSBP) and CIS AWS Foundations Benchmark v3.0 standards.

### Section 5 — Networking & Container Hardening

- [x] **CIS 5.1 / 5.2 / 5.3 — Zero unrestricted admin ports (`22`, `3389`)** *(Automated in `vpc.tf`)*: No bastion hosts or SSH/RDP ingress rules exist anywhere in the stack.
- [x] **CIS 5.4 — Default VPC security group locked down** *(Automated in `vpc.tf`)*: `aws_default_security_group.lockdown` declares zero ingress and zero egress rules.
- [x] **3-tier network segmentation & NACL** *(Automated in `vpc.tf`)*: ALB in public subnets (or private when `alb_internal = true`), ECS tasks in private subnets (`assign_public_ip = false`), RDS/Redis in isolated subnets protected by both chained Security Groups and `aws_network_acl.isolated`.
- [x] **TLS 1.3 ingress & HTTP redirect** *(Automated in `ecs.tf`)*: HTTPS listener enforces `ELBSecurityPolicy-TLS13-1-2-2021-06`; HTTP port 80 responds `301` → `443` (or `426 Upgrade Required` if TLS is unconfigured).
- [x] **Optional PrivateLink AWS service egress** *(Configurable in `vpc.tf`)*: Set `enable_interface_endpoints = true` to route Bedrock Runtime, ECR, CloudWatch Logs, and Secrets Manager strictly inside the AWS backbone.
- [x] **Container runtime & supply chain** *(Automated in `Dockerfile`, `ecs.tf`, `deploy.yml`)*: Multi-stage slim runtime image, non-root `user = "10001:10001"`, `readonlyRootFilesystem = true` (writable `/tmp` mount only), Linux capabilities `drop = ["ALL"]`, `initProcessEnabled = true`, `IMMUTABLE` KMS-encrypted ECR repository with `scan_on_push = true`, `enable_ecs_exec = false` by default, and Trivy SARIF scanning in CI (`CRITICAL,HIGH`).

---

## 2. One-Time Account-Level Hardening Commands

Execute with account security-admin privileges in each target AWS account:

```bash
export AWS_REGION="us-east-1"
export ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"

# CIS 1.8 / 1.9 — Password policy
aws iam update-account-password-policy \
  --minimum-password-length 14 \
  --require-symbols --require-numbers --require-uppercase-characters --require-lowercase-characters \
  --allow-users-to-change-password --max-password-age 90 --password-reuse-prevention 24

# CIS 2.1.4 — Account-level S3 Block Public Access
aws s3control put-public-access-block \
  --account-id "${ACCOUNT_ID}" \
  --public-access-block-configuration \
  "BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true"

# EBS default encryption for any future EC2/EKS compute in the region
aws ec2 enable-ebs-encryption-by-default --region "${AWS_REGION}"

# Enable Amazon GuardDuty & AWS Security Hub
aws guardduty create-detector --enable --region "${AWS_REGION}"
aws securityhub enable-security-hub --enable-default-standards --region "${AWS_REGION}"
```

*(Optionally attach AWS WAFv2 to `aws_lb.main.arn` with `AWSManagedRulesCommonRuleSet`, `AWSManagedRulesKnownBadInputsRuleSet`, and an IP rate-limiting rule for public internet-facing deployments.)*

---

## 3. Application & AI Security Controls (Repository-Native)

Confirm these runtime protections stay enabled in production:
- `PVS_ALLOW_ANONYMOUS_DEV=false` (hardcoded in `ecs.tf`; enforces JWT/OIDC authentication via `PVS_JWT_ISSUER`, `PVS_JWT_AUDIENCE`, and `PVS_JWKS_URL`).
- `PVS_METRICS_API_KEY` populated in Secrets Manager to guard `GET /metrics`.
- `PVS_AUDIT_SIGNING_KEY` populated (256-bit hex key) for tamper-evident HMAC audit chains (`POST /api/v1/audit/verify`).
- OWASP LLM01 prompt-injection detection regression gate — see [Adversarial Prompt Injection Testing](../../security/prompt-injection-testing.md).
- Hybrid regex + Presidio ML secret/PII detection — see [Secret Detection Guide](../../security/secret-detection.md).
- Vulnerability scanning & SBOM policy — see [Vulnerability Management](../../security/vulnerability-management.md).

---

## 4. Running the Automated CIS Read-Only Verification

```bash
chmod +x scripts/validate-cis-benchmark.sh
./scripts/validate-cis-benchmark.sh prod us-east-1
```

The script exits `0` only when `FAIL=0`. Run it immediately after initial bootstrap, after major IAM/network modifications, and prior to every SOC2 audit window.
