# API Key Setup & Security Guide for Integration Tests (W2-02)

Running the W2-02 VCR replay suite and Pact v3 consumer contracts requires **zero API keys** (`$0`). Supply provider credentials **only** when recording fresh VCR cassettes or executing opt-in live provider checks.

---

## 1. Supported Environment Variables

Copy [`.env.example`](../../.env.example) to `.env` (git-ignored) for local live sessions:

```bash
cp .env.example .env
```

| Variable | Provider | Recommended Cost-Effective Test Model | Typical Auth Header |
|---|---|---|---|
| `OPENAI_API_KEY` | OpenAI | `gpt-3.5-turbo` / `gpt-4o-mini` | `Authorization: Bearer <key>` |
| `ANTHROPIC_API_KEY` | Anthropic Claude | `claude-3-5-haiku-20241022` | `x-api-key: <key>` |
| `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) | Google Gemini | `gemini-1.5-flash` | `x-goog-api-key: <key>` (never query param) |
| `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` / `AWS_REGION` | AWS Bedrock | `anthropic.claude-3-5-sonnet-20241022-v2:0` | SigV4 |
| `VCR_RECORD_MODE` | VCR transport | `none` (default) \| `once` \| `new_episodes` \| `all` | — |
| `RUN_REAL_INTEGRATION_TESTS` | Opt-in gate | `1` to enable live calls; omit / `0` otherwise | — |

---

## 2. Shell Configuration Examples

### Linux / macOS (`bash` / `zsh`)

```bash
export OPENAI_API_KEY="<your-openai-api-key>"
export ANTHROPIC_API_KEY="<your-anthropic-api-key>"
export GEMINI_API_KEY="<your-gemini-api-key>"
export VCR_RECORD_MODE="once"
```

### Windows PowerShell

```powershell
$env:OPENAI_API_KEY = "<your-openai-api-key>"
$env:ANTHROPIC_API_KEY = "<your-anthropic-api-key>"
$env:GEMINI_API_KEY = "<your-gemini-api-key>"
$env:VCR_RECORD_MODE = "once"
```

---

## 3. GitHub Actions Secrets

Configure repository or environment secrets under **Settings → Secrets and variables → Actions**:

- `OPENAI_API_KEY` — consumed by nightly `.github/workflows/integration-real.yml` and optional live `pvs eval`.
- `ANTHROPIC_API_KEY` — consumed by nightly `.github/workflows/integration-real.yml` and `test_verify_anthropic_provider_live`.
- `GEMINI_API_KEY` — consumed by nightly `.github/workflows/integration-real.yml` and `test_verify_gemini_provider_live`.

For AWS EKS / Bedrock pipelines, prefer **OIDC role assumption** over static IAM keys (see [AWS EKS Bootstrap & Deploy Guide](../operations/eks-bootstrap-and-deploy.md)).

---

## 4. Security & Cost Guardrails

- **Dedicated low-quota test keys**: use separate, project-scoped keys with strict monthly spend caps (never production keys).
- **Automated spend abort**: `tests/integration_real/conftest.py` enforces `max_cost_per_test = $0.05` and `max_cost_per_run = $0.50` (`tests/integration_real/cost_limits.yaml`) during live runs.
- **Zero-leak enforcement**:
  1. Never commit `.env` or paste real keys into source files, fixtures, or PR descriptions.
  2. Run `python scripts/validate_cassettes.py --check-hashes --use-ml` after recording cassettes.
  3. Keep the repository pre-commit secret hook active (`scripts/install-git-hooks.sh`); see [Secret Detection Guide](../security/secret-detection.md).
- **HashiCorp Vault in production**: adapters resolve credentials via `resolve_secret()` (Vault first, environment variable fallback in development); see [Vault Integration](../security/vault-integration.md).

---

## Related Guides

- [Real Integration Tests Guide](real-integration-tests-guide.md)
- [VCR.py Cassette Management](vcr-cassette-management.md)
- [Contract Testing Guide (Pact v3)](contract-testing-guide.md)
