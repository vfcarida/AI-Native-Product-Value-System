# Product Value System — Kubernetes & AWS EKS Helm Chart (v4.1.0)

Production-hardened Helm v3 chart for deploying the complete **AI-Native Product Value System Internal Engineering Platform**:
- **Control Plane API (`pvs-api`)**: Stateless FastAPI ASGI server (`/api/v1/*`, `/health/*`, `/slos`, `/metrics`, `/devx`, MCP, A2A, signed webhooks)
- **Decoupled Worker Pool (`pvs-worker`)**: Durable `Temporal.io` or local queue worker running `OrchestratedStageRunner`
- **Internal Engineering Portal (`pvs-web`)**: Hardened non-root Next.js 15 standalone app with OIDC/PKCE BFF & SSE pass-through proxy
- **Isolated Sandbox Pool (`sandboxPool`)**: Dedicated `pvs-sandboxes` namespace with gVisor/Kata `RuntimeClass` and AWS IMDS (`169.254.169.254/32`) egress blocking

## Security & Operability Defaults

- **Restricted Pod Security Standard (PSS)**: Non-root UID/GID `10001` across API, Worker, and Web pods, `readOnlyRootFilesystem: true`, `allowPrivilegeEscalation: false`, `capabilities.drop: ["ALL"]`, `seccompProfile.type: RuntimeDefault`, and `automountServiceAccountToken: false`.
- **Component-Scoped Selectors & Zero-Trust NetworkPolicy**: API (`component: api`), Worker (`component: worker`), and Web (`component: web`) use isolated selectors with explicit Ingress (`8000` API, `3000` Web) and Egress (DNS `53`, HTTPS `443`, PostgreSQL `5432`/`6432`, Redis `6379`, Temporal `7233`, OTLP `4317`/`4318`, and intra-namespace Web → API `8000`).
- **High Availability**: Rolling updates (`maxUnavailable: 0`), `PodDisruptionBudget`, `HorizontalPodAutoscaler` (`3`–`10` replicas by default), and `topologySpreadConstraints`.
- **Automated Migrations & Governance**: Optional pre-install/pre-upgrade `alembic upgrade head` Helm hook (`migrations.enabled`) and quarterly EU AI Act + NIST AI RMF audit export CronJob (`governance.enabled`).

## Quick Start — AWS EKS Production Profile

For the complete end-to-end AWS EKS infrastructure bootstrap (Bedrock VPC PrivateLink, IRSA, Aurora PostgreSQL + `pgvector` RLS, ElastiCache Redis, External Secrets Operator, gVisor Sandbox NodeGroup, Entra ID/Okta OIDC, and Day-1 verification), see **[docs/operations/eks-bootstrap-and-deploy.md](../../../docs/operations/eks-bootstrap-and-deploy.md)**.

```bash
# 1. Lint and render the production AWS EKS overlay (IRSA Bedrock + Temporal + gVisor + Next.js Portal)
helm lint deploy/helm/product-value-system \
  -f deploy/helm/product-value-system/values-eks-production.yaml --strict

helm template pvs deploy/helm/product-value-system \
  -f deploy/helm/product-value-system/values-eks-production.yaml > rendered-eks.yaml

# 2. Deploy to EKS (ensure External Secrets Operator populates `pvs-eks-runtime-secrets`)
helm upgrade --install pvs deploy/helm/product-value-system \
  --namespace pvs-prod --create-namespace \
  -f deploy/helm/product-value-system/values-eks-production.yaml
```

### Required Keys in `secrets.existingSecret` (`pvs-eks-runtime-secrets`)
- **Database & Auth**: `DATABASE_URL`, `REDIS_URL`, `PVS_AUDIT_SIGNING_KEY`
- **Web BFF**: `PVS_WEB_SESSION_SECRET`, `OIDC_CLIENT_SECRET` (if confidential OIDC client)
- **Integrations (optional)**: `PVS_GITHUB_WEBHOOK_SECRET`, `PVS_GITHUB_APP_ID`, `PVS_GITHUB_INSTALLATION_ID`, `PVS_GITHUB_PRIVATE_KEY_PEM`, `PVS_JIRA_WEBHOOK_SECRET`, `PVS_SLACK_SIGNING_SECRET`, `TEMPORAL_API_KEY`

## Key Configuration Values

| Value | Default | Description |
|---|---|---|
| `replicaCount` | `3` | Static API replicas (used when `autoscaling.enabled=false`) |
| `autoscaling.enabled` | `true` | Enable `HorizontalPodAutoscaler` (`3`–`10` replicas) |
| `image.repository` | `ghcr.io/vfcarida/product-value-system` | Backend API & Worker container image |
| `secrets.existingSecret` | `""` | Existing Secret name managed by ESO / Vault (**recommended**) |
| `config.modelProvider` | `"auto"` | Primary LLM provider (`auto`, `bedrock`, `anthropic`, `openai`, `gemini`, `azure_openai`, `ollama`, `mock`) |
| `config.bedrock.enabled` | `false` | Enable AWS Bedrock IRSA / VPC PrivateLink (`AWS_BEDROCK_ENABLED`, `AWS_REGION`, `BEDROCK_ENDPOINT_URL`) |
| `config.workerExecutor` | `"mock"` | Pipeline runner mode (`mock`, `live`, `orchestrated`) |
| `config.enableWorker` | `"true"` | Set `"false"` on API pods when `worker.enabled=true` |
| `worker.enabled` | `false` | Deploy dedicated decoupled `pvs-worker` pods |
| `temporal.enabled` | `false` | Switch `WorkflowEngine` to Temporal.io (`address`, `namespace`, `taskQueue`) |
| `sandboxPool.enabled` | `false` | Create isolated `pvs-sandboxes` namespace, RBAC & IMDS-blocking `NetworkPolicy` |
| `web.enabled` | `false` | Deploy `pvs-web` Next.js Engineering Portal & split Ingress (`/` → Web, `/api/v1` → API) |
| `web.frameAncestors` | `"'self'"` | Runtime CSP `frame-ancestors` allowlist (add Backstage origin for iframe embed) |
| `migrations.enabled` | `false` | Run `alembic upgrade head` Helm pre-install/pre-upgrade hook |
| `governance.enabled` | `false` | Schedule quarterly EU AI Act / NIST AI RMF governance export CronJob |
| `networkPolicy.enabled` | `true` | Enforce default-deny ingress/egress `NetworkPolicy` |
| `serviceMonitor.enabled` | `false` | Enable Prometheus Operator `ServiceMonitor` for `/metrics` |
| `slo.enabled` | `false` | Deploy Prometheus Operator `PrometheusRule` CRD (12 SLO alerts + 4 recording rules) |
| `vault.enabled` | `false` | Enable HashiCorp Vault Agent sidecar injection & Kubernetes auth |
