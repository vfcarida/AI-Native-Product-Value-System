# Breaking-Change Detection Guide (W2-03)

`tests/contracts/breaking_change_detector.py` performs a recursive structural comparison between baseline and candidate Pact Specification `3.0.0` documents so breaking wire-level drift blocks pull requests before merge.

## Classification Rules

| Severity | Triggers | CI Impact |
| --- | --- | --- |
| `breaking` | Removed interaction; HTTP `method` or `path` changed; query parameter removed; new required request header added; response HTTP `status` changed; top-level or nested response JSON field removed; scalar/container JSON type mismatch (including non-null → `null`); non-empty response array reduced to `[]`; request `matchingRules` array `min` cardinality increased; corrupt/malformed JSON (via `detect_breaking_changes_safe`) | **Fails** pytest (`test_no_breaking_changes_in_contracts`) and CLI (`--fail-on-breaking` exits `1`) |
| `non-breaking` | New optional top-level/nested response field; new response header; removed request header (relaxed); added optional query param or request field; removed request field; matcher-guarded example value changed (`Like`/`Term`); `providerStates` text updated; `metadata.contractVersion` bumped; relaxed request array `min` cardinality | Reported in summary; exit `0` |
| `addition` | Brand-new interaction added to `interactions[]` | Reported in summary; exit `0` |

## Zero False-Positive Regression Guard

`tests/contracts/test_breaking_changes.py` asserts:
- **12 positive breaking-change cases** — each must raise a `breaking` `ContractChange` with field path, old value, and new value.
- **10 non-breaking / additive cases** — **0% false-positive rate** (`has_breaking_changes() is False`).
- **Fail-safe wrapper behavior** (`detect_breaking_changes_safe`):
  - Missing baseline (brand-new provider contract) → returns `[]`.
  - Corrupt JSON or missing `interactions` key → returns a single `breaking` record requiring manual review.

## Running Locally

Compare a single provider contract against its committed baseline:

```bash
python tests/contracts/breaking_change_detector.py \
  --old tests/contracts/baselines/ProductValueSystem-OpenAI.json \
  --new tests/contracts/pacts/ProductValueSystem-OpenAI.json \
  --fail-on-breaking
```

Run the full PR gate (compares all 6 files and optionally exports a report):

```bash
BASELINE_CONTRACTS_DIR=tests/contracts/baselines \
BREAKING_CHANGES_REPORT_OUT=/tmp/contract-diff.txt \
pytest tests/contracts/test_breaking_changes.py -v
```

## How `.github/workflows/contract-tests.yml` Evaluates PRs

1. Checks out the repository with `fetch-depth: 0`.
2. Regenerates all 6 consumer contracts (`pytest tests/contracts/consumer/ -v -m contract_consumer`).
3. Extracts each baseline file cleanly per filename from `origin/main` via `git show "origin/main:tests/contracts/pacts/$fname"` (falling back to `tests/contracts/baselines/` when `origin/main` predates a newly added contract).
4. Runs `tests/contracts/test_breaking_changes.py` and posts or updates an idempotent PR comment (`<!-- pvs-contract-diff -->`) with the formatted diff summary.

## Resolving a Legitimate Breaking Change

1. Confirm whether the change is truly required (e.g., upstream provider retired a field or bumped `api-version`).
2. Document the reason and migration steps in the PR description and `docs/testing/contract-versioning-strategy.md`.
3. Bump `contract_version` (`MAJOR`) in `tests/contracts/consumer/conftest.py` and `tests/contracts/compatibility_matrix.json`.
4. Regenerate `tests/contracts/pacts/*.json`, refresh the matching file under `tests/contracts/baselines/`, and update `CHANGELOG.md`.
