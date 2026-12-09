# Real Integration Tests Guide (W2-02)

This guide explains how to run the W2-02 LLM adapter integration suite covering **OpenAI**, **Anthropic Claude**, and **Google Gemini** in both **deterministic VCR.py replay mode (`$0`)** and **live provider recording/execution mode**.

---

## 1. Suite Inventory

All W2-02 tests exercise the unmodified `httpx.AsyncClient` adapters (`OpenAIModelAdapter`, `OpenAIEmbeddingAdapter`, `AnthropicModelAdapter`, `GeminiModelAdapter`, `GeminiEmbeddingAdapter`) through the actual HTTP serialization and SSE parsing pipeline:

| Suite File | Tests | Markers | Focus |
|---|---:|---|---|
| `tests/integration_real/test_openai_adapter_real.py` | **16** | `integration_real`, `openai` | `invoke()`, SSE `stream()`, early stop, `embed()` / `embed_batch()` (1536-dim), system prompt, `max_tokens`, `temperature`, tools, structured JSON + cache tokens, 429 retry/error, timeout, 404, 401, 400, concurrency |
| `tests/integration_real/test_anthropic_adapter_real.py` | **16** | `integration_real`, `anthropic` | `invoke()`, `chat()`, SSE `stream()`, early stop, `embed()` (`NotImplementedError`), system prompt, `max_tokens`, `temperature`, `tool_use`, extended context caching (`AnthropicCacheStats`), HTTP 400 cache fallback, multimodal vision (`image_url` -> native `image`), 429 retry/error, timeout, 404/401/529, empty messages, concurrency |
| `tests/integration_real/test_gemini_adapter_real.py` | **15** | `integration_real`, `gemini` | `invoke()` (`:generateContent`), header-only `x-goog-api-key` (never `?key=`), SSE `stream()` (`?alt=sse`), early stop, `embed()` / `embed_batch()` (768-dim), `systemInstruction` + cached tokens, `MAX_TOKENS -> length`, `temperature`, `functionCall`, `SAFETY -> content_filter`, 429 `RESOURCE_EXHAUSTED`, timeout, 404, 403/400, concurrency |
| `tests/integration_real/test_adapter_parity.py` | **11** | `integration_real`, `parity` | Cross-adapter response contract, SSE multi-chunk streaming, system prompt, `temperature=0`, `max_tokens`, `Tool`/`ToolCall` parity, `Usage` & `calculate_cost()`, 429 `RateLimitError`, 401/403 `ModelError`, timeout `NetworkError`, empty-message & embedding parity |
| `tests/integration_real/test_cassettes_integrity.py` | **5** | `integration_real` | 43-cassette YAML v1 schema/sanitization/SHA-256 lock, live recording credential scrubbing, strict `CassetteMissError`, `AsyncTokenBucketRateLimiter`, retry backoff helper, `record_cassettes.py --dry-run` |

Legacy opt-in live suites in `tests/integration_real/` (`test_openai_real.py`, `test_anthropic_real.py`, `test_cedar_policy_real.py`, `test_docker_sandbox_real.py`, `test_end_to_end_discovery.py`, `test_end_to_end_build.py`) remain intact and share `RealIntegrationCostTracker` (`$0.05/test`, `$0.50/run` from `tests/integration_real/cost_limits.yaml`).

---

## 2. Running Modes

### Deterministic Replay Mode (CI Default, `$0`, Zero Network)

```bash
# Linux / macOS
VCR_RECORD_MODE=none pytest \
  tests/integration_real/test_openai_adapter_real.py \
  tests/integration_real/test_anthropic_adapter_real.py \
  tests/integration_real/test_gemini_adapter_real.py \
  tests/integration_real/test_adapter_parity.py \
  tests/integration_real/test_cassettes_integrity.py \
  -v -m integration_real

# Filter to a single provider or error-handling paths
VCR_RECORD_MODE=none pytest tests/integration_real/ -v -m "integration_real and openai"
VCR_RECORD_MODE=none pytest tests/integration_real/ -v -m "integration_real and error"
```

```powershell
# Windows PowerShell
$env:VCR_RECORD_MODE = "none"
pytest tests/integration_real/test_*_adapter_real.py tests/integration_real/test_adapter_parity.py tests/integration_real/test_cassettes_integrity.py -v
```

### Live Recording / Execution Mode (Requires Provider API Keys)

```bash
export OPENAI_API_KEY="<your-openai-api-key>"
export ANTHROPIC_API_KEY="<your-anthropic-api-key>"
export GEMINI_API_KEY="<your-gemini-api-key>"

# Record only missing cassettes
VCR_RECORD_MODE=once pytest tests/integration_real/test_openai_adapter_real.py -v

# Re-record all success cassettes against live APIs and refresh SHA-256 lock
python scripts/record_cassettes.py --provider all --mode success_only

# Run live provider contract checks (opt-in)
RUN_REAL_INTEGRATION_TESTS=1 pytest tests/contracts/ -v -m "contract and integration_real"
```

### Performance Benchmarks (`pytest-benchmark`)

```bash
VCR_RECORD_MODE=none pytest tests/benchmarks/test_adapter_performance.py -v -s -m benchmark
```

Enforces `P95 < 5.0s` per adapter, `< 10.0s` cross-adapter parity latency, `>= 2.0x` concurrent speedup over sequential invocations, streaming SSE overhead bounds, and prompt timeout cancellation.

---

## 3. CI/CD Workflows

- **`.github/workflows/ci.yml`**:
  - `contract-tests` runs on **every push and PR** (validates all 43 VCR cassettes with `--check-hashes` and executes Pact v3 consumer contract verification; blocks merge on breaking contract drift).
  - `integration-tests-real` runs opt-in via **`workflow_dispatch`** or the **`integration-real` PR label** in strict `VCR_RECORD_MODE=none` replay mode (uploads `tests/cassettes/` on failure).
- **`.github/workflows/integration-real.yml`**:
  - Runs nightly (`03:00 UTC`) and on `workflow_dispatch`: `vcr-replay-and-benchmarks` runs strict VCR replay, Pact v3 contracts, and adapter benchmarks; `integration-real` executes live sandbox/provider checks when secrets are configured.

---

## Related Guides

- [VCR.py Cassette Management](vcr-cassette-management.md)
- [Contract Testing Guide (Pact v3)](contract-testing-guide.md)
- [API Key Setup & Security](api-key-setup.md)
- [4-Tier Testing Guide](../../tests/README.md)
