# Feature Flags Quickstart (W3-03)

The self-hosted Feature Flag Service extends the existing YAML-based EVO-015 module
(`FeatureFlagService` / `RolloutController`) with a LaunchDarkly-compatible Python SDK
(`FeatureFlagClient`), a FastAPI REST + WebSocket API backed by PostgreSQL 14+, a React Admin
UI, and optional LLM adapter hooks.

## 1. Install Optional Dependencies

```bash
pip install -e ".[feature-flags]"
```

Core SDK caching and HTTP transport depend only on `httpx` (already listed in core dependencies).
PostgreSQL persistence uses `asyncpg` via [007_feature_flags.sql](../../migrations/postgres/007_feature_flags.sql).

## 2. Configure Environment Variables

Never embed credentials in source code or [feature_flags.yaml](../../config/feature_flags.yaml).
Export them from your shell, HashiCorp Vault, or AWS External Secrets Operator:

```bash
export FEATURE_FLAG_API_URL="http://localhost:8000"
export FEATURE_FLAG_API_KEY="<admin-key>"
export FEATURE_FLAG_VIEWER_API_KEY="<optional-readonly-key>"
export DATABASE_URL="postgresql://<user>:<secret>@localhost:5432/feature_flags"
```

## 3. Apply the PostgreSQL Migration and Start the API

```bash
psql "$DATABASE_URL" -f migrations/postgres/007_feature_flags.sql
uvicorn product_value_system.api.feature_flags_api:app --host 0.0.0.0 --port 8000
```

When `DATABASE_URL` is omitted (local evaluation), the service uses `InMemoryFlagRepository`.

## 4. Evaluate Flags in Python

```python
import asyncio
from product_value_system.feature_flags import FeatureFlagClient, FlagContext

async def main() -> None:
    async with FeatureFlagClient(cache_ttl=10.0, default_enabled=False) as client:
        await client.initialize()
        ctx = FlagContext(user_id="user-123", attributes={"region": "US", "tier": "premium"})

        if client.is_enabled("enable_claude_opus", ctx):
            print("Routing user to Claude Opus")

        variant = client.get_variant("prompt_variant_test", ctx, default="control")
        print("Assigned variant:", variant)

        # LaunchDarkly-style aliases are also provided:
        _ = client.bool_variation("enable_claude_opus", ctx, default=False)
        _ = client.string_variation("prompt_variant_test", ctx, default="control")

asyncio.run(main())
```

### Fail-Safe Behavior

- Cache hits evaluate synchronously in memory with zero network I/O.
- On a cache miss when the API is unreachable, the SDK reuses the last expired cache entry
  (`stale_cache_fallback:*`) when available; otherwise it returns `default` / `default_enabled`
  (`False` by default).
- Sync `evaluate()` uses a thread-safe `httpx.Client` (never `asyncio.run()`), so it is safe to
  invoke inside running FastAPI or `asyncio` loops.

## 5. Adapter Integration

Pass `feature_flag_client` to `BedrockAdapter`, `GeminiModelAdapter`, or `OpenAIModelAdapter` and
supply `user_id` or `flag_context` on `invoke()` / `complete()`:

```python
from product_value_system.adapters.openai_adapter import OpenAIModelAdapter
from product_value_system.feature_flags import FeatureFlagClient, FlagContext

flags = FeatureFlagClient(local_flags=[{"key": "enable_gpt4o", "enabled": True, "rollout": {"percentage": 100}}])
adapter = OpenAIModelAdapter(feature_flag_client=flags)
response = await adapter.invoke(
    [{"role": "user", "content": "Summarize Q4 product value drivers."}],
    flag_context=FlagContext(user_id="user-123", attributes={"tier": "enterprise"}),
)
```

Default adapter flag keys:

| Adapter | Model Flag | Override Model | Prompt A/B Flag | Runtime Toggles |
| :--- | :--- | :--- | :--- | :--- |
| `BedrockAdapter` | `enable_claude_opus` | `anthropic.claude-opus-4-20250514-v1:0` | `prompt_variant_test` | `enable_retry_logic` |
| `GeminiModelAdapter` | `enable_gemini_pro` | `gemini-2.5-pro` | `prompt_variant_test` | `enable_caching`, `enable_retry_logic` |
| `OpenAIModelAdapter` | `enable_gpt4o` | `gpt-4o` | `prompt_variant_test` | `enable_caching`, `enable_retry_logic` |

## Related Guides

- [Admin UI Guide](./admin-ui-guide.md)
- [Targeting Rules Reference](./targeting-rules.md)
- [Gradual Rollout Guide](./gradual-rollout-guide.md)
- [REST & WebSocket API Reference](./api-reference.md)
