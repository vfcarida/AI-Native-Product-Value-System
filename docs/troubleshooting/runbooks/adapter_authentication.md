# Runbook 01: Adapter Authentication Failures

| Field | Value |
| :--- | :--- |
| **Category** | Adapter / Authentication |
| **Severity** | P0 / SEV-1 (Production), P2 (Local Dev) |
| **Error Codes** | `PVS-AUTH-001`, `PVS-AUTH-002`, `PVS-AUTH-003`, `PVS-AUTH-004`, `PVS-AUTH-005` |
| **CLI Filter** | `pvs-diagnose --category=adapter --verbose` |

## Symptoms

- `AuthenticationError: Authentication failed for <provider> adapter`
- HTTP `401 Unauthorized` or `403 Forbidden` from Anthropic, OpenAI, Gemini, Azure OpenAI, or AWS Bedrock (`AccessDeniedException`)
- `AdapterAuthenticationCheck`, `AnthropicKeyFormatCheck`, `OpenAIKeyFormatCheck`, or `BedrockRegionConfigCheck` reports `FAILED` or `WARNING`

## Impact

- Live LLM calls fail and fall back to secondary providers (if routing fallback is enabled) or return errors to callers.
- Automated evaluation gates and agent loops stall when no healthy fallback adapter is available.

## Quick Diagnosis

```bash
# Run all 10 adapter diagnostic checks
pvs-diagnose --category=adapter --verbose --fix

# Confirm which API key environment variables are set (never print secret values)
python -c "import os; print({k: bool(os.getenv(k)) for k in ('ANTHROPIC_API_KEY','OPENAI_API_KEY','GOOGLE_API_KEY','AZURE_OPENAI_API_KEY','AWS_REGION')})"

# Explain a specific error string
pvs-diagnose explain "AuthenticationError: 401 Unauthorized"
```

## Common Root Causes & Remediation

### Cause 1: Missing or Malformed Provider API Key
Anthropic keys start with `sk-ant-`; OpenAI keys start with `sk-`. Trailing newlines or quotes copied from a secret manager frequently cause HTTP 401.

```bash
# Export cleanly without trailing spaces/newlines
export ANTHROPIC_API_KEY="<your-anthropic-api-key>"
export OPENAI_API_KEY="<your-openai-api-key>"

# Re-verify key format and adapter checks
pvs-diagnose --category=adapter
```

### Cause 2: Expired, Revoked, or Billing-Capped Key
Keys rotated in the provider console or organizations exceeding hard spend limits return 401/403.

```bash
# Kubernetes / EKS with External Secrets Operator (force refresh)
kubectl annotate externalsecret pvs-llm-secrets -n pvs \
  force-sync="$(date +%s)" --overwrite
kubectl rollout restart deployment/product-value-system -n pvs
```

### Cause 3: AWS Bedrock IAM / IRSA / Region Mismatch
`BedrockModelAdapter` requires valid STS credentials (IRSA in EKS), a Bedrock-enabled region, and `bedrock:InvokeModel` permission.

```bash
aws sts get-caller-identity
export AWS_REGION="us-east-1"
pvs-diagnose --category=adapter --verbose
```

## Verification & Prevention

- Run `pvs-diagnose --category=adapter` after every secret rotation.
- Store production keys exclusively in AWS Secrets Manager / HashiCorp Vault (never commit `.env`).
- Maintain `MockModelAdapter` for offline `$0` CI tests and configure multi-provider routing fallback.

## Escalation

If rotated credentials still return 401/403 across multiple pods, follow [Emergency Procedures](../emergency_procedures.md) and escalate to Platform Security On-Call.

Back to [Troubleshooting Hub](../index.md) · [Quick Reference](../quick_reference.md).
