# Troubleshooting & Diagnostic Hub (`pvs-diagnose`)

Welcome to the **AI-Native Product Value System** troubleshooting portal. This hub follows Google SRE incident-response principles so developers and on-call operators can isolate, explain, and resolve production issues in minutes rather than hours.

## Quick Start: Automated Diagnostics

Run all **54 isolated, read-only health checks** with automated Root Cause Analysis (RCA) and copy-paste remediation playbooks:

```bash
# Full diagnostic sweep across all 6 categories (<30s, $0 offline default)
pvs-diagnose --category=all --fix

# Focus on a single subsystem with detailed metadata
pvs-diagnose --category=adapter --verbose
pvs-diagnose --category=network --timeout=60
pvs-diagnose --category=config
pvs-diagnose --category=integration
pvs-diagnose --category=performance
pvs-diagnose --category=dependency

# Machine-readable JSON report for CI/CD gates
pvs-diagnose --category=all --json

# Explain any error message or catalog code (PVS-*-*)
pvs-diagnose explain "AuthenticationError: 401 Unauthorized"
pvs-diagnose explain "PVS-SEC-001"
```

### POSIX Exit Codes

| Exit Code | Meaning | CI/CD Interpretation |
| :---: | :--- | :--- |
| `0` | All health checks passed (or skipped cleanly) | Green / Healthy |
| `1` | One or more critical checks `FAILED` | Red / Block Deployment |
| `2` | Zero critical failures, one or more `WARNING`s | Amber / Review Recommended |

## Troubleshooting Decision Tree

```text
Issue Observed
├── Need immediate SEV-1 / P0 containment? ──────────► Emergency Procedures
├── Have an exact error message / stack trace? ──────► pvs-diagnose explain "<error>"
└── Unsure which subsystem is failing? ──────────────► pvs-diagnose --category=all --fix
    ├── Adapter / Auth / 401 / 403 / 429 ────────────► Adapter & Rate-Limit Runbooks
    ├── Network / DNS / TLS / Proxy / Timeout ───────► Network Failures Runbook
    ├── YAML / Schema / Lockfile / Helm Drift ───────► Configuration Errors Runbook
    ├── Cedar / Prompt Injection / Secret / OWASP ───► Security & Policy Runbooks
    ├── gVisor / Seccomp / AppArmor / Falco ─────────► Zero-Trust Sandbox Runbooks
    ├── Latency / Memory / Cache / SLO / Canary ─────► Performance & Delivery Runbooks
    └── Saga / Workflow / Postgres / Outcomes ───────► Orchestration & Data Runbooks
```

## Core Reference Guides

- [Quick Reference Cheat Sheet](quick_reference.md) — 1-page command, exit-code, and `PVS-*` error-code lookup.
- [Emergency Incident Procedures (SEV-1 / P0)](emergency_procedures.md) — Immediate blast-radius containment, kill switches, and escalation.

## Runbook Library (20 Google SRE Runbooks)

### 1. Adapters, Networking & Configuration
| # | Runbook | Primary Error Codes | CLI Filter |
| :---: | :--- | :--- | :--- |
| 01 | [Adapter Authentication Failures](runbooks/adapter_authentication.md) | `PVS-AUTH-001` – `PVS-AUTH-005` | `--category=adapter` |
| 02 | [Network, DNS, TLS & Proxy Failures](runbooks/network_failures.md) | `PVS-NET-001` – `PVS-NET-006` | `--category=network` |
| 03 | [Configuration, Schema & Lockfile Errors](runbooks/configuration_errors.md) | `PVS-CFG-001` – `PVS-CFG-006` | `--category=config` |
| 04 | [Adapter & Ecosystem Integration Issues](runbooks/integration_issues.md) | `PVS-ADPT-006`, `PVS-ADPT-010` | `--category=integration` |
| 05 | [Rate Limiting & Quota Throttling (HTTP 429)](runbooks/rate_limiting.md) | `PVS-ADPT-007`, `PVS-SEC-008` | `--category=adapter` |

