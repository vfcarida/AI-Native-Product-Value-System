# Contract Testing Guide — Pact v3 (All 6 LLM Adapters, W2-02 / W2-03)

Consumer-driven **Pact Specification v3.0.0** contract suites in `tests/contracts/` guard the boundary between `ProductValueSystem` and all **6 LLM adapters** (**OpenAI**, **Anthropic Claude**, **Google Gemini**, **AWS Bedrock Converse**, **Azure OpenAI**, and **Ollama**), catching breaking wire-level drift before merge at **`$0`**.

---

## 1. Architecture & Directory Layout

```text
tests/contracts/
├── pact_dsl.py                        # Like / EachLike / Term matchers, transports & JSON writer
├── breaking_change_detector.py        # Recursive breaking / non-breaking / addition classifier + CLI
├── compatibility_matrix.json          # Version & deprecation matrix for all 6 adapters
├── pacts/                             # Generated Pact v3 contracts (6 files, 41 interactions)
│   ├── ProductValueSystem-OpenAI.json
│   ├── ProductValueSystem-Anthropic.json
│   ├── ProductValueSystem-Gemini.json
│   ├── ProductValueSystem-Bedrock.json
│   ├── ProductValueSystem-AzureOpenAI.json
│   └── ProductValueSystem-Ollama.json
├── baselines/                         # Committed snapshots for offline PR breaking-change diffs
├── consumer/                          # 38 offline consumer contract tests ($0)
├── provider/                          # 6 opt-in live provider verification suites
├── test_breaking_changes.py           # 30 offline diff, 0% FP, matrix, secret & CLI tests
├── {openai,anthropic,gemini}_contract.json  # Preserved W2-02 wire-level contracts
└── test_contract_verification.py      # 15 offline + 3 opt-in live W2-02 checks
```

---

## 2. Generated Pact v3 Contracts (6 Providers / 41 Interactions)

| Pact File | Provider | API Version | Verified Scenarios | Interactions |
| --- | --- | --- | --- | ---: |
| `ProductValueSystem-OpenAI.json` | `OpenAI` | `v1` | Chat completion, SSE streaming, tool calling, `429`/`404`/`401`, embeddings (`/v1/embeddings`), embeddings `400` | 8 |
| `ProductValueSystem-Anthropic.json` | `Anthropic` | `2023-06-01` | Messages completion, SSE streaming, tool use, extended context `cache_control` caching, `429`/`404`/`401` (`embed()` raises `NotImplementedError`) | 7 |
| `ProductValueSystem-Gemini.json` | `Gemini` | `v1beta` | `:generateContent`, `:streamGenerateContent?alt=sse`, `functionDeclarations`/`functionCall`, `SAFETY → content_filter`, `:embedContent`, `429`/`404` | 7 |
| `ProductValueSystem-Bedrock.json` | `Bedrock` | `2024-05-converse` | `converse`, `converse_stream`, `cachePoint` caching (90% read discount), `toolConfig`/`toolUse`, `ThrottlingException`, `ServiceUnavailableException`, `ValidationException` | 7 |
| `ProductValueSystem-AzureOpenAI.json` | `AzureOpenAI` | `2024-10-21` | Deployment chat with `api-key`, Microsoft Entra ID Bearer auth, SSE streaming, tool calling, `429`, `404` `DeploymentNotFound` | 6 |
| `ProductValueSystem-Ollama.json` | `Ollama` | `v0.1` | Local `/api/chat` (zero API key), NDJSON streaming, tool calling, authenticated gateway Bearer token, `429`, `404` | 6 |

All authentication headers (`Authorization`, `x-api-key`, `x-goog-api-key`, `api-key`) are automatically scrubbed to `REDACTED` (with Pact v3 regex `matchingRules`) before contracts are persisted, and query-string credential leakage (`key=`, `api_key=`) is rejected outright.

---

## 3. Running Contract Tests

```bash
# 1. Consumer contract suites (6 adapters, 38 tests, $0)
pytest tests/contracts/consumer/ -v -m contract_consumer

# 2. Breaking-change detector, 0% FP regression matrix, secret scan & CLI tests (30 tests, $0)
pytest tests/contracts/test_breaking_changes.py -v

# 3. Full offline contract gate (runs in ci.yml & contract-tests.yml on every PR)
pytest tests/contracts/ -v -m "contract and not integration_real"

# 4. Opt-in live provider verification (requires RUN_REAL_INTEGRATION_TESTS=1 + credentials)
python scripts/verify_provider.py --provider openai --live --update-matrix
python scripts/verify_provider.py --provider all --live
```

Optional native Pact Python bindings are listed in the `[integration-test]` extra (`pip install -e ".[integration-test]"` for `pact-python>=2.2.0`).

---

## 4. Automation Scripts & CI Workflows

- `scripts/publish_contracts.py` — Uploads `tests/contracts/pacts/*.json` to a Pact Broker (`PUT`), tagging branch/version metadata; skips cleanly with exit `0` unless `PACT_BROKER_BASE_URL` is set or `--strict` is supplied.
- `scripts/verify_provider.py` — Runs opt-in live verification for one or all 6 providers and optionally updates `tests/contracts/compatibility_matrix.json`.
- `scripts/update_compatibility_matrix.py` — Refreshes verification timestamps, status (`verified_live`, `verified_consumer_only`, `degraded`, `incompatible`, `unknown`), API/contract versions, and interaction counts.
- `scripts/can_i_deploy.py` — Evaluates `GET /matrix` against a Pact Broker; exits `1` when incompatible (or skips with a warning if unconfigured unless `--strict`).
- `.github/workflows/contract-tests.yml` — Runs `consumer-contracts`, `breaking-change-detection` (with idempotent PR comment `<!-- pvs-contract-diff -->`), `can-i-deploy`, and nightly/manual `provider-verification` (opening a P0 alert issue on real live drift).

---

## Related Guides

- [Pact Broker Setup Guide](pact-broker-setup.md)
- [Contract Versioning Strategy](contract-versioning-strategy.md)
- [Breaking-Change Detection Guide](breaking-change-detection.md)
- [Real Integration Tests Guide](real-integration-tests-guide.md)
- [VCR.py Cassette Management](vcr-cassette-management.md)
- [API Key Setup & Security](api-key-setup.md)
