# AWS EKS Production Bootstrap & Deployment Guide (v4.1.0)

Step-by-step runbook for Platform Engineering and SRE teams to deploy the **AI-Native Product Value System Internal Engineering Platform** (`pvs-api`, `pvs-worker`, `pvs-web`, and isolated `pvs-sandboxes`) on **Amazon EKS** with **zero public LLM egress**, **PostgreSQL Row-Level Security (RLS)**, **Entra ID / Okta OIDC**, **Temporal.io**, and **gVisor kernel sandboxes**.

> **Automated Infrastructure-as-Code & OIDC CD (Recommended)**: Prefer provisioning all AWS resources (VPC + PrivateLink Bedrock, EKS + gVisor NodeGroup, Aurora PostgreSQL + `pgvector`, ElastiCache Redis, IRSA roles, External Secrets Operator, and the **OpenTelemetry + Prometheus + Grafana + Tempo** observability stack) declaratively using our Terraform modules in **[deploy/terraform/README.md](../../deploy/terraform/README.md)** (`deploy/terraform/environments/eks-production`), driven via GitHub Actions OIDC with manual approval in [`.github/workflows/terraform-eks-cd.yml`](../../.github/workflows/terraform-eks-cd.yml) (bootstrapped once with `deploy/terraform/environments/github-oidc-bootstrap`). The CLI steps below document every underlying resource in detail.

---

## 1. Target AWS EKS Production Topology

```mermaid
flowchart TB
    ALB["Internal AWS ALB Ingress (ACM TLS 443)"]
    subgraph EKS["Amazon EKS Cluster (Private Subnets — Restricted PSS UID 10001)"]
        Web["pvs-web (Next.js 15 Standalone, :3000) — OIDC/PKCE BFF + CSRF + Runtime CSP"]
        API["pvs-api (FastAPI ASGI, :8000) — enableWorker=false, Stateless, IRSA"]
        Worker["pvs-worker (pvs worker --engine temporal --executor orchestrated)"]
        Hook["Helm Pre-Upgrade Job: alembic upgrade head (PG RLS Policies)"]
        subgraph SandboxNS["Namespace: pvs-sandboxes (Dedicated gVisor NodeGroup)"]
            SB["Ephemeral gVisor Sandboxes (IMDS 169.254.169.254/32 & RFC1918 Blocked)"]
        end
    end

    subgraph AWSData["AWS Private VPC Services & Managed Infra"]
        Bedrock["AWS Bedrock VPC PrivateLink Endpoint (IRSA — Zero API Keys)"]
        RDS["RDS Aurora PostgreSQL 16 + pgvector (RLS app.current_tenant)"]
        Redis["ElastiCache Redis 7 (TLS, Rate Limit, FinOps Counters, SSE Pub/Sub)"]
        Temporal["Temporal Cloud PrivateLink / Self-Hosted Temporal (:7233)"]
        SM["AWS Secrets Manager / Vault + External Secrets Operator (ESO)"]
    end

    ALB -->|"/"| Web
    ALB -->|"/api/v1, /health, /.well-known"| API
    Web -->|"ClusterIP :8000 (Server-Side Bearer)"| API
    API --> RDS
    API --> Redis
    API --> Temporal
    Worker --> Temporal
    Worker --> RDS
    Worker --> Redis
    Worker --> Bedrock
    Worker --> SB
    Hook --> RDS
    SM -.->|"Syncs pvs-eks-runtime-secrets"| EKS
```

---

## 2. Prerequisites & Bootstrap Environment

Required CLI tools on your operator workstation or CI runner:
- `aws` CLI v2 (`>= 2.15`) authenticated with cluster-admin / IAM permissions
- `kubectl` (`>= 1.29`), `helm` (`>= 3.14`), `eksctl` (`>= 0.190`) or Terraform
- `docker` / `buildx` (if building and pushing images to Amazon ECR or GHCR)
- Installed EKS add-ons: **AWS Load Balancer Controller**, **External Secrets Operator (ESO)**, **Amazon VPC CNI** (with NetworkPolicy support enabled or Cilium/Calico), and **kube-prometheus-stack** (optional for `ServiceMonitor` & `PrometheusRule`).

Export shared deployment variables (replace placeholders with your values):

