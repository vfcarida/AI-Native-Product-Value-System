# Troubleshooting Quick Reference Cheat Sheet

Fast 1-page lookup for operators and developers debugging the **AI-Native Product Value System**.

## 1. Essential `pvs-diagnose` Commands

```bash
# Run all 54 checks with Rich summary + RCA + copy-paste remediation
pvs-diagnose --category=all --fix

# Run a targeted category in verbose mode
pvs-diagnose --category=adapter --verbose
pvs-diagnose --category=network --verbose
pvs-diagnose --category=config --verbose
pvs-diagnose --category=integration --verbose
pvs-diagnose --category=performance --verbose
pvs-diagnose --category=dependency --verbose

# Export JSON report for CI artifacts or incident tickets
pvs-diagnose --category=all --json > diagnostic-report.json

# Include optional live external provider/DNS probes (requires network/API keys)
pvs-diagnose --category=adapter --live --timeout=45

# Explain any exception message or PVS-* error code
pvs-diagnose explain "RateLimitError: 429 Too Many Requests"
pvs-diagnose explain "PVS-SEC-009" --json

# Check CLI version
pvs-diagnose --version
```

## 2. Fast Symptom-to-Runbook Map

| Symptom / Error Pattern | Immediate Command | Runbook |
| :--- | :--- | :--- |
| `401 Unauthorized` / invalid API key | `pvs-diagnose --category=adapter --verbose` | [Adapter Auth](runbooks/adapter_authentication.md) |
| `429 Too Many Requests` / throttled | `pvs-diagnose explain "429"` | [Rate Limiting](runbooks/rate_limiting.md) |
| `TimeoutError` / `gaierror` / `SSL` | `pvs-diagnose --category=network --timeout=60` | [Network Failures](runbooks/network_failures.md) |
| YAML / lockfile / version mismatch | `python scripts/generate-lockfile.py --check` | [Config Errors](runbooks/configuration_errors.md) |
| Cedar `DENY` / policy blocked | `pytest tests/policy/ -q` | [Cedar Denials](runbooks/cedar_policy_denials.md) |
| Prompt injection false positive | `pvs-diagnose explain "PVS-SEC-003"` | [Prompt Injection](runbooks/prompt_injection_false_positives.md) |
| Secret or PII leaked alert | Rotate key + `pvs-diagnose explain "PVS-SEC-004"` | [Secret Alerts](runbooks/secret_detection_alerts.md) |
| gVisor / Seccomp / IMDS blocked | `pytest tests/security/test_zero_trust_sandbox.py -q` | [gVisor Sandbox](runbooks/gvisor_sandbox_failures.md) |
| Falco runtime security alert | Quarantine pod immediately | [Falco Alerts](runbooks/falco_runtime_alerts.md) |
| SLO burn rate > 2x / p95 > 5s | Freeze releases + inspect Grafana SLOs | [SLO Exhaustion](runbooks/slo_budget_exhaustion.md) |
| Canary stuck / rollback failed | `kubectl describe canary -n pvs` | [Canary Rollback](runbooks/canary_rollback_failures.md) |
| Saga partial rollback | Freeze `saga_id` retries + inspect dead-letter | [Saga Failures](runbooks/saga_compensation_failures.md) |
| Postgres migration / pool error | `pvs-diagnose --category=dependency --verbose` | [Postgres Migrations](runbooks/postgres_migration_errors.md) |

## 3. Error Code Prefixes (55 Catalog Entries)

| Prefix | Domain | Count |
| :--- | :--- | :---: |
| `PVS-AUTH-*` | Provider credentials, IAM/IRSA, Azure/Bedrock auth | 5 |
| `PVS-ADPT-*` | Ollama, HTTP 429, context limits, structured JSON, vision | 5 |
| `PVS-NET-*` | Timeouts, DNS, TLS, proxy 407, egress filter, loopback | 6 |
| `PVS-CFG-*` | YAML, schema contracts, version parity, lockfile, env, Helm | 6 |
| `PVS-SEC-*` | Cedar, OWASP LLM01–LLM10, gVisor, Seccomp, Falco | 10 |
| `PVS-ORCH-*` | State machine, DAG cycles, checkpoints, memory, Sagas | 6 |
| `PVS-PERF-*` | L1/L2/L3/L4 caches, complexity classifier, Pareto router | 6 |
| `PVS-SLO-*` / `PVS-DLV-*` | SLO burn rate, OTLP/Prometheus, Canary, Feature Flags | 5 |
| `PVS-DB-*` / `PVS-EVAL-*` / `PVS-OUT-*` / `PVS-EXP-*` | PostgreSQL, Golden Dataset, Causal Attribution, Power | 6 |

Back to [Troubleshooting Hub](index.md) · [Emergency Procedures](emergency_procedures.md).
