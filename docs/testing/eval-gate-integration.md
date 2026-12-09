# CI/CD Evaluation Gate Integration Guide (W2-01)

The **Evaluation Gate** enforces automated quality regression detection on every pull request targeting `main`, preventing prompt, adapter, security detector, or logic regressions from reaching production.

---

## 1. Workflow Architecture

Two GitHub Actions workflows integrate the W2-01 gate:

1. **`.github/workflows/eval-gate.yml`** (standalone + reusable `workflow_call`):
   - **`product-value-eval-gate` job** (always runs at **`$0` cost** by default):
     1. Installs `.[dev,eval]` (includes `scipy` and `pandas`).
     2. Runs `scripts/validate_golden_dataset.py` (`--check-format --check-duplicates --check-pii --check-stratification`).
     3. Runs unit tests for the 4 judges, regression detector, and evaluation framework (`tests/unit/test_judges.py`, `tests/unit/test_regression_detector.py`, `tests/unit/test_eval_framework.py`).
     4. Executes `pytest tests/e2e/test_golden_regression.py -v --tb=short` with `EVAL_RESULTS_OUT=eval_results.json`.
     5. Uploads `eval_results.json` and the committed baseline JSON as the `golden-eval-results` workflow artifact.
     6. Creates or updates a single idempotent Markdown **Pull Request comment** (`<!-- pvs-w2-01-eval-gate -->`) containing pass rate, baseline, relative degradation, chi-square `p`-value, runtime, per-judge scores, and per-category pass rates.
     7. Blocks the merge (`exit 1`) on any regression or threshold breach.
   - **`eval-gate` job** (runs on direct PR/push/dispatch when `mode != 'deterministic'`):
     - Validates the 180 stage golden datasets (`scripts/curate_golden_dataset.py --validate-all`) and runs `tests/eval/test_golden_dataset_regression.py`.
     - Runs live `pvs eval` automatically when `secrets.OPENAI_API_KEY` is configured; skips cleanly with exit 0 if no live key is provisioned.
2. **`.github/workflows/ci.yml`**:
   - Calls `./.github/workflows/eval-gate.yml` (`needs: [test]`, `with: { mode: deterministic }`) as part of the primary CI pipeline.

---

## 2. Quality Gates Enforced

Configured centrally in `eval_config.yaml` (no hardcoded thresholds):

| Quality Gate | Default Threshold | Action on Breach |
|---|---:|---|
| **Minimum Overall Pass Rate** | `>= 95.0%` | Fails CI check & blocks PR merge |
| **Maximum Relative Degradation** | `<= 5.0%` (with `p < 0.05`) | Flags regression & blocks PR merge |
| **Per-Category Pass Rate** | `>= 90.0%` | Fails category test & blocks PR merge |
| **Per-Judge Mean Score** | `>= 0.90` | Fails judge test / logs warning in report |
| **Dataset SHA-256 Lock** | Exact match to `.hash` | Prevents accidental golden dataset drift |
| **PII / Secret Hygiene** | `0` findings | Aborts evaluation before scoring |
| **Latency SLA** | `< 30s` total, `< 500ms` avg judge | Fails performance SLA test |

---

## 3. Running Locally (Deterministic vs. Live LLM)

### Offline Deterministic Mode (`$0`, Default)

```bash
# Full E2E regression suite (260 parametrized samples + aggregate gates)
pytest tests/e2e/test_golden_regression.py -v --tb=short

# Generate eval_results.json locally (same artifact posted to PRs)
EVAL_RESULTS_OUT=eval_results.json pytest tests/e2e/test_golden_regression.py -v

# Standalone CLI gate check
python scripts/update_baseline.py --check-regression --export-results eval_results.json
```

### Opt-In Live Provider Mode (`bedrock`, `anthropic`, `openai`)

```bash
# AWS Bedrock
export EVAL_LIVE_PROVIDER=bedrock
export BEDROCK_MODEL_ID=anthropic.claude-3-5-sonnet-20241022-v2:0
pytest tests/e2e/test_golden_regression.py -v

# Anthropic Claude (uses W1-03 AnthropicAdapter)
export EVAL_LIVE_PROVIDER=anthropic
export ANTHROPIC_API_KEY="your-key"
pytest tests/e2e/test_golden_regression.py -v

# OpenAI
export EVAL_LIVE_PROVIDER=openai
export OPENAI_API_KEY="your-key"
pytest tests/e2e/test_golden_regression.py -v
```

### Environment Variable Overrides

| Variable | Overrides | Default |
|---|---|---|
| `EVAL_CONFIG_PATH` | Path to YAML config | `eval_config.yaml` |
| `EVAL_DATASET_PATH` | `dataset.path` | `tests/fixtures/golden_datasets/product_value_v1.jsonl` |
| `EVAL_BASELINE_PATH` | `baseline.path` | `tests/fixtures/baselines/product_value_v1_baseline.json` |
| `EVAL_PASS_THRESHOLD` | `regression.pass_threshold` | `0.70` |
| `EVAL_LIVE_PROVIDER` | Target adapter (`deterministic` / `bedrock` / `anthropic` / `openai`) | `deterministic` |
| `EVAL_RESULTS_OUT` | Output path for `eval_results.json` report | unset |

---

## 4. Branch Protection & Supply-Chain Hardening

- All GitHub Actions inside `.github/workflows/eval-gate.yml` are **SHA-pinned** (`actions/checkout`, `actions/setup-python`, `actions/upload-artifact`, `actions/github-script`).
- PR comments are restricted to same-repository PRs (`github.event.pull_request.head.repo.full_name == github.repository`) to avoid fork token permission failures.
- To enforce merge blocking on GitHub, mark **`Golden Dataset Regression Gate (W2-01)`** as a required status check under **Settings → Branches → Branch protection rules → `main`**.

---

## 5. Troubleshooting

- **`Golden dataset modified!`**: Run `python scripts/update_baseline.py --update-hash` if the dataset change was intentional, and commit both `.hash` and `product_value_v1_baseline.json`.
- **`Baseline not found`**: Generate the initial baseline with `python scripts/update_baseline.py --update-hash`.
- **`PII/secret detected`**: Run `python scripts/validate_golden_dataset.py --check-pii --use-ml` to identify the exact line number and entity type, then replace with synthetic PII-free placeholders.

---

## Related Guides

- [Golden Dataset Curation Guide](golden-dataset-guide.md)
- [Statistical Regression Detection Methodology](regression-detection.md)
