# AI Supply Chain Security Guide — OWASP LLM05 (`SEC-004`)

> **Package**: `product_value_system.security.supply_chain`

---

## 1. Threat Model

AI systems expand the software supply chain beyond Python packages to base weights, LoRA adapters, datasets, and plugins:
- Compromised PyPI packages or unpinned floating dependencies (`>=`)
- Tampered local model artifacts or malicious pickle deserialization (`.pkl`, `.pt`, `.bin`)
- Unverified third-party mirrors or unapproved model licenses

---

## 2. Controls Implemented

| Class | File | Capabilities |
| :--- | :--- | :--- |
| `SBOMGenerator` | `supply_chain/sbom_generator.py` | Catalogs base models, installed Python packages via stdlib `importlib.metadata`, datasets, and plugins; exports JSON and **CycloneDX 1.4** (`bomFormat="CycloneDX"`, `specVersion="1.4"`) |
| `DependencyScanner` | `supply_chain/dependency_scanner.py` | Static offline CVE advisory scanner for AI/ML dependencies, SBOM vulnerability enrichment, and strict `==` pin audit on `requirements.lock` |
| `ModelProvenanceTracker` | `supply_chain/provenance_tracker.py` | Cryptographic SHA-256 artifact checksum verification (`verify_integrity`), provider allowlist, pickle format blocking, and third-party risk grading (`LOW`–`CRITICAL`) |

---

## 3. Usage & Runbook

```python
from pathlib import Path
from product_value_system.security.supply_chain import (
    DependencyScanner,
    ModelProvenanceTracker,
)

tracker = ModelProvenanceTracker()
record = tracker.register_model(
    "claude-sonnet-4",
    provider="anthropic",
    version="4.0",
    source_uri="https://api.anthropic.com",
    license_id="commercial",
    artifact_format="api",
    signed=True,
)
risk = tracker.assess_model_risk(record)
assert risk.approved

sbom = tracker.generate_sbom("claude-sonnet-4")
cyclonedx_payload = sbom.to_cyclonedx()

scanner = DependencyScanner()
lock_report = scanner.scan_lockfile(Path("requirements.lock"))
```

**Response Runbook on Integrity Mismatch / Critical CVE**:
1. Block deployment immediately when `verify_integrity()` returns `False` (`verification_status = "tampered"`).
2. Require `safetensors` or signed managed API endpoints; reject `.pkl`/`.pt` weights from untrusted mirrors.
3. Upgrade affected packages, regenerate `requirements.lock`, and re-export CycloneDX SBOM artifacts in CI.
