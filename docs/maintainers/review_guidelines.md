# Maintainer Code Review Guidelines

Effective, respectful code reviews keep architecture clean while empowering contributors to succeed.

## 1. Review SLAs

- **Initial acknowledgement**: Within **48 hours**
- **Substantive review**: Within **72 hours**
- **Follow-up after author changes**: Within **48 hours**

## 2. Technical Review Checklist

1. **Scope & Design**: Does the PR solve one cohesive problem cleanly? Are breaking changes backed by an approved `[RFC]`?
2. **Code Complexity**: Verify `scripts/check_quality_gates.py` passes (`CC <= 15` on every changed/added function, zero trend regression).
3. **Correctness & Edge Cases**: Check error handling (actionable `ActionableError` / `remediation_steps`), async safety, timeouts, and null/empty boundary cases.
4. **Tests & Mutation Quality**: Confirm `pytest` covers happy paths + edge cases (`>= 85%` coverage on new modules, `>= 75%` mutation score on critical logic).
5. **Security & Governance**: Verify zero hardcoded secrets, OWASP LLM controls preserved, Cedar policy parity (`make validate-policies`), and `requirements.lock` parity.
6. **Documentation & Types**: Confirm strict `mypy` (`0` errors), Google-style docstrings (`interrogate >= 90%`), strict Sphinx (`-W`, `0` warnings), and `CHANGELOG.md` updated.

## 3. Constructive Review Feedback

- Label comments explicitly: `[blocking]`, `[suggestion]`, `[nit]`, or `[question]`.
- Explain *why* a change matters and offer a concrete snippet or runbook link.
- Merge using **Squash and Merge** with a clean Conventional Commit title.

Back to [Maintainer Hub](index.md).