```bash
export AWS_REGION="us-east-1"
export AWS_ACCOUNT_ID="123456789012"
export EKS_CLUSTER_NAME="pvs-prod-eks"
export PVS_NAMESPACE="pvs-prod"
export VPC_ID="<your-vpc-id>"
export PRIVATE_SUBNET_IDS="subnet-aaa,subnet-bbb"
export PVS_DOMAIN="pvs-platform.internal.example.com"
export BACKSTAGE_ORIGIN="https://backstage.internal.example.com"
export ENTRA_TENANT_ID="00000000-0000-0000-0000-000000000000"
export OIDC_CLIENT_ID="pvs-web-portal-client"
```

---

## 3. Step 1 — Private AWS Dependencies (Bedrock PrivateLink, Aurora PostgreSQL, Redis)

### 3.1 AWS Bedrock VPC Interface Endpoint (Zero Public LLM Egress)

```bash
aws ec2 create-vpc-endpoint \
  --region "${AWS_REGION}" \
  --vpc-id "${VPC_ID}" \
  --vpc-endpoint-type Interface \
  --service-name "com.amazonaws.${AWS_REGION}.bedrock-runtime" \
  --subnet-ids ${PRIVATE_SUBNET_IDS//,/ } \
  --private-dns-enabled \
  --security-group-ids "<eks-nodes-sg-id>"
```

Verify private DNS resolves `bedrock-runtime.${AWS_REGION}.amazonaws.com` to a VPC private IP from inside the cluster.

### 3.2 RDS Aurora PostgreSQL 16 (+ `pgvector`) & Application Role Bootstrap

Provision Aurora PostgreSQL 16 in private subnets with SSL enforced (`rds.force_ssl=1`). Connect once as the cluster master user to enable `pgvector` and create the least-privilege application role `pvs_user` (used by Alembic migration `001` and PostgreSQL RLS):

```sql
CREATE DATABASE pvs_prod;
\c pvs_prod

CREATE EXTENSION IF NOT EXISTS vector;

CREATE ROLE pvs_user WITH LOGIN PASSWORD '<generate-in-secrets-manager>';
GRANT CONNECT ON DATABASE pvs_prod TO pvs_user;
GRANT USAGE, CREATE ON SCHEMA public TO pvs_user;

-- Ensure future tables & sequences created by Alembic grant least-privilege access to pvs_user
ALTER DEFAULT PRIVILEGES IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO pvs_user;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO pvs_user;
```

> **Important (RLS & Immutable Audit)**:
> - Alembic revision `001_create_audit_tables` explicitly grants `SELECT, INSERT` on `audit_logs` + `USAGE, SELECT` on `audit_logs_id_seq` and revokes `UPDATE/DELETE/TRUNCATE` from `pvs_user` (append-only SOC2 compliance).
> - Alembic revisions `004` and `005` enable PostgreSQL Row-Level Security and create `CREATE POLICY ... app.current_tenant` on `run_jobs`, `run_events`, `repositories`, `approval_decisions`, `budget_ledger`, and `budget_overrides`.
> - Run the Alembic pre-upgrade hook with a migration-privileged DSN or owner role, and run runtime pods with `pvs_user` (non-owner) so PostgreSQL enforces RLS on every query.

### 3.3 ElastiCache Redis 7 (TLS)
Provision an ElastiCache Redis 7 replication group in private subnets with transit encryption (`rediss://...`), AUTH token stored in Secrets Manager, and Security Group allowing TCP `6379` exclusively from EKS worker/API node Security Groups.

---

## 4. Step 2 — Least-Privilege IAM Role for Service Accounts (IRSA)

Create an IAM policy granting only AWS Bedrock invocation (scoped to approved foundation models) and optional Secrets Manager read if not using a separate ESO role:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "AllowBedrockInference",
      "Effect": "Allow",
      "Action": [
        "bedrock:InvokeModel",
        "bedrock:InvokeModelWithResponseStream"
      ],
      "Resource": [
        "arn:aws:bedrock:us-east-1::foundation-model/anthropic.claude-*",
        "arn:aws:bedrock:us-east-1::foundation-model/amazon.titan-*"
      ]
    }
  ]
}
```

Bind the IAM role to the Kubernetes ServiceAccount `pvs-product-value-system` in namespace `${PVS_NAMESPACE}`:

```bash
eksctl create iamserviceaccount \
  --cluster "${EKS_CLUSTER_NAME}" \
  --region "${AWS_REGION}" \
  --namespace "${PVS_NAMESPACE}" \
  --name pvs-product-value-system \
  --role-name pvs-prod-bedrock-irsa \
  --attach-policy-arn "arn:aws:iam::${AWS_ACCOUNT_ID}:policy/pvs-prod-bedrock-policy" \
  --override-existing-serviceaccounts \
  --approve
