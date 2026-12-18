# First Contribution Tutorial

Complete this hands-on walkthrough to make your first high-quality contribution following every automated repository gate.

## 1. Create a Feature Branch

```bash
git checkout -b feat/my-first-contribution
```

## 2. Practice Exercise: Add a Diagnostic Check or DevX Test

A great starter task is adding a focused test in `tests/devx/` or a read-only check in `src/product_value_system/diagnostics/health_checks/`. Follow three golden rules:

1. **Keep Cyclomatic Complexity `<= 15`**: Extract small helper methods early ([Refactoring Playbook](../metrics/refactoring_playbook.md)).
2. **Write Google-Style Docstrings**: All public classes and methods must be documented (`interrogate >= 90%`, blank line before `- ` bullet lists for strict Sphinx `-W`).
3. **Use Actionable Errors**: Raise `ActionableError` with concrete copy-paste `remediation_steps` and a runbook link.

## 3. Run Local Quality Gates Before Committing

```bash
# 1. Lint & format (line-length 100)
ruff check --line-length 100 src/product_value_system/ tests/

# 2. Strict static type checking
mypy src/product_value_system/

# 3. Complexity & trend ratchet check (changed files <= 15 CC)
python scripts/check_quality_gates.py --changed-files <your-modified-files>

# 4. Run targeted tests + doc-link integrity check
pytest tests/devx/ tests/unit/test_docs_truth.py -v

# 5. Docstring coverage & strict Sphinx build
interrogate src/product_value_system/ -c pyproject.toml --fail-under=90
python -m sphinx -W --keep-going -b html docs docs/_build/html
```

## 4. Commit & Open a Pull Request

The repository `.git/hooks/pre-commit` hook automatically scans staged changes for leaked secrets/PII. Never bypass hooks (`--no-verify` is prohibited).

```bash
git add <files>
git commit -m "feat(devx): concise summary of change"
```

Include before/after test results and complexity verification in your PR description.

Back to [Onboarding Hub](index.md) · Next: [Day-1 Onboarding Checklist](checklist.md).
