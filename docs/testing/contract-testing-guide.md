# Contract Testing Guide — Pact v3 (W2-02)

Consumer-driven contract tests in `tests/contracts/` guard the HTTP boundary between `ProductValueSystem` adapters and external LLM providers (**OpenAI**, **Anthropic**, **Google Gemini**), failing CI merges immediately if an adapter violates method, endpoint path, query parameter, auth header, or JSON payload contracts.

---

## 1. Contract Files (Pact Specification v3.0.0)

| File | Provider | Verified Interactions |
|---|---|---|
| `tests/contracts/openai_contract.json` | `OpenAI` | Chat completion, SSE streaming, embeddings (`/v1/embeddings`), rate limit (`429`), nonexistent model (`404`) |
| `tests/contracts/anthropic_contract.json` | `Anthropic` | Messages (`/v1/messages`), SSE streaming, `tool_use`, extended context prompt caching (`anthropic-beta: prompt-caching-2024-07-31`), rate limit (`429`) |
| `tests/contracts/gemini_contract.json` | `GoogleGemini` | `:generateContent`, `:streamGenerateContent?alt=sse`, `:embedContent`, `functionDeclarations` / `functionCall`, `SAFETY` filter block |

---

## 2. How Verification Works (`test_contract_verification.py`)

1. **Schema Validation** (`test_pact_v3_contract_schema_validity`): verifies Pact `3.0.0` metadata, `consumer.name == "ProductValueSystem"`, non-empty interactions, and `apiVersionCompatibility` blocks.
2. **Version Compatibility Matrix** (`test_contract_version_compatibility_matrix`): cross-checks contract model lists against live adapter registries (`OpenAIAdapter.PRICING`, `OpenAIEmbeddingAdapter.MODEL_DIMENSIONS`, `AnthropicAdapter.SUPPORTED_MODELS`, `GeminiAdapter.PRICING`).
3. **Consumer HTTP Verification** (`_PactV3MockTransport`): executes unmodified adapters against each contract interaction and asserts:
   - Exact HTTP `method`, `path`, and query parameters (and strictly forbids `key=` / `api_key=` credentials inside query strings).
   - Required headers (`Authorization: Bearer ...`, `anthropic-version: 2023-06-01`, `anthropic-beta`, `x-api-key`, `x-goog-api-key`, `Content-Type: application/json`).
   - Required nested JSON body fields and scalar/collection types.
   - Accurate parsing of responses into `ModelResponse`, `ModelChunk`, float vectors, `RateLimitError`, and `ModelError`.
4. **Live Provider Verification** (`test_verify_*_provider_live`): opt-in checks marked `@pytest.mark.contract` + `@pytest.mark.integration_real` that validate live endpoints when `RUN_REAL_INTEGRATION_TESTS=1` and credentials are present.

---

## 3. API Version Compatibility Matrix

| Provider | Base URL | API Version / Header | Supported Chat Models | Embedding Models |
|---|---|---|---|---|
| **OpenAI** | `https://api.openai.com/v1` | `v1` | `gpt-4o`, `gpt-4o-mini`, `gpt-4-turbo`, `gpt-4`, `gpt-3.5-turbo` | `text-embedding-3-small`, `text-embedding-3-large`, `text-embedding-ada-002` |
| **Anthropic** | `https://api.anthropic.com` | `anthropic-version: 2023-06-01` (`prompt-caching-2024-07-31`) | `claude-3-5-sonnet-20241022`, `claude-3-5-haiku-20241022`, `claude-3-5-haiku-latest`, `claude-sonnet-4-20250514`, `claude-opus-4-20250514` | None (`NotImplementedError`) |
| **Google Gemini** | `https://generativelanguage.googleapis.com/v1beta` | `v1beta` (`x-goog-api-key`) | `gemini-2.5-pro`, `gemini-2.5-flash`, `gemini-2.0-flash`, `gemini-2.0-flash-lite`, `gemini-1.5-pro`, `gemini-1.5-flash` | `text-embedding-004` |

---

## 4. Running Contract Tests

```bash
# Offline Pact v3 consumer verification (runs on every PR in ci.yml)
pytest tests/contracts/ -v -m "contract and not integration_real"

# Include opt-in live provider verification (requires API keys)
RUN_REAL_INTEGRATION_TESTS=1 pytest tests/contracts/ -v -m contract
```

Optional native Pact Python bindings can be installed via `pip install -e ".[integration-test]"` (`pact-python>=2.2.0`).

---

## 5. Evolving a Contract

1. Update the relevant `tests/contracts/<provider>_contract.json` file and bump `metadata.contractVersion` (semver) + `apiVersionCompatibility.verifiedDate`.
2. Add or update the matching assertion in `tests/contracts/test_contract_verification.py`.
3. If the wire format changed upstream, re-record affected VCR cassettes via `scripts/record_cassettes.py`.
4. Confirm `pytest tests/contracts/ -v -m "contract and not integration_real"` passes before opening the PR.

---

## Related Guides

- [Real Integration Tests Guide](real-integration-tests-guide.md)
- [VCR.py Cassette Management](vcr-cassette-management.md)
- [API Key Setup & Security](api-key-setup.md)
