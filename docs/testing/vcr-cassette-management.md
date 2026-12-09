# VCR.py Cassette Management Guide (W2-02)

Adapter integration fixtures live in `tests/cassettes/` using the **VCR.py YAML v1** format (`version: 1`, `interactions: [...]`) paired with an LF-normalized SHA-256 manifest at `tests/cassettes/.hashes.json`.

---

## 1. Architecture (`VCRCassetteTransport`)

Because all repository adapters speak native provider REST & SSE protocols over `httpx.AsyncClient` with an injectable `transport`, `tests/integration_real/vcr_transport.py` provides `VCRCassetteTransport(httpx.AsyncBaseTransport)`:

- Replays both unary JSON responses and incremental async SSE streams (`text/event-stream`) line-by-line without global socket monkey-patching.
- Matches requests by `(method, scheme, host, port, path, query)` after scrubbing sensitive query strings (`key`, `api_key`, `apikey`, `access_token`).
- Supports `build_vcr_instance()` when the optional `vcrpy>=6.0.0` extra is installed (`pip install -e ".[integration-test]"`).
- Tags baseline fixtures clearly in `metadata.recording_source`:
  - `synthetic_wire_fixture` — wire-accurate sanitized baseline checked in when no live provider keys are attached.
  - `live_recording` — automatically written whenever a cassette is recorded from an upstream HTTP endpoint.

### Record Modes (`VCR_RECORD_MODE`)

| Mode | Behavior | Recommended Context |
|---|---|---|
| `none` | Strict offline replay; raises `CassetteMissError` on missing cassette or unmatched request | CI/CD and default local verification |
| `once` | Replays if cassette file exists; forwards live and persists YAML only when missing | Adding a brand-new integration test |
| `new_episodes` | Replays matched interactions and records unmatched ones | Expanding a multi-turn test |
| `all` | Always hits live provider API and overwrites cassette file | Periodic refresh after provider API upgrades |

---

## 2. Recording, Refreshing & Cleaning Cassettes

```bash
# Preview exact pytest command without making network calls
python scripts/record_cassettes.py --provider openai --mode success_only --dry-run

# Re-record all OpenAI cassettes and update tests/cassettes/.hashes.json
python scripts/record_cassettes.py --provider openai --mode all

# Re-record all providers (success paths only; keep deterministic error fixtures)
python scripts/record_cassettes.py --provider all --mode success_only

# Remove cached YAML files for a single provider
python scripts/record_cassettes.py --clean --provider gemini

# Recompute SHA-256 lock file after manual review
python scripts/record_cassettes.py --update-hashes
```

During live recording, `AsyncTokenBucketRateLimiter` paces requests per provider (`openai`: 60 QPM, `anthropic`: 100 QPM, `gemini`: 50 QPM) to prevent quota exhaustion.

---

## 3. Sanitization & Validation Gate

Before persisting any recorded response, `VCRCassetteTransport` strips:
- **Headers**: `authorization`, `api-key`, `x-api-key`, `x-goog-api-key`, `proxy-authorization`, `cookie`, `set-cookie`, `x-auth-token` (replaced with `["REDACTED"]`).
- **Query parameters**: `key`, `api_key`, `apikey`, `access_token`.
- **Body secrets**: recursive JSON scrubbing plus regex replacement for bearer tokens and OpenAI, Anthropic, and Google API key prefixes.

Always run `scripts/validate_cassettes.py` before committing updated cassettes:

```bash
# Fast schema + header sanitization + regex + W1-02 detector + SHA-256 check
python scripts/validate_cassettes.py --check-hashes

# Full Presidio + spaCy NLP scan
python scripts/validate_cassettes.py --check-hashes --use-ml

# Machine-readable JSON output for CI scripts
python scripts/validate_cassettes.py --check-hashes --json
```

---

## 4. Commit Checklist

1. Inspect `git diff tests/cassettes/` to confirm no sensitive payloads or tokens were recorded.
2. Confirm `python scripts/validate_cassettes.py --check-hashes` exits `0` with `0 secrets leaked`.
3. Re-run `VCR_RECORD_MODE=none pytest tests/integration_real/test_*_adapter_real.py -v` offline to verify deterministic replay.
4. Commit both the updated `*.yaml` files and `tests/cassettes/.hashes.json`.

---

## Related Guides

- [Real Integration Tests Guide](real-integration-tests-guide.md)
- [Contract Testing Guide (Pact v3)](contract-testing-guide.md)
- [API Key Setup & Security](api-key-setup.md)
