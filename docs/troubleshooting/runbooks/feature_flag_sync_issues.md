# Runbook 18: Feature Flag Evaluation & WebSocket Sync Issues

| Field | Value |
| :--- | :--- |
| **Category** | Progressive Delivery / Feature Flags |
| **Severity** | P1 / SEV-2 |
| **Error Codes** | `PVS-DLV-004`, `PVS-DLV-005` |
| **CLI Filter** | `pvs-diagnose --category=integration --category=config --verbose` |

## Symptoms

- `FeatureFlagEvaluatorCheck` or `FeatureFlagsConfigCheck` reports `FAILED` or `WARNING`
- Users receive default fallback variants instead of expected percentage rollout or cohort targeting
- `FeatureFlagClient` logs WebSocket disconnect / stale cache snapshot warnings
- Emergency kill switch toggle does not propagate within 5 seconds

## Impact

- A/B experiments misallocate variants or emergency kill switches experience delayed propagation.

## Quick Diagnosis

```bash
# Run feature flag config and evaluator integration checks
pvs-diagnose --category=config --verbose
pvs-diagnose --category=integration --verbose

# Execute full feature flag backend/SDK test suite
pytest tests/feature_flags/ -q
```

## Common Root Causes & Remediation

### Cause 1: Targeting Rule Attribute Mismatch (`PVS-DLV-004`)
Targeting rules are case-sensitive on user context keys (`user_id`, `cohort`, `region`, `tier`). Verify the caller passes `EvaluationContext` populated with the expected attributes and confirm bucket percentages sum cleanly (`0–100%`).

### Cause 2: Reverse Proxy Stripping WebSocket Upgrade Headers (`PVS-DLV-005`)
ALB / Nginx / Istio gateways require explicit `Upgrade: websocket` and `Connection: upgrade` headers and idle timeout `>= 300s`.

```bash
# Verify FlagService health and WebSocket endpoint
curl -sf https://flags.internal/health
```

### Cause 3: PostgreSQL Flag Store Unavailable
Check database connectivity ([PostgreSQL Migration Errors](postgres_migration_errors.md)). While PostgreSQL recovers, SDKs safely serve the last known good in-memory snapshot.

## Verification & Prevention

- Review [Feature Flags Quickstart](../../feature_flags/quickstart.md) and [Targeting Rules Guide](../../feature_flags/targeting-rules.md).
- Always define safe conservative default values in code for every flag so fail-closed behavior protects users if FlagService is unreachable.

## Escalation

If a SEV-1 kill switch cannot propagate via WebSocket, restart application pods after verifying the flag state in PostgreSQL or override via environment variable.

Back to [Troubleshooting Hub](../index.md) · [Quick Reference](../quick_reference.md).
