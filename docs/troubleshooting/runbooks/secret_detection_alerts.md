# Runbook 13: Secret Detection, PII & Poisoning Alerts

| Field | Value |
| :--- | :--- |
| **Category** | Security / DLP / OWASP LLM03 & LLM06 |
| **Severity** | P0 / SEV-1 (Confirmed Leak), P1 (Quarantined Dataset) |
| **Error Codes** | `PVS-SEC-004`, `PVS-SEC-005` |
| **CLI Filter** | `pvs-diagnose --category=integration --verbose` |

## Symptoms

- `HybridSecretDetector` flags API keys, private keys, passwords, credit cards, SSNs, or PII in user prompts, LLM outputs, or logs
- Pre-commit hook or CI secret scan blocks a commit
- `DataPoisoningDetector` (OWASP LLM03) quarantines a fine-tuning or RAG dataset due to anomaly score or checksum mismatch

## Impact

- Credential or PII leakage causes immediate GDPR/HIPAA/PCI-DSS compliance exposure and potential account takeover.
- Poisoned training/RAG data corrupts downstream model behavior.

## Quick Diagnosis

```bash
# Verify HybridSecretDetector and OWASP 10/10 controls
pvs-diagnose --category=integration --verbose

# Run secret detection & OWASP complete security suites
pytest tests/security/test_owasp_complete.py -q
```

## Common Root Causes & Remediation

### Cause 1: Real Secret Pasted in Prompt, Code, or Config (`PVS-SEC-004`)
1. **Assume compromise**: Immediately revoke and rotate the leaked credential in the owning provider console.
2. **Scrub** the secret from git history or log retention sinks if persisted.
3. **Redact** using `HybridSecretDetector.redact(text)` at input and output boundaries.
4. Confirm `.env` is ignored via `pvs-diagnose --category=config`.

### Cause 2: Presidio / spaCy ML Model Unavailable in Minimal Environment
`HybridSecretDetector` gracefully runs regex fast-path when `use_ml=False` or spaCy models are absent. To enable full ML entity recognition:

```bash
pip install -e ".[security-ml]"
python -m spacy download en_core_web_sm
```

### Cause 3: Dataset Integrity or Poisoning Anomaly (`PVS-SEC-005`)
Verify SHA-256 dataset provenance, inspect quarantined outlier samples, and never bypass `DataPoisoningDetector` for external data feeds.

## Verification & Prevention

- Keep `.git/hooks/pre-commit` active on all developer workstations.
- Review [Secret Detection Guide](../../security/secret-detection.md) and [Data Poisoning Defense](../../security/data-poisoning-defense.md).

## Escalation

Any confirmed production PII/credential leak is a SEV-1 incident — invoke [Emergency Procedures](../emergency_procedures.md) and notify Security & Legal/Compliance immediately.

Back to [Troubleshooting Hub](../index.md) · [Quick Reference](../quick_reference.md).
