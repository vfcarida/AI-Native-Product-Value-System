# Runbook 11: Cedar Authorization Policy Denials

| Field | Value |
| :--- | :--- |
| **Category** | Security / Authorization (Cedar) |
| **Severity** | P1 / SEV-2 |
| **Error Codes** | `PVS-SEC-001`, `PVS-SEC-002` |
| **CLI Filter** | `pvs-diagnose --category=config --verbose` |

## Symptoms

- `PolicyEngine` or `CedarPolicyEvaluator` returns `DENY` for a legitimate agent, user, or tool action
- `CedarPolicySyntaxCheck` fails to parse `policies/agent_authorization.cedar`
- Breaking-change detector flags unintended permission revocation during CI

## Impact

- Agents or operators are blocked from executing tools, deployments, or workflow transitions.
- Conversely, a misconfigured `permit` rule without `forbid` guardrails risks privilege escalation.

## Quick Diagnosis

```bash
# Validate Cedar policy file syntax
pvs-diagnose --category=config --verbose

# Run Cedar unit, coverage, property-based fuzz, and golden regression tests
pytest tests/policy/ -q
```

## Common Root Causes & Remediation

### Cause 1: Explicit `forbid` Rule Precedence (`PVS-SEC-001`)
In Cedar semantics, any matching `forbid` overrides all `permit` rules. Inspect the audit log for `principal`, `action`, `resource`, and `context` attributes (such as `environment == "production"` or missing `approval_id`).

### Cause 2: Missing Principal Role / Attribute in Request Context
OIDC/JWT group mapping (`oidcGroupMapJson`) may omit the required role or environment context attribute.

```bash
# Inspect policy rules and verify against golden authorization decisions
pytest tests/policy/ -k golden -q
```

### Cause 3: Syntax Error in `.cedar` Policy File (`PVS-SEC-002`)
Ensure every `permit(...)` / `forbid(...)` block ends with a semicolon `;` and balanced braces `{}`. Always run `PolicyVersionManager` breaking-change diff before promoting policy versions.

## Verification & Prevention

- Maintain 100% policy rule coverage and 200+ golden authorization decisions in `tests/policy/`.
- Follow [Cedar Policy Testing Framework](../../security/cedar-policy-testing.md) for every policy edit.

## Escalation

Never bypass Cedar authorization in production. Escalate unintended denials affecting SEV-1 operations to Security Engineering On-Call.

Back to [Troubleshooting Hub](../index.md) · [Quick Reference](../quick_reference.md).
