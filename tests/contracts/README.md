# Pact v3 Contract Tests Quick Reference

Consumer-driven Pact Specification `3.0.0` contract suites covering all 6 LLM adapters in `src/product_value_system/adapters/`.

## Layout

- `pact_dsl.py` — Pact v3 matcher DSL (`Like`, `EachLike`, `Term`), body verifier, `PactHttpTransport`, `PactBedrockClient`, and deterministic JSON writer.
- `breaking_change_detector.py` — Deep structural diff classifier (`breaking`, `non-breaking`, `addition`) and CLI.
- `consumer/` — 38 offline consumer contract tests generating `41` interactions across all 6 adapters (`$0`).
- `provider/` — 6 opt-in live provider verification suites (`RUN_REAL_INTEGRATION_TESTS=1` + provider env vars).
- `pacts/` — Generated sanitized Pact v3 files (`ProductValueSystem-<Provider>.json`).
- `baselines/` — Committed baseline snapshots compared on every PR for breaking changes.
- `compatibility_matrix.json` — Tracked adapter, API version, deprecation window, and verification status registry.
- `test_breaking_changes.py` — Offline PR breaking-change gate, 0% false-positive matrix, secret hygiene, and script CLI tests.
- `{openai,anthropic,gemini}_contract.json` & `test_contract_verification.py` — Initial W2-02 wire-level schema verification suites (preserved for backward compatibility).

## Common Commands

```bash
# Run offline consumer contract tests (regenerates pacts/*.json only on semantic change)
pytest tests/contracts/consumer/ -v -m contract_consumer

# Run all offline contract & breaking-change tests (same gate as CI)
pytest tests/contracts/ -v -m "contract and not integration_real"

# Diff a candidate contract against its baseline via CLI
python tests/contracts/breaking_change_detector.py \
  --old tests/contracts/baselines/ProductValueSystem-OpenAI.json \
  --new tests/contracts/pacts/ProductValueSystem-OpenAI.json \
  --fail-on-breaking

# Opt-in live verification against a provider
python scripts/verify_provider.py --provider openai --live --update-matrix

# Publish contracts & evaluate Can-I-Deploy gate (requires PACT_BROKER_BASE_URL)
python scripts/publish_contracts.py
python scripts/can_i_deploy.py --to-environment production
```

## Full Guides

- [Contract Testing Guide](../../docs/testing/contract-testing-guide.md)
- [Pact Broker Setup](../../docs/testing/pact-broker-setup.md)
- [Contract Versioning Strategy](../../docs/testing/contract-versioning-strategy.md)
- [Breaking-Change Detection](../../docs/testing/breaking-change-detection.md)
