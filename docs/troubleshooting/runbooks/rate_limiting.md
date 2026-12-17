# Runbook 06: Rate Limiting & Quota Throttling (HTTP 429)

| Field | Value |
| :--- | :--- |
| **Category** | Adapter / Reliability |
| **Severity** | P1 / SEV-2 |
| **Error Codes** | `PVS-ADPT-007`, `PVS-SEC-008` |
| **CLI Filter** | `pvs-diagnose --category=adapter --fix` |

## Symptoms

- `RateLimitError: Rate limit exceeded, retry after <N>s`
- Upstream provider returns HTTP `429 Too Many Requests` (RPM or TPM ceiling hit)
- `ModelTheftProtector` (OWASP LLM10) throttles high-frequency probing patterns
- Prometheus metric `rate_limit_429_count` spikes across pods

## Impact

- Requests queue or fail, p95 latency increases, and batch evaluation pipelines stall.

## Quick Diagnosis

```bash
# Diagnose adapter & routing status
pvs-diagnose --category=adapter --verbose
pvs-diagnose explain "RateLimitError: 429 Too Many Requests"
```

## Common Root Causes & Remediation

### Cause 1: Provider RPM/TPM Burst Exceeded Without Caching
Repeated identical or near-duplicate prompts exhaust upstream token quotas rapidly.

```bash
# Verify prompt caching configuration and multi-tier hit rates
pvs-diagnose --category=config --verbose
export PVS_CACHE_ENABLED=true
```

### Cause 2: Single-Provider Bottleneck Without Routing Spillover
All traffic pinned to one frontier model (e.g., Claude Opus / GPT-4o) hits org-level rate limits while secondary providers sit idle.

```bash
# Switch routing strategy to balanced cost/latency with automatic fallback
export PVS_ROUTING_STRATEGY="balanced"
pytest tests/routing/ -q
```

### Cause 3: Legitimate Batch Job Flagged by OWASP LLM10 (`ModelTheftProtector`)
High-volume automated evaluation runs can resemble model extraction if they lack an approved service identity.

```bash
# Run OWASP LLM10 verification suite and audit caller quota configuration
pytest tests/security/test_owasp_complete.py -k theft -q
```

## Verification & Prevention

- Honor provider `Retry-After` headers with jittered exponential backoff.
- Enable Anthropic extended context caching (up to 90% cost & token-budget savings on repeated prefixes).
- Configure alert thresholds when sustained 429 rate exceeds 1% of traffic.

## Escalation

Request an upstream tier/quota increase from the provider account team and temporarily shed non-critical batch jobs.

Back to [Troubleshooting Hub](../index.md) · [Quick Reference](../quick_reference.md).
