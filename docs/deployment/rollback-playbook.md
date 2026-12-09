# Emergency Canary Rollback Playbook (W3-02)

Use this playbook when a Flagger canary deployment degrades reliability and must return to **`100%` primary/stable traffic immediately (`< 30 seconds`)**.

> For ECS Fargate rollbacks see [Runbook 03 — ECS Rollback](../runbooks/deployment/03-rollback-deployment.md). For standard Helm rollbacks without Istio/Flagger see [General Rollback Procedure](../runbooks/rollback-procedure.md).

---

## 1. Check Current Rollout State

```bash
bash scripts/canary/get_canary_status.sh production product-value-system
```

Key Flagger `status.phase` values:
- `Progressing`: Traffic is currently split between primary and canary.
- `Failed`: Flagger **already** completed automated rollback (`canaryWeight = 0%`).
- `Promoting` / `Finalising`: Primary is being updated — if unhealthy, execute `helm rollback` in Step 3 as well.

---

## 2. Emergency Traffic Rollback (`< 30 seconds`)

### Option A — Automated Local Script (Recommended)

`scripts/canary/rollback_canary.sh` is **idempotent**, suspends Flagger reconciliation (`spec.suspend: true`) so the controller does not shift weight back mid-incident, dynamically locates the default weighted HTTP route via `jq` (leaving any `x-canary-test` header rule untouched), patches weights to `100 / 0`, scales down canary replicas to `0`, and optionally notifies PagerDuty when `PAGERDUTY_INTEGRATION_KEY` is exported:

```bash
bash scripts/canary/rollback_canary.sh production product-value-system
```

### Option B — GitHub Actions Manual Override

```bash
gh workflow run progressive-deploy.yml \
  -f namespace=production \
  -f release_name=product-value-system \
  -f force_rollback=true
```

### Option C — Manual Promotion Override (False-Alarm Metric Provider)

If Prometheus is unreachable while synthetic health checks prove the candidate healthy and a P0 security fix must ship immediately:

```bash
bash scripts/canary/promote_canary.sh production product-value-system
```

---

## 3. Disabling Canary & Reverting to Standard `RollingUpdate`

If Istio or Flagger itself is impaired, `revertOnDeletion: true` in `templates/canary.yaml` restores the primary workload cleanly when reverting to a non-canary Helm release:

```bash
helm history product-value-system -n production
helm upgrade product-value-system deploy/helm/product-value-system \
  --namespace production --reuse-values \
  --set canary.enabled=false \
  --set istio.trafficManagement.enabled=false
kubectl get deployment product-value-system -n production -o jsonpath='{.spec.strategy.type}'
# Expected: RollingUpdate
```

---

## 4. Cleanup After Recovery

1. Confirm `GET /health/ready` returns `HTTP 200` and `CanarySLOBreach*` alerts resolve in Grafana (`canary-progressive-delivery`).
2. Unsuspend Flagger (`kubectl patch canary product-value-system -n production --type=merge -p='{"spec":{"suspend":false}}'`) only **after** reverting the faulty Git commit / image tag.
3. Restore `stepWeights: [5, 25, 50, 100]` if `promote_canary.sh` was used.
4. Remove any lingering fault-injection `VirtualService`:
   `kubectl delete virtualservice product-value-system-slo-fault-sim -n <namespace> --ignore-not-found`
5. Record the incident using [Postmortem Template](../operations/postmortem-template.md) and review remaining error budget in [Error Budget Policy](../monitoring/error-budget.md).
