# Canary Configuration & Tuning Reference (W3-02)

All progressive delivery toggles live under `canary`, `istio`, and `prometheus` in `deploy/helm/product-value-system/values.yaml` and are strictly validated by `deploy/helm/product-value-system/values.schema.json`.

---

## 1. Core `canary.*` Parameters

| Value Key | Default | Description |
| --- | --- | --- |
| `canary.enabled` | `false` | Renders Flagger `Canary`, `canary-config` `ConfigMap`, 3 `MetricTemplate`s, and (with `slo.enabled=true`) `PrometheusRule` alerts |
| `canary.versionLabel` | `"stable"` | Initial `version` pod label (excluded from immutable `selector.matchLabels`) |
| `canary.progressDeadlineSeconds` | `600` | Maximum seconds waiting for canary pods to become ready before failing |
| `canary.analysis.interval` | `"1m"` | Cadence between consecutive Flagger Prometheus checks |
| `canary.analysis.metricInterval` | `"1m"` | Range window interpolated into `MetricTemplate` ``{{ interval }}`` |
| `canary.analysis.threshold` | `5` | Consecutive failed checks before automatic rollback |
| `canary.analysis.stepWeights` | `[5, 25, 50, 100]` | Geometric progression of canary percentage steps (`5×`, `2×`, `2×`) |
| `canary.slo.successRate` | `99` | Minimum canary request success rate (`%`), matching W3-01 availability |
| `canary.slo.latencyP95Ms` | `5000` | Max canary P95 latency (`ms`), matching W3-01 `slo-latency-p95` (`5.0s`). Set to `500` when gating fast, non-LLM control-plane-only workloads |
| `canary.slo.errorRatePercent` | `1` | Maximum canary error rate (`%`) |
| `canary.alertProvider.*` | disabled | References a Flagger `AlertProvider` CRD backed by a Kubernetes Secret |
| `canary.webhooks.manualGate.*` | disabled | Optional `confirm-promotion` webhook pausing rollout before promotion |
| `canary.webhooks.slack.*` / `pagerduty.*` | disabled (`url: ""`) | Optional `post-rollout` / `rollback` webhooks (inject URLs only at deploy time; never commit into `values.yaml`) |

---

## 2. Tuning Rollback Detection Latency (`interval × threshold`)

Worst-case automated rollback latency equals `analysis.interval × analysis.threshold` (plus Prometheus scrape lag, default `15s`):

| Profile | `interval` | `threshold` | Approx. Auto-Rollback Time | Full Rollout (`4` steps) | Recommended Environment |
| --- | :---: | :---: | :---: | :---: | --- |
| **Fast `< 2 min` rollback (ADR-012 SLA)** | `20s` | `5` | `~100–115s` (`< 2 min`) | `~2 min` | High-traffic production (`> 50 RPS`) |
| **Balanced `< 2 min` rollback** | `30s` | `3` | `~90–105s` (`< 2 min`) | `~2.5 min` | Moderate-traffic production / staging |
| **Default noise-tolerant** | `1m` | `5` | `~5 min` | `~5 min` | Low-traffic clusters avoiding sparse-sample false rollbacks |
| **Cautious extended bake** | `2m` | `5` | `~10 min` | `~10 min` (`[5, 10, 25, 50, 75, 100]`) | Major LLM model / routing upgrades |

Apply the `< 2 min` fast profile on upgrade:

```bash
helm upgrade product-value-system deploy/helm/product-value-system \
  --namespace production --reuse-values \
  --set canary.analysis.interval=20s \
  --set canary.analysis.threshold=5
```

---

## 3. Core `istio.*` & `prometheus.*` Parameters

| Value Key | Default | Description |
| --- | --- | --- |
| `istio.enabled` | `false` | Adds `sidecar.istio.io/inject` and Prometheus `:8000/metrics` pod annotations |
| `istio.sidecarInject` | `true` | Toggle Envoy sidecar injection when `istio.enabled=true` |
| `istio.trafficManagement.enabled` | `false` | Renders Helm-managed `VirtualService` (`x-canary-test: "true"` + weighted route) and `DestinationRule`; keep `false` when `canary.enabled=true` |
| `istio.gateway.enabled` | `false` | Renders TLS 1.2+ `Gateway` on port `443` with HTTP `80 → 443` `httpsRedirect: true` |
| `istio.trafficPolicy.tlsMode` | `"ISTIO_MUTUAL"` | Mesh mTLS transport policy |
| `istio.trafficPolicy.timeout` | `"30s"` | Upstream request deadline aligned with W3-01 `slo-latency-p100` (`30.0s`) |
| `istio.trafficPolicy.outlierDetection.*` | `5` errors / `30s` | Circuit-breaker ejecting unhealthy pods (max `50%`, `minHealthPercent: 50`) |
| `prometheus.url` | `"http://prometheus.monitoring:9090"` | Prometheus endpoint queried by Flagger `MetricTemplate`s |

See also: [Progressive Delivery Guide](progressive-delivery-guide.md) · [Emergency Canary Rollback Playbook](rollback-playbook.md).
