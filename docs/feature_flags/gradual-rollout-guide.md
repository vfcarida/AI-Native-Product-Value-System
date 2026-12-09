# Gradual Rollout Guide (W3-03)

Use [gradual_rollout.py](../../scripts/gradual_rollout.py) to ramp feature exposure safely across
monotonic percentage stages (`0% -> 10% -> 50% -> 100%`) while checking W3-01 Prometheus SLO
metrics before advancing.

## Consistent Monotonic Bucketing

`FlagEvaluator` computes `int.from_bytes(sha256(f"{flag_key}:{user_id}")[:8], "big") % 10000`.
Because the bucket index depends solely on `(flag_key, user_id)`, every user admitted at `10%`
remains admitted at `50%` and `100%` without flickering across buckets.

## Recommended Rollout Stages

| Stage | Traffic | Typical Bake Time | Gate Action on Breach |
| :--- | ---: | :--- | :--- |
| Dark launch | `0%` | Whitelist verification | Halt (flag stays at 0%) |
| Canary | `10%` | 1 hour (or 5 min in staging) | Auto-toggle kill switch OFF |
| Expansion | `50%` | 1 hour | Auto-toggle kill switch OFF |
| Full release | `100%` | Monitor error budget | Manual/automated kill switch OFF |

## CLI Execution

Preview planned steps without mutating the flag:

```bash
python scripts/gradual_rollout.py --flag-key enable_claude_opus --stages 0,10,50,100 --dry-run
```

Run an SLO-gated rollout against Prometheus (defaults align with
[slo_definitions.yaml](../../config/slo/slo_definitions.yaml): error rate `<= 0.01`, P95 latency
`<= 5000 ms`):

```bash
export FEATURE_FLAG_API_URL="https://flags.internal.example"
export FEATURE_FLAG_API_KEY="<admin-key>"
export PROMETHEUS_URL="http://prometheus.monitoring:9090"

python scripts/gradual_rollout.py \
  --flag-key enable_claude_opus \
  --stages 0,10,50,100 \
  --stage-duration-sec 3600 \
  --max-error-rate 0.01 \
  --max-latency-p95-ms 5000
```

Pass `--no-auto-rollback` to freeze the flag at the failing percentage instead of invoking the kill
switch. Exit code is `0` when all stages pass (or on `--dry-run`) and `1` when halted/rolled back.

## GitHub Actions Trigger

The ECS Fargate workflow ([deploy.yml](../../.github/workflows/deploy.yml)) exposes optional
`workflow_dispatch` inputs `feature_flag_key` and `feature_flag_stages`. When `feature_flag_key`
is left blank (the default), deployment behavior is unchanged. For Kubernetes/EKS traffic splitting
with Istio and Flagger, combine feature flags with the
[Progressive Delivery Guide](../deployment/progressive-delivery-guide.md).

## Flag Hygiene

- Default every new flag to `enabled: false` and `default_value: false`.
- Use semantic keys (`enable_claude_opus`, `prompt_variant_test`).
- Schedule removal of temporary release and experiment flags within **90 days** of reaching 100%.
