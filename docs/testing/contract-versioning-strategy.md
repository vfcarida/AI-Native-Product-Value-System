# Contract Versioning Strategy (W2-03)

Consumer contracts follow **Semantic Versioning (`MAJOR.MINOR.PATCH`)** stored under `metadata.contractVersion` inside each `tests/contracts/pacts/ProductValueSystem-<Provider>.json` file and mirrored in `tests/contracts/compatibility_matrix.json`.

## SemVer Bump Rules

| Bump | Change Classification | Examples | Baseline Refresh Required? |
| --- | --- | --- | --- |
| **MAJOR** (`1.0.0 → 2.0.0`) | `breaking` | Removing an interaction, changing HTTP method/path or response status, dropping a required query param or response field, narrowing JSON scalar type, replacing a non-null field with `null`, adding a required request header, or increasing request `min` cardinality | Yes — with ADR/PR justification & synchronized adapter migration |
| **MINOR** (`1.0.0 → 1.1.0`) | `addition` / relaxed contract | Adding a new interaction (e.g., batch endpoint), accepting a new optional response field or header, relaxing a required request header or array `min` cardinality | Yes — copy updated `pacts/*.json` into `baselines/` |
| **PATCH** (`1.0.0 → 1.0.1`) | Cosmetic `non-breaking` | Refreshing a matcher-guarded example value (`Like`/`Term`), clarifying `providerStates` text | Optional (only when changing saved baseline copy) |

## Provider API Version Compatibility Matrix

The single machine-readable source of truth lives in `tests/contracts/compatibility_matrix.json`:

| Adapter Key | Provider | Current API Version | Deprecated Versions Tracked | Operations Covered | Interactions |
| --- | --- | --- | --- | --- | ---: |
| `openai` | `OpenAI` | `v1` | `v1-legacy-completions` (sunset `2024-01-04`) | chat, stream, tools, embed, errors | 8 |
| `anthropic` | `Anthropic` | `2023-06-01` | `2023-01-01` (sunset `2024-09-01`) | chat, stream, tools, prompt caching, errors (`embed()` → `NotImplementedError`) | 7 |
| `gemini` | `Gemini` | `v1beta` | — | chat, stream, tools, safety filter, embed, errors | 7 |
| `bedrock` | `Bedrock` | `2024-05-converse` | — | converse, converse_stream, tools, `cachePoint` caching, errors | 7 |
| `azure_openai` | `AzureOpenAI` | `2024-10-21` | `2023-05-15` (sunset `2025-04-02`) | deployment chat (`api-key` & Entra ID Bearer), stream, tools, errors | 6 |
| `ollama` | `Ollama` | `v0.1` | — | local `/api/chat`, NDJSON stream, tools, gateway Bearer auth, errors | 6 |

`test_compatibility_matrix_consistency` (`@pytest.mark.regression`) enforces that `provider_name`, `adapter_class`, `current_api_version`, `contract_version`, and `interaction_count` (`41` total) never drift from the generated Pact files.

## Verification Status Semantics

- `verified_consumer_only`: Consumer tests verified the adapter against Pact v3 contracts offline (`$0`), with no live provider call recorded yet.
- `verified_live`: Live provider verification passed against the real upstream API (timestamps stored in both `last_verified` and `last_live_verified`).
- `degraded`: Last scheduled/manual live verification failed — investigate provider release notes and run the breaking-change workflow.
- `incompatible`: Upstream API contract change breaks the adapter; requires a **MAJOR** contract bump and adapter release.

## Updating the Matrix & Baselines

```bash
# After an intentional non-breaking or major adapter contract update:
pytest tests/contracts/consumer/ -v -m contract_consumer
cp tests/contracts/pacts/ProductValueSystem-*.json tests/contracts/baselines/

# Record a live verification run:
python scripts/update_compatibility_matrix.py \
  --provider anthropic \
  --api-version 2023-06-01 \
  --contract-version 1.0.0 \
  --status verified_live
```

## Safe Migration Protocol (Expand & Contract)

1. **Expand**: Add the new optional fields or versioned interaction in `tests/contracts/consumer/test_<provider>_contract.py` with `Like`/`EachLike`/`Term` matchers (**MINOR** bump).
2. **Verify**: Run live verification (`python scripts/verify_provider.py --provider <key> --live --update-matrix`) against the target provider API version.
3. **Cut over**: Update the adapter default API version and move the previous version into `deprecated_api_versions` with its `sunset_date` and `migration_note`.
4. **Contract**: After the sunset date passes, remove legacy expectations in a dedicated **MAJOR** contract update.
