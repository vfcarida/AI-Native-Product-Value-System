# Runbook 05: Performance, Latency & Resource Degradation

| Field | Value |
| :--- | :--- |
| **Category** | Performance / Capacity |
| **Severity** | P1 / SEV-2 |
| **Error Codes** | `PVS-ADPT-008`, `PVS-PERF-001`, `PVS-PERF-005`, `PVS-PERF-006` |
| **CLI Filter** | `pvs-diagnose --category=performance --verbose` |

## Symptoms

- End-to-end p95 latency exceeds 5,000 ms or internal routing classifier exceeds 10 ms
- `MemoryUsageCheck`, `DiskSpaceCheck`, or `CPUHeadroomCheck` emits `WARNING` / `FAILED`
- L1/L2/L3/L4 prompt cache hit ratio drops below 40%
- `ModelRouter` fails to find an eligible model within cost/latency constraints

## Impact

- Degraded user experience, increased LLM token spend, container OOMKills (exit code 137), and SLO latency violations.

## Quick Diagnosis

```bash
# Profile all 8 performance & headroom checks (L1 cache, router, injection, Falco, memory, CPU, disk)
pvs-diagnose --category=performance --verbose --fix

# Check routing and caching configuration files
pvs-diagnose --category=config --verbose
```

## Common Root Causes & Remediation

### Cause 1: Prompt Cache Miss Storm or Unbounded Memory Growth
Non-deterministic timestamps injected into system prompts bust L1–L4 cache keys, while unbounded agent histories exhaust memory.

```bash
# Bound L1 cache entries and enable context window pruning
export PVS_L1_CACHE_MAX_ENTRIES=2000
export PVS_CONTEXT_PRUNING_ENABLED=true
pvs-diagnose --category=performance
```

### Cause 2: Routing Constraints Over-Constrained (`PVS-PERF-006`)
If `max_cost_usd` or `max_latency_ms` in `config/routing/default.yaml` excludes all healthy providers (or circuit breakers tripped), routing fails.

```bash
# Verify routing policy thresholds and run router unit tests
pytest tests/routing/ -q
```

### Cause 3: Pod Resource Exhaustion / Under-Provisioned HPA
```bash
# Inspect live Kubernetes pod resource usage and HPA scaling state
kubectl top pods -n pvs
kubectl get hpa -n pvs
```

## Verification & Prevention

- Keep hot-path subsystems within budgets: L1 cache `< 5 ms`, complexity router `< 10 ms`, prompt injection `< 50 ms`.
- Enable Anthropic extended context caching (`cache_control`) for repeated system prompts.
- Review [SLO Budget Exhaustion Runbook](slo_budget_exhaustion.md) when latency impacts SLIs.

## Escalation

If p95 latency stays > 5s for 15 minutes or pods OOMKill repeatedly, scale replicas immediately and escalate to Performance / SRE On-Call.

Back to [Troubleshooting Hub](../index.md) · [Quick Reference](../quick_reference.md).
