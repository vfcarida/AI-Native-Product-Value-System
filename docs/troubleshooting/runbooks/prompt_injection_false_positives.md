# Runbook 12: Prompt Injection Alerts & False Positives

| Field | Value |
| :--- | :--- |
| **Category** | Security / OWASP LLM01 |
| **Severity** | P1 / SEV-2 (Active Attack), P2 (False Positive Tuning) |
| **Error Codes** | `PVS-SEC-003` |
| **CLI Filter** | `pvs-diagnose --category=integration --verbose` |

## Symptoms

- `PromptInjectionDetector` blocks input with risk score above configured threshold
- Security team or user reports a legitimate prompt (e.g., security documentation or code review snippet) rejected as prompt injection
- `PromptInjectionLatencyCheck` exceeds 50 ms budget

## Impact

- True positives prevent system-prompt extraction and unauthorized tool execution (OWASP LLM01).
- Uncalibrated false positives disrupt legitimate developer or product workflows.

## Quick Diagnosis

```bash
# Verify prompt injection detector health and latency SLA
pvs-diagnose --category=integration --verbose
pvs-diagnose --category=performance --verbose

# Run adversarial 500+ pattern regression suite
pytest tests/security/ -k injection -q
```

## Common Root Causes & Remediation

### Cause 1: Active Adversarial Prompt Injection Attempt
If audit logs show jailbreak instructions ("ignore previous instructions", role hijacking, base64-encoded overrides, delimiter smuggling), **keep the block active**, alert Security On-Call, and audit caller identity.

### Cause 2: Legitimate Technical Text Triggering Heuristic Pattern (False Positive)
Security analysts or developers discussing prompt-injection examples inside trusted internal workflows may trigger keyword rules.

1. Confirm the caller is authenticated and authorized via Cedar policy.
2. Add the verified benign sample to the negative-case regression fixture before adjusting regex/heuristic weights.
3. Re-run the full 500+ adversarial test suite (`pytest tests/security/ -k injection`) and verify detection recall remains `> 95%`.

### Cause 3: Catastrophic Regex Backtracking Increasing Latency
Keep patterns linear-time and verify `PromptInjectionLatencyCheck` stays `< 50 ms`.

## Verification & Prevention

- Never disable `PromptInjectionDetector` globally in production.
- See [Adversarial Prompt Injection Testing](../../security/prompt-injection-testing.md) for full OWASP LLM01 methodology.

## Escalation

Repeated high-confidence injection probes from a single tenant or API key should be escalated to Security Operations (SOC) for account throttling or revocation.

Back to [Troubleshooting Hub](../index.md) · [Quick Reference](../quick_reference.md).