```

---

## 5. Step 3 — External Secrets Operator (`pvs-eks-runtime-secrets`)

Store all runtime secrets as a single JSON secret in AWS Secrets Manager (`pvs/prod/runtime-secrets`):

| Key | Required? | Purpose |
|---|---|---|
| `DATABASE_URL` | **Yes** | `postgresql://pvs_user:<pw>@<aurora-endpoint>:5432/pvs_prod?sslmode=require` |
| `REDIS_URL` | **Yes** | `rediss://:<token>@<elasticache-endpoint>:6379/0` |
| `PVS_AUDIT_SIGNING_KEY` | **Yes** | 256-bit hex HMAC key (`python -c "import secrets; print(secrets.token_hex(32))"`) shared across all API/worker pods |
| `PVS_WEB_SESSION_SECRET` | **Yes** | 256-bit hex HMAC key signing `HttpOnly` Next.js BFF session cookies (fail-closed in production) |
| `OIDC_CLIENT_SECRET` | Recommended | Entra ID / Okta confidential client secret for PKCE token exchange |
| `PVS_GITHUB_APP_ID` | Optional | GitHub App ID for least-privilege Draft PR creation & PR triage comments |
| `PVS_GITHUB_INSTALLATION_ID` | Optional | Target org installation ID |
| `PVS_GITHUB_PRIVATE_KEY_PEM` | Optional | RSA private key PEM for GitHub App RS256 JWT minting |
| `PVS_GITHUB_WEBHOOK_SECRET` | Optional | HMAC secret for `POST /api/v1/webhooks/github/pr-triage` |
| `PVS_JIRA_WEBHOOK_SECRET` | Optional | HMAC secret for `POST /api/v1/webhooks/jira` |
| `PVS_SLACK_SIGNING_SECRET` | Optional | Slack signing secret for `POST /api/v1/webhooks/slack/interactions` |
| `TEMPORAL_API_KEY` | Optional | Required only when connecting to Temporal Cloud (omit for EKS self-hosted Temporal) |

Apply the `SecretStore` and `ExternalSecret` manifests so Kubernetes automatically populates `pvs-eks-runtime-secrets`:

```yaml
apiVersion: external-secrets.io/v1beta1
kind: SecretStore
metadata:
  name: aws-secretsmanager
  namespace: pvs-prod
spec:
  provider:
    aws:
      service: SecretsManager
      region: us-east-1
      auth:
        jwt:
          serviceAccountRef:
            name: external-secrets-sa
---
apiVersion: external-secrets.io/v1beta1
kind: ExternalSecret
metadata:
  name: pvs-eks-runtime-secrets
  namespace: pvs-prod
spec:
  refreshInterval: 1h
  secretStoreRef:
    name: aws-secretsmanager
    kind: SecretStore
  target:
    name: pvs-eks-runtime-secrets
    creationPolicy: Owner
  dataFrom:
    - extract:
        key: pvs/prod/runtime-secrets
```

---

## 6. Step 4 — Isolated EKS Sandbox NodeGroup (gVisor `runsc`)

Provision a dedicated tainted EKS NodeGroup with containerd configured for gVisor (`runsc`), and register the `RuntimeClass`:

```yaml
apiVersion: node.k8s.io/v1
kind: RuntimeClass
metadata:
  name: gvisor
handler: runsc
scheduling:
  nodeSelector:
    pvs.io/node-role: sandbox
  tolerations:
    - key: pvs.io/sandbox
      operator: Equal
      value: "true"
      effect: NoSchedule
```