### 2. Performance, Reliability & Progressive Delivery
| # | Runbook | Primary Error Codes | CLI Filter |
| :---: | :--- | :--- | :--- |
| 06 | [Performance, Latency & Resource Degradation](runbooks/performance_degradation.md) | `PVS-PERF-001`, `PVS-PERF-005`, `PVS-PERF-006` | `--category=performance` |
| 07 | [SLO Error Budget Exhaustion & Burn Alerts](runbooks/slo_budget_exhaustion.md) | `PVS-SLO-001`, `PVS-SLO-002` | `--category=performance` |
| 08 | [Canary Deployment & Rollback Failures](runbooks/canary_rollback_failures.md) | `PVS-DLV-003` | `--category=config` |
| 09 | [Feature Flag Evaluation & WebSocket Sync Issues](runbooks/feature_flag_sync_issues.md) | `PVS-DLV-004`, `PVS-DLV-005` | `--category=integration` |

### 3. Orchestration, Persistence & Evaluation
| # | Runbook | Primary Error Codes | CLI Filter |
| :---: | :--- | :--- | :--- |
| 10 | [Evaluation Pipeline & Golden Dataset Errors](runbooks/evaluation_pipeline_errors.md) | `PVS-EVAL-003`, `PVS-ADPT-009` | `--category=integration` |
| 11 | [State Machine & Workflow DAG Failures](runbooks/state_machine_failures.md) | `PVS-ORCH-001`, `PVS-ORCH-002` | `--category=integration` |
| 12 | [Memory Backend, Checkpoint & Cache Failures](runbooks/memory_backend_failures.md) | `PVS-ORCH-003`, `PVS-ORCH-004`, `PVS-PERF-002`, `PVS-PERF-003` | `--category=integration` |
| 13 | [Distributed Saga Compensation Failures](runbooks/saga_compensation_failures.md) | `PVS-ORCH-005`, `PVS-ORCH-006` | `--category=integration` |
| 14 | [PostgreSQL Connection & Migration Errors](runbooks/postgres_migration_errors.md) | `PVS-DB-001`, `PVS-DB-002`, `PVS-PERF-004` | `--category=dependency` |
| 15 | [Outcome Attribution & Experiment Power Warnings](runbooks/outcome_attribution_warnings.md) | `PVS-OUT-004`, `PVS-OUT-005`, `PVS-EXP-006` | `--category=integration` |

### 4. Security, Authorization & Zero-Trust Sandboxing
| # | Runbook | Primary Error Codes | CLI Filter |
| :---: | :--- | :--- | :--- |
| 16 | [Cedar Authorization Policy Denials](runbooks/cedar_policy_denials.md) | `PVS-SEC-001`, `PVS-SEC-002` | `--category=config` |
| 17 | [Prompt Injection Alerts & False Positives](runbooks/prompt_injection_false_positives.md) | `PVS-SEC-003` | `--category=integration` |
| 18 | [Secret Detection, PII & Poisoning Alerts](runbooks/secret_detection_alerts.md) | `PVS-SEC-004`, `PVS-SEC-005` | `--category=integration` |
| 19 | [gVisor, Seccomp & AppArmor Sandbox Failures](runbooks/gvisor_sandbox_failures.md) | `PVS-SEC-009`, `PVS-NET-005`, `PVS-CFG-006` | `--category=integration` |
| 20 | [Falco Runtime Security Alerts](runbooks/falco_runtime_alerts.md) | `PVS-SEC-010` | `--category=performance` |

## Related Documentation

- [Documentation Hub](../README.md)
- [On-Call Quick Reference (Legacy Deployment Runbooks)](../runbooks/oncall-quick-reference.md)
- [15-SLO Monitoring Guide](../monitoring/slo-guide.md)
- [Zero-Trust Sandbox Incident Response](../security/incident-response-runbook.md)
