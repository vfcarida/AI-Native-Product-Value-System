# Runbook 03: Configuration, Schema & Lockfile Errors

| Field | Value |
| :--- | :--- |
| **Category** | Configuration / Contracts |
| **Severity** | P1 / SEV-2 (Deploy Gate Blocker) |
| **Error Codes** | `PVS-CFG-001`, `PVS-CFG-002`, `PVS-CFG-003`, `PVS-CFG-004`, `PVS-CFG-005`, `PVS-CFG-006` |
| **CLI Filter** | `pvs-diagnose --category=config --verbose` |

## Symptoms

- `yaml.YAMLError`, `pydantic.ValidationError`, or `jsonschema.ValidationError` at startup
- `PyProjectVersionParityCheck` reports mismatch between `pyproject.toml` and `__version__.py`
- `RequirementsLockParityCheck` or CI lockfile gate fails
- `HelmSecurityValuesCheck` flags schema violations against `values.schema.json`

## Impact

- Service startup fails fast (fail-closed) or CI/CD blocks promotion to staging/production.
- Misconfigured SLO, caching, or routing YAML files silently degrade runtime behavior if unvalidated.

## Quick Diagnosis

```bash
# Run all 10 configuration & contract checks
pvs-diagnose --category=config --verbose --fix

# Verify core dependency lockfile parity
python scripts/generate-lockfile.py --check

# Validate all typed configuration contracts
python -c "from product_value_system.contracts.config_schemas import validate_all_configs; print(validate_all_configs())"
```

## Common Root Causes & Remediation

### Cause 1: YAML Syntax or Schema Contract Violation
Tabs, unquoted colons, or missing required keys break `config/*.yaml` parsing.

```bash
# Parse every YAML file under config/ to pinpoint syntax errors
python -c "import pathlib, yaml; [yaml.safe_load(p.read_text(encoding='utf-8')) for p in pathlib.Path('config').rglob('*.yaml')]; print('All YAML valid')"
```

### Cause 2: `requirements.lock` Drift After Editing `pyproject.toml`
Adding or changing core `[project.dependencies]` without regenerating `requirements.lock` breaks supply-chain parity.

```bash
# Regenerate and verify lockfile
python scripts/generate-lockfile.py
python scripts/generate-lockfile.py --check
```

### Cause 3: Package Version Parity or Helm Values Drift
Ensure `pyproject.toml` (`version = ...`) matches `src/product_value_system/__version__.py` (`__version__ = ...`), and ensure Helm overrides preserve required keys in `deploy/helm/product-value-system/values.schema.json`.

```bash
pvs-diagnose --category=config --verbose
```

## Verification & Prevention

- Run `pvs-diagnose --category=config` before opening pull requests.
- Keep optional extras in `[project.optional-dependencies]` so core `requirements.lock` remains minimal and deterministic.
- Never commit `.env` files — check `.gitignore` via `EnvironmentSecurityHygieneCheck`.

## Escalation

For production ConfigMap/Helm schema drift during a release, roll back the Helm release (`helm rollback`) and consult [Canary Rollback Failures](canary_rollback_failures.md).

Back to [Troubleshooting Hub](../index.md) · [Quick Reference](../quick_reference.md).