When `sandboxPool.enabled=true` is set in Helm, [sandbox-rbac-and-netpol.yaml](../../deploy/helm/product-value-system/templates/sandbox-rbac-and-netpol.yaml) automatically provisions:
- Namespace `pvs-sandboxes` labeled with `pod-security.kubernetes.io/enforce: restricted`
- Least-privilege `Role`/`RoleBinding` allowing only `pvs-worker` to create/delete ephemeral sandbox pods
- Strict-egress `NetworkPolicy` explicitly blocking **AWS IMDS (`169.254.169.254/32`)** and private **RFC1918** subnets (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`).

---

## 7. Step 5 — Identity (Entra ID / Okta) & Closed-Loop Integrations

### 7.1 Entra ID / Okta App Registration
1. **Redirect URI**: `https://${PVS_DOMAIN}/api/auth/callback`
2. **Grant Type**: Authorization Code with **PKCE (`S256`)**
3. **Token Claims**: Emit `groups` (group names or object IDs), `email`, `name`, and `sub`.
4. **OIDC Group Mapping (`config.oidcGroupMapJson`)**: Map corporate security groups to PVS squad IDs and RBAC roles (`platform_admin`, `appsec`, `approver`, `developer`, `viewer`):

```json
{
  "sg-pvs-platform-admins": {"squad_id": "platform", "role": "platform_admin"},
  "sg-pvs-appsec": {"squad_id": "payments-core", "role": "appsec"},
  "sg-pvs-payments-leads": {"squad_id": "payments-core", "role": "approver"},
  "sg-pvs-payments-devs": {"squad_id": "payments-core", "role": "developer"}
}
```

### 7.2 Least-Privilege GitHub App, Jira & Slack
- **GitHub App Permissions**: Grant **only** `Contents: Read & Write`, `Pull requests: Read & Write`, `Checks: Read & Write`. Do **not** enable repository administration or branch-protection bypass; PVS strictly opens `draft=True` PRs so merges remain human-owned.
- **GitHub Webhook**: `https://${PVS_DOMAIN}/api/v1/webhooks/github/pr-triage` (`pull_request` events)
- **Jira Webhook**: `https://${PVS_DOMAIN}/api/v1/webhooks/jira` (triggers runs when an issue receives the `pvs-ready` label)
- **Slack Interactivity Request URL**: `https://${PVS_DOMAIN}/api/v1/webhooks/slack/interactions`

---

## 8. Step 6 — Build Images & Deploy with Helm (`values-eks-production.yaml`)

### 8.1 Build & Push Backend and Web Portal Images (Optional if mirroring to ECR)

```bash
export ECR_REGISTRY="${AWS_ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com"
aws ecr get-login-password --region "${AWS_REGION}" | docker login --username AWS --password-stdin "${ECR_REGISTRY}"

# Backend (includes [monitoring,routing,caching,devx,postgres,vault,bedrock,temporal], non-root UID 10001)
docker build --target runtime -t "${ECR_REGISTRY}/product-value-system:4.1.0" .
docker push "${ECR_REGISTRY}/product-value-system:4.1.0"

# Web Portal (Next.js 15 standalone, non-root UID 10001)
docker build -t "${ECR_REGISTRY}/product-value-system-web:4.1.0" ./web
docker push "${ECR_REGISTRY}/product-value-system-web:4.1.0"
```

### 8.2 Create Environment Override File (`values-prod-override.yaml`)

Keep environment-specific hostnames, ARNs, and non-sensitive OIDC mappings in a small GitOps override layered on top of [values-eks-production.yaml](../../deploy/helm/product-value-system/values-eks-production.yaml):

```yaml
image:
  repository: 123456789012.dkr.ecr.us-east-1.amazonaws.com/product-value-system
  tag: "4.1.0"

serviceAccount:
  annotations:
    eks.amazonaws.com/role-arn: "arn:aws:iam::123456789012:role/pvs-prod-bedrock-irsa"

ingress:
  annotations:
    alb.ingress.kubernetes.io/certificate-arn: "arn:aws:acm:us-east-1:123456789012:certificate/<cert-id>"
  hosts:
    - host: pvs-platform.internal.example.com
      paths:
        - path: /
          pathType: Prefix

config:
  jwtIssuer: "https://login.microsoftonline.com/<entra-tenant-id>/v2.0"
  jwksUrl: "https://login.microsoftonline.com/<entra-tenant-id>/discovery/v2.0/keys"
  oidcGroupMapJson: '{"sg-pvs-platform-admins":{"squad_id":"platform","role":"platform_admin"},"sg-pvs-appsec":{"squad_id":"payments-core","role":"appsec"},"sg-pvs-payments-leads":{"squad_id":"payments-core","role":"approver"}}'

web:
  image:
    repository: 123456789012.dkr.ecr.us-east-1.amazonaws.com/product-value-system-web
    tag: "4.1.0"
  publicOrigin: "https://pvs-platform.internal.example.com"
  frameAncestors: "'self' https://backstage.internal.example.com"
  oidc:
    issuer: "https://login.microsoftonline.com/<entra-tenant-id>/v2.0"
    clientId: "<entra-app-client-id>"
    redirectUri: "https://pvs-platform.internal.example.com/api/auth/callback"
```

### 8.3 Validate & Deploy via Helm

```bash
# 1. Strict Helm schema lint & dry-run render
helm lint deploy/helm/product-value-system \
  -f deploy/helm/product-value-system/values-eks-production.yaml \
  -f values-prod-override.yaml --strict

# 2. Deploy (automatically runs pre-upgrade Alembic migration job with PostgreSQL RLS policies)
helm upgrade --install pvs deploy/helm/product-value-system \
  --namespace "${PVS_NAMESPACE}" --create-namespace \
  -f deploy/helm/product-value-system/values-eks-production.yaml \
  -f values-prod-override.yaml \
  --atomic --timeout 10m
```

---

## 9. Step 7 — Day-1 Post-Deploy Verification Checklist

```bash
# 1. Verify API, Worker, and Web pods are Running & Ready (non-root UID 10001)
kubectl -n "${PVS_NAMESPACE}" get pods,svc,ingress,pdb,hpa
kubectl -n "${PVS_NAMESPACE}" exec deploy/pvs-product-value-system -- id

# 2. Verify Service endpoints are cleanly separated (API :8000 vs Web :3000)
kubectl -n "${PVS_NAMESPACE}" get endpoints pvs-product-value-system pvs-product-value-system-web

# 3. Verify Control Plane readiness & non-punitive DevX endpoint
curl -sf "https://${PVS_DOMAIN}/health/ready" | jq .
curl -sf "https://${PVS_DOMAIN}/devx" | jq '{enabled, aggregate_only}'

# 4. Verify Web Portal BFF session endpoint & runtime CSP headers
curl -sI "https://${PVS_DOMAIN}/" | grep -iE 'content-security-policy|x-content-type-options|permissions-policy'
curl -sf "https://${PVS_DOMAIN}/api/auth/session" | jq '{authenticated, oidc_configured, dev_login_allowed}'
# Expected: dev_login_allowed == false, oidc_configured == true

# 5. Verify isolated sandbox namespace & IMDS-blocking NetworkPolicy
kubectl -n pvs-sandboxes get networkpolicy,role,rolebinding
```

### First Closed-Loop Pilot Onboarding (15 Minutes)
1. Open `https://${PVS_DOMAIN}` and click **Sign in with Enterprise SSO**.
2. Navigate to **Squads & Repos (`/catalog`)**, register your pilot squad (with monthly/daily FinOps cap and 80% soft alert), and enroll a pilot repository (`tier-2` first, then `tier-1`).
3. Navigate to **Run Launcher (`/runs/new`)** (or add label `pvs-ready` to a pilot Jira issue) and watch stages progress live over SSE on `/runs/[id]`.
4. Verify Tech Lead + AppSec dual approval in **HITL Approvals (`/approvals`)** (or Slack Block Kit) and confirm that a **Draft Pull Request** opens automatically without merge privileges.
5. Open **Governance (`/governance`)** and click **Run HMAC Sweep** to confirm cryptographic audit chain integrity.

---

## 10. Day-2 Operations & Backstage Embedding

- **Backstage Embedding**: Mount `https://${PVS_DOMAIN}/?embed=true&theme=light` (or `dark`) inside a Backstage entity tab. If Backstage runs on a different apex domain, set `web.cookieSameSite: "none"` in Helm values (HTTPS is enforced automatically) and include the Backstage origin in `web.frameAncestors`.
- **Safe Rollback**: `helm rollback pvs <revision> -n ${PVS_NAMESPACE}` (see [Rollback Procedure](../runbooks/rollback-procedure.md)).
- **SRE & Compliance Rituals**:
  - Quarterly EU AI Act + NIST AI RMF Governance Pack runs automatically via `governance-cronjob.yaml` (or on demand via `pvs governance export --format json --include-redteam`).
  - Run automated chaos & DR drills via `pvs ops gameday`, `pvs ops dr-drill`, and `pvs ops dora-baseline`.
- **Secret Rotation**: Update keys in AWS Secrets Manager; ESO refreshes `pvs-eks-runtime-secrets` within `refreshInterval`, and rolling restarts pick up rotated keys cleanly with `maxUnavailable: 0`.
