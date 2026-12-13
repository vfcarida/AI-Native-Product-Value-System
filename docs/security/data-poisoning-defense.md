# Training Data Poisoning Defense Guide — OWASP LLM03 (`SEC-003`)

> **Package**: `product_value_system.security.data_poisoning`

---

## 1. Threat Model

Fine-tuning and RAG curation pipelines face four primary poisoning vectors:
- **Backdoor Trigger Injection (BadNets)**: Rare repeated tokens (`cf`, `@@`, `...`) or invisible zero-width Unicode smuggling designed to trigger malicious outputs at inference time.
- **Distribution Shift Poisoning**: Bulk insertion of out-of-distribution synthetic text to skew model tone or bias.
- **Label-Flipping Attacks**: Intentionally mislabeled examples within supervised fine-tuning classes.
- **Contamination & Injection**: Prompt-injection strings, raw credentials, or duplicate flooding embedded into training corpora.

---

## 2. Defense Controls

| Class | File | Mechanism |
| :--- | :--- | :--- |
| `DataPoisonDetector` | `data_poisoning/poison_detector.py` | 2-sample KS test + binned KL divergence against baseline, IsolationForest outlier detection, per-class label z-score checks, BadNets & zero-width trigger scan |
| `TrainingDataValidator` | `data_poisoning/data_validator.py` | Canonical SHA-256 dataset manifest digest, record length bounds, duplicate ratio cap, prompt-injection & secret/PII contamination scan |
| `SecureTrainingPipeline` | `data_poisoning/secure_training.py` | Fail-closed intake gate recording `DatasetProvenance` and optionally quarantining suspicious sample indices |

---

## 3. Usage & Runbook

```python
from product_value_system.security.data_poisoning import (
    DataPoisonDetector,
    SecureTrainingPipeline,
)

baseline = {"texts": verified_baseline_samples}
pipeline = SecureTrainingPipeline(
    poison_detector=DataPoisonDetector(baseline_distribution=baseline),
    quarantine_suspicious=False,  # Fail-closed in production
)

audit = pipeline.prepare_dataset(
    dataset_id="pvs-finetune-2026-q4",
    records=candidate_records,
    labels=candidate_labels,
    expected_sha256=expected_digest,
)
if not audit.approved:
    raise RuntimeError(f"Training halted: {audit.reason}")
```

**Response Runbook on `REJECT`**:
1. Preserve `audit.to_dict()` and `audit.quarantined_indices` for forensic review.
2. Verify upstream dataset SHA-256 against the curated storage manifest.
3. Re-run with `quarantine_suspicious=True` only in staging after AppSec sign-off on quarantined samples.
