## Summary

<!-- Provide a clear, concise description of what changed and why. -->

Closes #

## Type of Change

- [ ] Bug fix (non-breaking change fixing an issue)
- [ ] New feature (non-breaking change adding functionality)
- [ ] Breaking change (fix or feature changing existing public API/contract)
- [ ] Documentation or onboarding improvement
- [ ] Refactoring (complexity reduction / maintainability improvement)
- [ ] Performance or FinOps optimization
- [ ] Security hardening or test coverage improvement

## Changes Made

- ...
- ...

## Verification & Testing

```bash
# Paste exact commands used to verify locally
pytest tests/... -v
```

- **Test results**: `X passed, 0 failed`
- **Coverage delta**: *(if applicable)*

## Quality Checklist

**Required:**

- [ ] I have read [CONTRIBUTING.md](CONTRIBUTING.md) and followed [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)
- [ ] Commits follow [Conventional Commits](https://www.conventionalcommits.org/)
- [ ] Unit/integration tests added and passing locally
- [ ] `ruff check --line-length 100` passes with 0 errors
- [ ] `mypy src/product_value_system/` passes with 0 errors
- [ ] Complexity gate passes (`CC <= 15` on changed files via `scripts/check_quality_gates.py`)
- [ ] Documentation & `CHANGELOG.md` updated (if applicable)
- [ ] No secrets, tokens, or PII committed (verified by pre-commit hook)

**Additional (when applicable):**

- [ ] Google-style docstrings added (`interrogate >= 90%`, strict `sphinx -W` 0 warnings)
- [ ] Breaking changes and migration instructions documented below
- [ ] Security / OWASP / Cedar policy implications reviewed

## Breaking Changes

None.

## Reviewer Notes

<!-- Highlight key design trade-offs, ADRs, or areas needing closer review. -->
