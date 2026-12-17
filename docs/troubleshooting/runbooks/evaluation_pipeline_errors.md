# Runbook 07: Evaluation Pipeline & Golden Dataset Errors

| Field | Value |
| :--- | :--- |
| **Category** | Evaluation / Quality Gate |
| **Severity** | P1 / SEV-2 (CI Merge Gate Blocker) |
| **Error Codes** | `PVS-EVAL-003`, `PVS-ADPT-009`, `PVS-SEC-007` |
| **CLI Filter** | `pvs-diagnose --category=integration --verbose` |

## Symptoms

- `GoldenDatasetIntegrityCheck` reports missing file, malformed JSONL line, or SHA-256 mismatch
- `StructuredOutputError`: model response fails JSON extraction or Pydantic schema validation
- Regression gate blocks merge due to correctness, coherence, trajectory, or behavioral score drop
- `MisinformationGuard` (OWASP LLM09) flags low-confidence factual claims

## Impact

- CI/CD quality gates block pull request merges until regression or dataset corruption is resolved.

## Quick Diagnosis

```bash
# Verify golden dataset integrity and integration checks
pvs-diagnose --category=integration --verbose

# Run golden dataset & trajectory evaluation suites
pytest tests/evaluation/ -q
```

## Common Root Causes & Remediation

### Cause 1: Corrupted or Accidentally Modified Golden Dataset JSONL
```bash
# Inspect git diff on golden datasets and verify SHA-256 integrity
git status tests/fixtures/golden_datasets/
python -c "import hashlib, pathlib; p = pathlib.Path('tests/fixtures/golden_datasets/product_value_v1.jsonl'); print(hashlib.sha256(p.read_bytes()).hexdigest())"
```

### Cause 2: Prompt / Model Change Caused Structured Output Schema Failure
Lower sampling temperature (`0.0–0.2`), reinforce explicit JSON schema constraints in the system prompt, and inspect `StructuredOutputError.raw_output`.

```bash
# Run structured output & behavioral evaluation tests
pytest tests/unit/ -k structured -q
```

### Cause 3: Real Quality Regression Detected by Statistical Gate
Compare current vs. baseline metrics by stratified category (happy path, edge case, failure mode) using `TrajectoryEvaluator` and `BehavioralEvaluator` before touching any threshold. **Never lower evaluation thresholds blindly to force a green build.**

## Verification & Prevention

- Version every golden dataset change alongside updated baseline metrics and ADR justification.
- Run behavioral & trajectory evaluation locally before pushing prompt or routing updates.

## Escalation

If a baseline shift originates from an upstream provider silent model update, pin the exact model snapshot version and notify AI Quality Engineering.

Back to [Troubleshooting Hub](../index.md) · [Quick Reference](../quick_reference.md).
