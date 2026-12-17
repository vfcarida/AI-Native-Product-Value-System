# Runbook 09: Memory Backend, Checkpoint & Cache Failures

| Field | Value |
| :--- | :--- |
| **Category** | Harness / Storage / Cache |
| **Severity** | P1 / SEV-2 |
| **Error Codes** | `PVS-ORCH-003`, `PVS-ORCH-004`, `PVS-PERF-002`, `PVS-PERF-003` |
| **CLI Filter** | `pvs-diagnose --category=performance --category=integration --verbose` |

## Symptoms

- `CheckpointManager` fails to serialize or restore an agent harness snapshot
- SQLite L2 disk cache raises `OperationalError: database is locked` or disk space warning
- L3 Redis / ElastiCache connection refused or authentication error
- Context window grows unbounded and exceeds model token limits

## Impact

- Long-running agents lose resume capability after crashes and incur full re-execution cost.
- Cache misses increase LLM spend and latency.

## Quick Diagnosis

```bash
# Check disk headroom, memory usage, L1 cache latency, and config parity
pvs-diagnose --category=performance --verbose
pvs-diagnose --category=config --verbose

# Test harness checkpointing & multi-tier caching suites
pytest tests/harness/ tests/caching/ -q
```

## Common Root Causes & Remediation

### Cause 1: SQLite L2 Cache Contention or Disk Full (`PVS-PERF-002`)
Multiple concurrent writers without WAL mode or a full container tmpfs mount lock SQLite.

```bash
# Verify available disk space and clear stale cache artifacts if safe
pvs-diagnose --category=performance --verbose
```

### Cause 2: Redis / ElastiCache L3 Unreachable (`PVS-PERF-003`)
Confirm `REDIS_URL`, TLS (`rediss://`), VPC security group port 6379 ingress, and auth token. Multi-tier caching automatically falls back to L1/L2 while Redis recovers.

```bash
# Verify Redis connectivity from cluster pod
kubectl exec -n pvs deploy/product-value-system -- python -c "import os; print('REDIS_URL set:', bool(os.getenv('REDIS_URL')))"
```

### Cause 3: Corrupted Checkpoint Snapshot or Schema Version Change (`PVS-ORCH-003`)
Inspect snapshot metadata and roll back to the previous verified checkpoint ID rather than discarding the entire workflow history.

## Verification & Prevention

- Enable `ContextManager` token-budget pruning (`40–60%` context reduction) for long sessions.
- Monitor Redis availability and disk utilization via Prometheus alerts.

## Escalation

If ElastiCache cluster nodes show failover loops or persistent memory eviction, escalate to Infrastructure / Storage SRE On-Call.

Back to [Troubleshooting Hub](../index.md) · [Quick Reference](../quick_reference.md).
