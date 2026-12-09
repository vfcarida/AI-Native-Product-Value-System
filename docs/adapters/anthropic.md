# Anthropic Claude Adapter Guide (W1-03)

`AnthropicAdapter` (`src/product_value_system/adapters/anthropic_adapter.py`) provides full async integration with Anthropic's Messages API (`/v1/messages`), implementing the repository's `ModelAdapter` protocol (`invoke`, `stream`) plus `chat()` and `embed()` parity helpers, **automatic extended context caching (90% read discount)**, **multimodal vision inputs**, **SSE streaming with cache-token accounting**, **secret redaction**, and **HashiCorp Vault secret resolution**.

## Supported Models & Pricing (USD / 1M tokens)

| Model ID | Base Input | Cache Read (0.10x, -90%) | Cache Write (1.25x) | Output |
|---|---:|---:|---:|---:|
| `claude-3-5-sonnet-20241022` *(default)* | \$3.00 | \$0.30 | \$3.75 | \$15.00 |
| `claude-3-5-sonnet-latest` | \$3.00 | \$0.30 | \$3.75 | \$15.00 |
| `claude-3-5-haiku-20241022` | \$0.80 | \$0.08 | \$1.00 | \$4.00 |
| `claude-3-5-haiku-latest` | \$0.80 | \$0.08 | \$1.00 | \$4.00 |
| `claude-sonnet-4-20250514` | \$3.00 | \$0.30 | \$3.75 | \$15.00 |
| `claude-opus-4-20250514` | \$15.00 | \$1.50 | \$18.75 | \$75.00 |
| `claude-3-opus-20240229` | \$15.00 | \$1.50 | \$18.75 | \$75.00 |
| `claude-3-sonnet-20240229` | \$3.00 | \$0.30 | \$3.75 | \$15.00 |
| `claude-3-haiku-20240307` | \$0.25 | \$0.025 | \$0.3125 | \$1.25 |

> Set `strict_model_validation=True` to reject unknown model identifiers at initialization time.

## Quick Start

```python
import asyncio
from product_value_system.adapters import AnthropicAdapter

async def main() -> None:
    async with AnthropicAdapter(
        model="claude-3-5-sonnet-20241022",
        enable_caching=True,
        cache_threshold_tokens=5000,
    ) as adapter:
        # 1. Convenience chat helper
        text = await adapter.chat([{"role": "user", "content": "Summarize DORA metrics."}])
        print(text)

        # 2. Full ModelAdapter.invoke() with usage & cache metrics
        resp = await adapter.invoke([{"role": "user", "content": "Define SLO error budgets."}])
        print(resp.usage, adapter.calculate_cost(resp.usage))
        print(adapter.cache_stats.to_dict())

        # 3. SSE streaming
        async for chunk in adapter.stream([{"role": "user", "content": "List 3 checks."}]):
            print(chunk.delta, end="", flush=True)

asyncio.run(main())
```

## Extended Context Caching (5-Minute Ephemeral TTL)

When `enable_caching=True` (default):
- Any **system message** or **non-final user message** with `>= cache_threshold_tokens` estimated tokens (`~4 chars/token`, default `5000`) automatically receives `cache_control: {"type": "ephemeral"}` (capped at Anthropic's **4** cache breakpoints per request).
- Explicit `cache_control=True` on `Message` or `dict` messages is always preserved.
- Requests carrying any `cache_control` breakpoint automatically include `anthropic-beta: prompt-caching-2024-07-31`.
- **Graceful Degradation**: If Anthropic returns HTTP `400` rejecting `cache_control`, the adapter strips cache markers, increments `cache_stats.degraded_fallbacks`, logs a warning, and retries once without caching.
- **Metrics**: Inspect `adapter.cache_stats` (`AnthropicCacheStats`) for `requests`, `cache_hits`, `cache_misses`, `cache_writes`, `cache_read_tokens`, `cache_creation_tokens`, `hit_rate`, and `estimated_savings_usd` (updated across both `invoke()` and `stream()`).

## Multimodal Vision Support

Both native Anthropic `image` blocks (`source.type = "base64"` or `"url"`) and OpenAI-style `image_url` blocks (`data:image/...;base64,...` or `https://...`) are accepted directly inside `content: [...]` lists and normalized transparently.

## Embeddings

Anthropic does not offer a native embeddings API; `await adapter.embed(text)` raises `NotImplementedError`. Use `OpenAIEmbeddingAdapter`, `GeminiEmbeddingAdapter`, or `LocalHashEmbeddingAdapter` from `product_value_system.adapters`.

## Error Handling & Retries

- **HTTP 429 (`RateLimitError`)**: Retries up to `max_retries` honoring numeric `Retry-After` headers or capped exponential backoff (`min(16s, 2^attempt)`).
- **HTTP 500 / 502 / 503 / 529 (`overloaded_error`)**: Automatic transient retry with exponential backoff.
- **Network Failures (`NetworkError`)**: Retries `httpx.RequestError` with jittered exponential backoff before raising.
- **Secret Redaction**: Response text and error messages are passed through `HybridSecretDetector(use_ml=False).redact()` so credentials never leak into logs or traces.

## Running Tests

```bash
# Offline unit suite (mocked httpx transport, $0)
pytest tests/unit/test_anthropic_adapter.py -v --cov=product_value_system.adapters.anthropic_adapter

# Opt-in real API integration suite (10 tests, requires ANTHROPIC_API_KEY)
pytest tests/integration/test_anthropic_real.py -v -m integration_real
```

## Related Documentation
- [ADR-008: Anthropic Extended Context Caching](../architecture/decisions/ADR-008-anthropic-caching.md)
- [Integrate a New Model Provider](../howto/integrate-model-provider.md)
- [FinOps Cost Management](../COST_MANAGEMENT.md)
