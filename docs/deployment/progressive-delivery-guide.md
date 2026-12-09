# Progressive Delivery Guide — Istio & Flagger Canary (W3-02)

This guide describes how the **AI-Native Product Value System** performs automated, SLO-gated canary deployments on Kubernetes / AWS EKS using **Istio `v1beta1`** (`VirtualService`, `DestinationRule`, `Gateway`) and **Flagger `v1beta1`** (`Canary`, `MetricTemplate`), reducing release blast radius with a geometric rollout progression (**`5% → 25% → 50% → 100%`**).

> Both `canary.enabled` and `istio.enabled` default to **`false`** in `deploy/helm/product-value-system/values.yaml` so existing clusters without a service mesh continue using standard Kubernetes `RollingUpdate` (`maxSurge: 1`, `maxUnavailable: 0`) on port **`8000`**.

---

## 1. Architecture & Rollout Flow

```mermaid
flowchart LR
    GHA["progressive-deploy.yml"] -->|"helm upgrade (canary.enabled=true)"| Dep["Deployment (canary)"]
    Dep -->|"watched by"| Flagger["Flagger Controller"]
    Flagger -->|"5 -> 25 -> 50 -> 100%"| VS["Istio VirtualService"]
    VS --> Primary["Primary Pods (stable, :8000)"]
    VS --> Canary["Canary Pods (candidate, :8000)"]
    Flagger -->|"MetricTemplates (W3-01)"| Prom["Prometheus"]
    Prom -->|"Breach >= threshold"| RB["Auto-Rollback -> 100% Primary"]
    Prom -->|"All checks healthy"| Promo["Promote Primary & Scale Canary to 0"]
```

### Controller Ownership Model (Important)
Choose **one** Istio traffic ownership mode to avoid dual-controller reconciliation conflicts during `helm upgrade`:
1. **Flagger-Managed Automated Canary (recommended for production)**:
   `--set canary.enabled=true --set istio.enabled=true --set istio.trafficManagement.enabled=false`  
   Flagger reads `templates/canary.yaml` and owns the runtime `VirtualService`, `<name>-primary` Deployment, and `DestinationRule`s directly.
2. **Static / Manual Istio Traffic Split (no Flagger controller)**:
   `--set canary.enabled=false --set istio.enabled=true --set istio.trafficManagement.enabled=true`  
   Helm renders `templates/istio/virtualservice.yaml` (including header override `x-canary-test: "true"` for QA testing) and `templates/istio/destinationrule.yaml` (`LEAST_REQUEST`, mTLS `ISTIO_MUTUAL`, connection pool limits, and outlier detection circuit breaking).

---

## 2. Prerequisites & Local Bootstrap

- Kubernetes `1.26+` with **Helm `3.10+`** and `kubectl`
- **Istio `1.18+`** installed with sidecar injection enabled on the target namespace (`kubectl label namespace production istio-injection=enabled`)
- **Flagger `1.32+`** with Istio provider and Prometheus scraping port `8000` (`/metrics`) — integrated with the [W3-01 SLO Monitoring System](../monitoring/slo-guide.md)

To bootstrap a disposable local `kind` sandbox cluster with Istio, Flagger, and Prometheus:

```bash
./scripts/setup-local-canary-env.sh pvs-canary-local
```

---

## 3. Deploying a Canary Release

### Via Helm CLI

```bash
# Initial stable release (creates Canary CRD & <release>-primary)
helm upgrade --install product-value-system deploy/helm/product-value-system \
  --namespace production --create-namespace \
  --set image.tag=v4.11.0 \
  --set canary.enabled=true \
  --set istio.enabled=true \
  --set istio.trafficManagement.enabled=false \
  --set slo.enabled=true

# Subsequent image bump automatically triggers 5% -> 25% -> 50% -> 100% analysis
helm upgrade product-value-system deploy/helm/product-value-system \
  --namespace production --reuse-values \
  --set image.tag=v4.12.0
```

### Via GitHub Actions (`.github/workflows/progressive-deploy.yml`)
1. Add secret **`KUBE_CONFIG`** (base64-encoded kubeconfig for the target cluster) and optional secrets **`SLACK_WEBHOOK_URL`** and **`PAGERDUTY_INTEGRATION_KEY`**.
2. Set repository variable `ENABLE_PROGRESSIVE_CANARY=true` to trigger automatically on pushes to `main` (or trigger manually via **Actions → Progressive Deployment (Istio + Flagger Canary)**).
3. Monitor status locally using `./scripts/canary/get_canary_status.sh production` or import `deploy/monitoring/grafana-canary-dashboard.json` (`uid: canary-progressive-delivery`).

*(Note: AWS ECS Fargate deployments remain handled by `.github/workflows/deploy.yml` and [docs/DEPLOYMENT.md](../DEPLOYMENT.md).)*

---

## 4. Testing Automated Rollback Safely

Instead of exposing a debug error-injection endpoint inside application code, `scripts/canary/simulate_slo_breach.sh` applies a temporary Istio **`HTTPFaultInjection`** `VirtualService` aborting `50%` of requests to `<canary>-canary` with `HTTP 503` and automatically removes it on exit (`trap EXIT INT TERM`):

```bash
# Staging / kind cluster (refuses 'production' unless ALLOW_PROD_FAULT_INJECTION=1)
./scripts/canary/simulate_slo_breach.sh staging 120 50

# Full automated rollback test harness
bash tests/deployment/test_automated_rollback.sh staging
```

---

## 5. Related Documentation

- [Canary Configuration & Tuning](canary-configuration.md)
- [Emergency Canary Rollback Playbook](rollback-playbook.md)
- [W3-01 SLO Monitoring Guide](../monitoring/slo-guide.md) · [Error Budget Policy](../monitoring/error-budget.md)
- [Helm Chart Reference](../../deploy/helm/product-value-system/README.md)
