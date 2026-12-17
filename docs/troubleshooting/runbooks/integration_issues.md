# Runbook 04: Adapter & Ecosystem Integration Issues

| Field | Value |
| :--- | :--- |
| **Category** | Integration / Dependencies |
| **Severity** | P2 / SEV-3 |
| **Error Codes** | `PVS-ADPT-006`, `PVS-ADPT-010` |
| **CLI Filter** | `pvs-diagnose --category=integration --verbose` |

## Symptoms

- `ModuleNotFoundError` or `ImportError` when activating optional subsystems (`anthropic`, `boto3`, `tinytroupe`, `presidio-analyzer`, `redis`)
- `OllamaModelAdapter` fails to connect to `http://localhost:11434`
- Vision/multimodal request rejected due to image size or MIME type
- Jira, Mixpanel, or GitHub integration webhook returns HTTP 4xx/5xx

## Impact

- Optional capabilities degrade or raise `ImportError` until the corresponding optional extra is installed.
- External telemetry or issue-tracking sync pauses.

## Quick Diagnosis

```bash
# Validate all 10 integration checks and 7 dependency checks
pvs-diagnose --category=integration --verbose
pvs-diagnose --category=dependency --verbose

# Verify top-level package exports resolve cleanly
pytest tests/unit/test_docs_truth.py -k test_top_level_all_exports -q
```

## Common Root Causes & Remediation

### Cause 1: Missing Optional Dependency Extra
The package keeps core installs lightweight; specialized adapters and ML tools are installed via extras in `pyproject.toml`.

```bash
# Install required optional extras
pip install -e ".[dev,diagnostics,anthropic,bedrock,caching,routing]"
pvs-diagnose --category=dependency
```

### Cause 2: Local Ollama Daemon Not Running or Model Not Pulled
```bash
# Verify Ollama service and pull target model
ollama list
ollama pull llama3.2
export OLLAMA_HOST="http://localhost:11434"
pvs-diagnose --category=adapter --verbose
```

### Cause 3: Unsupported Multimodal Image Payload
Ensure image attachments use `image/png`, `image/jpeg`, `image/gif`, or `image/webp`, stay under 5 MB, and strip `data:image/...;base64,` prefixes before encoding.

## Verification & Prevention

- Run Pact contract tests (`pytest tests/contracts/ -q`) whenever upgrading provider SDK versions.
- Validate real provider behavior via opt-in VCR integration tests (`tests/integration/real/`).

## Escalation

If an upstream vendor changed an API contract (breaking response schema), capture the failing Pact interaction and open a P1 adapter compatibility issue.

Back to [Troubleshooting Hub](../index.md) · [Quick Reference](../quick_reference.md).
