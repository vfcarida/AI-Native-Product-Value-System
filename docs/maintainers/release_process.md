# Release Process & Zenodo DOI Workflow

Releases follow [Semantic Versioning 2.0.0](https://semver.org/) (`MAJOR.MINOR.PATCH`) and integrate with **Zenodo** for persistent academic DOIs.

## 1. Pre-Release Verification Checklist

Run the full local release verification gate on a clean `main` branch:

```bash
ruff check --line-length 100 src/product_value_system/ tests/ scripts/
mypy src/product_value_system/
interrogate src/product_value_system/ -c pyproject.toml --fail-under=90
python -m sphinx -W --keep-going -b html docs docs/_build/html
python scripts/generate-lockfile.py --check
python scripts/check_quality_gates.py --baseline config/quality_baseline.json
pvs-diagnose --category=all --json
pytest tests/community/ tests/devx/ tests/metrics/ tests/diagnostics/ tests/unit/test_docs_truth.py -q
```

## 2. Prepare Version & Citation Metadata

1. Update `CHANGELOG.md` with release date and categorized summary.
2. Synchronize `version` and `date-released` in `CITATION.cff` (and validate via `cffconvert --validate --infile CITATION.cff`).
3. Keep `pyproject.toml`, `src/product_value_system/__version__.py`, and `web/package.json` synchronized on package version bumps.

## 3. Tag & Publish GitHub Release

```bash
git tag -a vX.Y.Z -m "Release vX.Y.Z: <summary>"
git push origin main --follow-tags
```

Create a GitHub Release from tag `vX.Y.Z` including contributor credits and highlights from `CHANGELOG.md`.

## 4. Zenodo DOI Minting & Citation Update

1. Enable the repository in https://zenodo.org/account/settings/github/ (one-time setup; `.zenodo.json` supplies full metadata).
2. Publishing a GitHub Release automatically triggers Zenodo archival and mints a version-specific DOI (`10.5281/zenodo.<id>`) plus a concept DOI.
3. Update `CITATION.cff` (`doi:` and `preferred-citation.doi:`) and `README.md` with the minted concept/version DOI in the next follow-up commit and re-validate with `cffconvert --validate`.

Back to [Maintainer Hub](index.md).
