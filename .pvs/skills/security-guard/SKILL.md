---
name: security-guard
description: Enforce OWASP LLM Top 10, secret hygiene, and fail-closed authorization checks on changed code.
paths:
  - src/**/*.py
  - web/src/**/*.ts
  - web/src/**/*.tsx
---

# Security Guard Procedural Skill

When reviewing or editing production modules in this repository:

1. Never execute untrusted strings via `eval`, `exec`, or `subprocess(..., shell=True)`.
2. Never hardcode API keys, bearer tokens, or signing secrets; use environment variables or AWS Secrets Manager.
3. Preserve fail-closed HMAC verification on webhook routes and BFF HttpOnly cookie auth in `web/`.
4. Keep Cedar authorization parity validated via `python scripts/validate-policy-sync.py`.

forbid_pattern: \bpickle\.loads\s*\(
