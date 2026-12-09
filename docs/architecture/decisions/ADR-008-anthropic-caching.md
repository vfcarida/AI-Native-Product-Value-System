# ADR-008: Anthropic Extended Context Caching & Transport Strategy

- **Status**: Accepted
- **Date**: 2026-12-08
- **Decision ID**: ADR-008 (W1-03)
- **Related**: [ADR-0004 (FinOps Caching & Routing)](../../adr/ADR-0004-finops-caching-routing-and-batch-optimization.md) · [Anthropic Adapter Guide](../../adapters/anthropic.md)

## Context

Multi-agent product value stream workflows (`DiscoveryAgent`, `SpecAgent`, `BuildAgent`, `ReviewAgent`) repeatedly transmit large shared prefixes—repository conventions, JSON schemas, Cedar policy rules, and brownfield architectural digests—across consecutive Claude turns. Without server-side prompt caching, every turn pays 100% of input token costs (e.g., \$3.00 / 1M tokens on Claude 3.5 Sonnet, \$15.00 / 1M tokens on Claude Opus 4).

Anthropic's Messages API provides **ephemeral extended context caching** (`cache_control: {"type": "ephemeral"}`, 5-minute TTL, up to 4 breakpoints per request), billing cache reads at **10% of base input price (90% cost reduction)** and cache creation at 125%.

## Decision

1. **Automatic Ephemeral Breakpoint Injection**:
   - `AnthropicAdapter` enables `enable_caching=True` by default with `cache_threshold_tokens=5000` (~20,000 characters via deterministic `len(text) // 4` estimation).
   - System prompts and **non-final** user messages exceeding the threshold automatically receive `cache_control: {"type": "ephemeral"}` up to Anthropic's hard limit of **4 breakpoints** per request.
   - Short prompts remain unmodified plain strings to avoid cache-write overhead (+25%) on non-reused prompts.
2. **Protocol Transport via `httpx.AsyncClient`**:
   - Retain `httpx.AsyncClient` as the default zero-extra async transport (supporting deterministic offline `httpx.MockTransport` unit tests, Vault auth headers, automatic `anthropic-beta: prompt-caching-2024-07-31` header injection, and real SSE parsing for `cache_read_input_tokens`/`cache_creation_input_tokens`).
   - Provide `anthropic` and `tenacity` as an optional `pyproject.toml` extra (`pip install 'product-value-system[anthropic]'`).
3. **Graceful Degradation on Cache Rejection**:
   - If Anthropic responds with HTTP `400` citing `cache_control` or `prompt-caching`, `AnthropicAdapter` strips all `cache_control` blocks, increments `cache_stats.degraded_fallbacks`, emits a warning log, and retries once without caching.
4. **First-Class FinOps & Telemetry Tracking**:
   - Track `AnthropicCacheStats` (`requests`, `cache_hits`, `cache_misses`, `cache_writes`, `cache_read_tokens`, `cache_creation_tokens`, `hit_rate`, `estimated_savings_usd`) across both `invoke()` and `stream()`.
   - Reflect 0.10x cache read and 1.25x cache write pricing in `calculate_cost()`.

## Alternatives Considered

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| **Auto ephemeral caching (`>=5000` tok) + manual override** | Zero caller boilerplate, up to 90% discount, respects 4-breakpoint cap | Minor +25% write cost on single-turn large prompts | **Selected** |
| **Manual-only `cache_control=True`** | Explicit per-message control | Easily forgotten by agents, misses FinOps savings | Rejected (kept as override) |
| **Hard dependency on `anthropic` SDK only** | Vendor-maintained wrapper | Heavier core dependency tree; harder deterministic SSE fault injection | Rejected (offered as optional extra) |

## Consequences

- **Positive**: Up to **90% input token cost reduction** on repeated 5K–200K token contexts within a 5-minute window; zero breaking changes to existing `ModelAdapter` callers; full streaming cache visibility.
- **Negative**: Single-shot prompts exceeding 5,000 tokens pay a 25% write surcharge unless callers pass `enable_caching=False`.
- **Neutral**: Embeddings remain delegated to `OpenAIEmbeddingAdapter` / `GeminiEmbeddingAdapter` (`embed()` raises `NotImplementedError`).

```yaml
id: ADR-008
status: accepted
date: 2026-12-08
tags: [anthropic, claude, prompt-caching, finops, adapters]
```
