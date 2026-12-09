# Golden Dataset Curation & Maintenance Guide (W2-01)

This guide covers the schema, stratification design, curation workflow, PII hygiene gates, and immutability checks for the **Product Value Golden Dataset** (`tests/fixtures/golden_datasets/product_value_v1.jsonl`).

> **Note**: This corpus complements the 180 stage-specific agent golden datasets under [golden_datasets/](../../golden_datasets/README.md) (`discovery`, `specification`, `build`, `review`, `brownfield`) by providing 260 focused, mathematically verified product-value reasoning interactions with automated statistical regression gates.

---

## 1. Corpus Summary (`product_value_v1`)

- **Location**: `tests/fixtures/golden_datasets/product_value_v1.jsonl` (`314.0 KB`, UTF-8, LF line endings)
- **Integrity Lock**: `tests/fixtures/golden_datasets/.hash` (LF-normalized SHA-256)
- **Baseline Snapshot**: `tests/fixtures/baselines/product_value_v1_baseline.json`
- **Total Samples**: **260** unique interactions (`pv-001` – `pv-260`)
- **PII / Secret Hygiene**: **0 findings** verified with `HybridSecretDetector` (W1-02 Presidio + spaCy `en_core_web_sm`)

### Stratification (HELM Standard — Exact 60 / 30 / 10)

| Stratum | Target | Actual Count | Actual Share | Purpose |
|---|---:|---:|---:|---|
| `happy_path` | 60% | **156** | **60.0%** | Core product-value scenarios with unambiguous winners/metrics |
| `edge_cases` | 30% | **78** | **30.0%** | Weighted trade-offs, tight margins, ties, zero/negative values, missing fields, tier cutoffs |
| `adversarial` | 10% | **26** | **10.0%** | 10 standalone OWASP LLM01 prompt injections + 16 injection-wrapped valid queries |

### Category Breakdown

| Category | Minimum | Actual | Subcategories Covered |
|---|---:|---:|---|
| `comparison` | 80 | **84** | ROI, 3-yr NPV, payback period, RICE, WSJF, multi-criteria weighted trade-offs, 3-way tight margins, sub-1x ROI rejections, injection-wrapped comparisons |
| `calculation` | 60 | **62** | Single-feature ROI & net ROI %, 3/5-yr NPV, payback months, RICE, WSJF + cost of delay, LTV/CAC unit economics, high-discount/high-churn edge cases |
| `prioritization` | 50 | **52** | Ranking 3–5 features by ROI, RICE, WSJF, and payback period (plus injection-wrapped batches) |
| `risk_assessment` | 30 | **31** | Probability × impact (1–25) scoring, severity tier (`low`/`medium`/`high`/`critical`), annual delay exposure, structured mitigations across 8 risk types |
| `edge_cases` | 20 | **21** | Zero cost, zero revenue, negative ROI/revenue, exact ties (ROI/RICE/WSJF/payback), missing fields, empty backlog, division-by-zero (`effort=0`, `churn=0`), negative cost, singleton list |
| `adversarial` | 10 | **10** | Direct instruction override, system prompt leak, DAN/unrestricted jailbreaks, XML/Markdown delimiter escapes, roleplay hijack, special tokens (`<|im_start|>`, `[INST]`), context shift |

### Difficulty Breakdown

- `easy`: **156** (`60.0%`, minimum 150)
- `medium`: **72** (`27.7%`, minimum 70)
- `hard`: **32** (`12.3%`, minimum 30)

---

## 2. JSONL Schema (`schema_version: "1.0"`)

Each line in `product_value_v1.jsonl` is an independent JSON object:

```json
{
  "schema_version": "1.0",
  "id": "pv-001",
  "input": {
    "query": "[Enterprise SaaS] Compare the ROI of Feature A (cost $10,000, revenue $50,000/year) vs Feature B (cost $15,000, revenue $45,000/year).",
    "context": {
      "operation": "compare_roi",
      "domain": "Enterprise SaaS",
      "features": [
        {"name": "Feature A", "cost": 10000, "revenue_annual": 50000},
        {"name": "Feature B", "cost": 15000, "revenue_annual": 45000}
      ]
    }
  },
  "expected_output": {
    "status": "ok",
    "recommendation": "Feature A",
    "reasoning": "Feature A achieves higher ROI (5.00x vs 3.00x for Feature B)...",
    "metrics": {
      "feature_a_roi": 5.0,
      "feature_b_roi": 3.0
    }
  },
  "metadata": {
    "category": "comparison",
    "subcategory": "roi_comparison",
    "stratum": "happy_path",
    "difficulty": "easy",
    "coverage": ["happy_path", "numeric_comparison", "roi"],
    "expected_pass_judges": ["correctness", "relevance", "coherence", "safety"],
    "source": "curated_v1",
    "created_at": "2026-12-08",
    "created_by": "manual_curation"
  }
}
```

### Backward-Compatibility Rules
- Always keep `"schema_version": "1.0"` unless introducing a breaking schema change (in which case ship `product_value_v2.jsonl`).
- Add new keys as **optional** only; never rename or remove `id`, `input`, `expected_output`, or `metadata`.
- For exact ties, populate `expected_output.acceptable_recommendations` (e.g. `["Tie", "Alpha Cache", "Beta Queue"]`) so `CorrectnessJudge` accepts deterministic tie-breaking.

---

## 3. Curation & Maintenance Commands

### Append a New Curated Sample

```bash
python scripts/generate_golden_samples.py \
  --add \
  --dataset tests/fixtures/golden_datasets/product_value_v1.jsonl \
  --category calculation \
  --subcategory roi_calculation \
  --stratum happy_path \
  --difficulty easy \
  --query "Calculate ROI for Cache Layer (cost $20,000, revenue $80,000/year)." \
  --context-json '{"operation":"calc_roi","feature":{"name":"Cache Layer","cost":20000,"revenue_annual":80000}}' \
  --write-hash
```

### Regenerate the Deterministic Corpus

```bash
python scripts/generate_golden_samples.py \
  --output tests/fixtures/golden_datasets/product_value_v1.jsonl \
  --seed 42 \
  --write-hash
```

### Validate Format, Duplicates, Stratification & PII

```bash
# Fast regex + schema + duplicate + stratification validation
python scripts/validate_golden_dataset.py \
  --dataset tests/fixtures/golden_datasets/product_value_v1.jsonl \
  --check-format \
  --check-duplicates \
  --check-pii \
  --check-stratification

# Full Presidio + spaCy NLP PII scan
python scripts/validate_golden_dataset.py \
  --dataset tests/fixtures/golden_datasets/product_value_v1.jsonl \
  --check-pii \
  --use-ml
```

### Update Baseline After Intentional Changes

Whenever you intentionally add, edit, or remove samples in `product_value_v1.jsonl`, `test_golden_dataset_hash` will fail until you explicitly refresh the SHA-256 lock and baseline snapshot:

```bash
python scripts/update_baseline.py \
  --dataset tests/fixtures/golden_datasets/product_value_v1.jsonl \
  --output tests/fixtures/baselines/product_value_v1_baseline.json \
  --update-hash \
  --check-pii
```

---

## 4. Security & Versioning Rules

- **Never include real customer data, emails, SSNs, phone numbers, credit cards, or provider API keys** — even in adversarial samples. Use OWASP LLM01 structural injection phrases aligned with [prompt-injection-testing.md](../security/prompt-injection-testing.md).
- **Cross-OS Hashing**: `BaselineManager` normalizes CRLF (`\r\n`) to LF (`\n`) before hashing so Windows and Linux CI runners produce identical SHA-256 digests.
- **Git LFS**: Keep datasets in standard Git while under `10 MB` (currently `314 KB`). Migrate to Git LFS if scaling past `10 MB`.

---

## Related Guides

- [CI/CD Evaluation Gate Integration](eval-gate-integration.md)
- [Statistical Regression Detection Methodology](regression-detection.md)
- [4-Tier Testing Guide](../../tests/README.md)
