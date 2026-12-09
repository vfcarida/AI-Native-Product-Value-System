"""Unit tests for FeatureFlagClient SDK, analytics, adapters, and rollout CLI (W3-03)."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from product_value_system.adapters.bedrock_adapter import BedrockAdapter
from product_value_system.adapters.gemini_adapter import GeminiModelAdapter
from product_value_system.adapters.openai_adapter import OpenAIModelAdapter
from product_value_system.feature_flags.analytics import FlagAnalyticsTracker
from product_value_system.feature_flags.client import FeatureFlagClient, FlagContext

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from gradual_rollout import (  # noqa: E402
    GradualRolloutRunner,
    PrometheusSLOHealthChecker,
    SLOHealthReading,
    parse_stages,
)

pytestmark = [pytest.mark.unit]


@pytest.mark.asyncio
async def test_client_initialize_caches_and_works_inside_running_event_loop() -> None:
    calls = {"list": 0, "get": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/flags":
            calls["list"] += 1
            return httpx.Response(
                200,
                json=[
                    {
                        "key": "enable_feature_x",
                        "enabled": True,
                        "rollout": {"percentage": 100},
                        "variants": [{"key": "treatment_a", "weight": 100}],
                    }
                ],
            )
        calls["get"] += 1
        return httpx.Response(404)

    async with FeatureFlagClient(
        api_url="http://flags.test",
        api_key="unit-key",
        cache_ttl=30.0,
        async_transport=httpx.MockTransport(handler),
        sync_transport=httpx.MockTransport(handler),
    ) as client:
        count = await client.initialize()
        assert count == 1
        ctx = FlagContext(user_id="user-123")
        # Both sync (inside running asyncio loop!) and async resolve purely from cache.
        assert client.is_enabled("enable_feature_x", ctx) is True
        assert client.bool_variation("enable_feature_x", ctx) is True
        assert client.get_variant("enable_feature_x", ctx) == "treatment_a"
        assert client.string_variation("enable_feature_x", ctx) == "treatment_a"
        assert await client.ais_enabled("enable_feature_x", ctx) is True
        assert await client.aget_variant("enable_feature_x", ctx) == "treatment_a"
        assert calls == {"list": 1, "get": 0}
        assert client.cache_stats().hits == 6


def test_client_sync_fetch_caches_subsequent_calls() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.headers["Authorization"] == "Bearer unit-key"
        return httpx.Response(
            200,
            json={"key": "sync_flag", "enabled": True, "rollout": {"percentage": 100}},
        )

    with FeatureFlagClient(
        api_url="http://flags.test",
        api_key="unit-key",
        cache_ttl=30.0,
        sync_transport=httpx.MockTransport(handler),
    ) as client:
        ctx = FlagContext("u-1")
        assert client.is_enabled("sync_flag", ctx) is True
        assert client.is_enabled("sync_flag", ctx) is True
        assert calls == 1


@pytest.mark.asyncio
async def test_client_sync_miss_safe_inside_running_event_loop() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"key": "miss_in_loop", "enabled": True, "rollout": {"percentage": 100}},
        )

    async with FeatureFlagClient(
        api_url="http://flags.test",
        api_key="unit-key",
        sync_transport=httpx.MockTransport(handler),
    ) as client:
        assert client.is_enabled("miss_in_loop", FlagContext("u-2")) is True


def test_client_fallback_on_error_and_stale_cache() -> None:
    should_fail = False

    def handler(_request: httpx.Request) -> httpx.Response:
        if should_fail:
            raise httpx.ConnectError("upstream down")
        return httpx.Response(
            200,
            json={"key": "resilient", "enabled": True, "rollout": {"percentage": 100}},
        )

    with FeatureFlagClient(
        api_url="http://flags.test",
        api_key="unit-key",
        cache_ttl=0.0,
        default_enabled=False,
        sync_transport=httpx.MockTransport(handler),
    ) as client:
        ctx = FlagContext("u-1")
        assert client.is_enabled("resilient", ctx) is True
        should_fail = True
        stale_eval = client.evaluate("resilient", ctx)
        assert stale_eval.enabled is True
        assert stale_eval.reason.startswith("stale_cache_fallback:")

        cold_eval = client.evaluate("never_cached", ctx)
        assert cold_eval.enabled is False
        assert cold_eval.reason.startswith("fallback_on_error:")
        assert client.is_enabled("never_cached", ctx, default=True) is True


def test_client_ws_message_invalidation() -> None:
    client = FeatureFlagClient(
        local_flags=[{"key": "live_flag", "enabled": True, "rollout": {"percentage": 100}}]
    )
    assert client.handle_ws_message({"type": "ping"}) is None
    assert (
        client.handle_ws_message({"type": "flag_updated", "flag_key": "live_flag"}) == "live_flag"
    )
    assert client.cache_stats().size == 0


@pytest.mark.asyncio
async def test_analytics_tracker_outcomes_prometheus_and_flush_requeue() -> None:
    recorded_outcomes: list[tuple[Any, ...]] = []
    tracker = FlagAnalyticsTracker(
        batch_size=2,
        outcome_callback=lambda *args: recorded_outcomes.append(args),
    )
    client = FeatureFlagClient(
        local_flags=[
            {
                "key": "exp_flag",
                "enabled": True,
                "rollout": {"percentage": 100},
                "variants": [{"key": "treatment_a", "weight": 100}],
            }
        ],
        analytics=tracker,
    )
    client.is_enabled("exp_flag", FlagContext("u-1"))
    client.is_enabled("exp_flag", FlagContext("u-2"))
    tracker.record_outcome(
        "exp_flag", "treatment_a", "u-1", success=True, latency_ms=120.5, satisfaction=4.8
    )
    tracker.record_outcome(
        "exp_flag", "treatment_a", "u-2", success=False, latency_ms=420.0, satisfaction=3.2
    )
    summary = tracker.get_flag_analytics("exp_flag")
    assert summary["total_evaluations"] == 2
    assert summary["enabled_rate"] == 1.0
    assert summary["variant_outcomes"]["treatment_a"]["success_rate"] == 0.5
    assert len(recorded_outcomes) == 2

    prom = tracker.render_prometheus_metrics()
    assert 'pvs_feature_flag_evaluations_total{flag_key="exp_flag"' in prom
    assert "pvs_feature_flag_variant_success_rate" in prom

    async def failing_sink(_batch: list[dict[str, Any]]) -> None:
        raise RuntimeError("transient outage")

    with pytest.raises(RuntimeError):
        await tracker.flush(failing_sink)
    assert tracker.pending_count() == 2

    delivered: list[dict[str, Any]] = []
    flushed = await tracker.flush(lambda batch: delivered.extend(batch))
    assert flushed == 2
    assert len(delivered) == 2
    assert tracker.pending_count() == 0


@pytest.mark.asyncio
async def test_bedrock_adapter_feature_flag_model_and_prompt_variant() -> None:
    captured: dict[str, Any] = {}

    class _FakeBedrockClient:
        def converse(self, **kwargs: Any) -> dict[str, Any]:
            captured.update(kwargs)
            return {
                "output": {"message": {"content": [{"text": "ok"}]}},
                "usage": {"inputTokens": 5, "outputTokens": 2},
                "stopReason": "end_turn",
            }

    flags = FeatureFlagClient(
        local_flags=[
            {"key": "enable_claude_opus", "enabled": True, "rollout": {"percentage": 100}},
            {
                "key": "prompt_variant_test",
                "enabled": True,
                "rollout": {"percentage": 100},
                "variants": [{"key": "treatment_a", "weight": 100}],
            },
            {"key": "enable_retry_logic", "enabled": False, "rollout": {"percentage": 0}},
            {"key": "enable_caching", "enabled": True, "rollout": {"percentage": 100}},
        ]
    )
    original_messages = [{"role": "user", "content": "Evaluate feature ROI"}]
    adapter = BedrockAdapter(client=_FakeBedrockClient(), feature_flag_client=flags)
    resp = await adapter.invoke(original_messages, user_id="user-1", region="US")
    assert resp.model == BedrockAdapter.FLAG_MODEL_OVERRIDE
    assert captured["modelId"] == BedrockAdapter.FLAG_MODEL_OVERRIDE
    assert captured["messages"][0]["content"][0]["text"].startswith("[Concise Mode]")
    # Caller input list is never mutated.
    assert original_messages[0]["content"] == "Evaluate feature ROI"


@pytest.mark.asyncio
async def test_gemini_adapter_feature_flag_model_and_prompt_variant() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": "gemini-ok"}]}, "finishReason": "STOP"}
                ],
                "usageMetadata": {"promptTokenCount": 4, "candidatesTokenCount": 2},
            },
        )

    flags = FeatureFlagClient(
        local_flags=[
            {"key": "enable_gemini_pro", "enabled": True, "rollout": {"percentage": 100}},
            {
                "key": "prompt_variant_test",
                "enabled": True,
                "rollout": {"percentage": 100},
                "variants": [{"key": "treatment_b", "weight": 100}],
            },
            {"key": "enable_caching", "enabled": True, "rollout": {"percentage": 100}},
            {"key": "enable_retry_logic", "enabled": True, "rollout": {"percentage": 100}},
        ]
    )
    adapter = GeminiModelAdapter(
        api_key="stub",
        transport=httpx.MockTransport(handler),
        feature_flag_client=flags,
    )
    resp = await adapter.invoke(
        [{"role": "user", "content": "Rank backlog"}],
        flag_context=FlagContext(user_id="user-9", attributes={"tier": "enterprise"}),
    )
    await adapter.client.aclose()
    assert resp.content == "gemini-ok"
    assert "/models/gemini-2.5-pro:generateContent" in captured["path"]
    text = captured["body"]["contents"][0]["parts"][0]["text"]
    assert text.startswith("[Structured Mode]")


@pytest.mark.asyncio
async def test_openai_adapter_feature_flag_model_and_disabled_fallback() -> None:
    seen_models: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        assert "flag_context" not in body
        assert "user_id" not in body
        seen_models.append(body["model"])
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-1",
                "model": body["model"],
                "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 4},
            },
        )

    flags = FeatureFlagClient(
        local_flags=[
            {"key": "enable_gpt4o", "enabled": True, "rollout": {"percentage": 100}},
            {"key": "prompt_variant_test", "enabled": False, "rollout": {"percentage": 0}},
            {"key": "enable_caching", "enabled": True, "rollout": {"percentage": 100}},
            {"key": "enable_retry_logic", "enabled": True, "rollout": {"percentage": 100}},
        ]
    )
    adapter = OpenAIModelAdapter(
        api_key="stub",
        model="gpt-4",
        transport=httpx.MockTransport(handler),
        feature_flag_client=flags,
    )
    await adapter.invoke([{"role": "user", "content": "Hello"}], user_id="user-7")
    flags.set_local_flag({"key": "enable_gpt4o", "enabled": False, "rollout": {"percentage": 0}})
    await adapter.invoke([{"role": "user", "content": "Hello"}], user_id="user-7")
    await adapter.client.aclose()
    assert seen_models == ["gpt-4o", "gpt-4"]


@pytest.mark.asyncio
async def test_gradual_rollout_runner_dry_run_and_prometheus_checker() -> None:
    assert parse_stages("0, 10, 50, 100") == [0, 10, 50, 100]
    runner = GradualRolloutRunner(
        api_url="http://flags.test",
        api_key="k",
        dry_run=True,
    )
    report = await runner.run("demo_flag", stages=(0, 10, 50, 100))
    assert report.status == "dry_run_complete"
    assert len(report.stages) == 4

    def prom_handler(request: httpx.Request) -> httpx.Response:
        q = request.url.params["query"]
        val = "0.025" if "errors_total" in q else "250.0"
        return httpx.Response(
            200, json={"status": "success", "data": {"result": [{"value": [0, val]}]}}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(prom_handler)) as prom_client:
        checker = PrometheusSLOHealthChecker(
            "http://prom.test",
            max_error_rate=0.01,
            max_latency_p95_ms=5000.0,
            http_client=prom_client,
        )
        reading: SLOHealthReading = await checker.check("demo_flag", 10)
        assert reading.healthy is False
        assert "error_rate" in reading.reason


def test_flag_evaluation_p95_under_10ms() -> None:
    client = FeatureFlagClient(
        local_flags=[{"key": "perf_flag", "enabled": True, "rollout": {"percentage": 50}}]
    )
    ctx = FlagContext(user_id="user-123")
    samples_ms: list[float] = []
    for _ in range(1000):
        t0 = time.perf_counter()
        client.is_enabled("perf_flag", ctx)
        samples_ms.append((time.perf_counter() - t0) * 1000.0)
    samples_ms.sort()
    p95_ms = samples_ms[int(len(samples_ms) * 0.95)]
    assert p95_ms < 10.0


@pytest.mark.benchmark
def test_flag_evaluation_performance(benchmark: Any) -> None:
    """Benchmark cached flag evaluation latency (<10ms SLA)."""
    client = FeatureFlagClient(
        local_flags=[{"key": "test_flag", "enabled": True, "rollout": {"percentage": 50}}]
    )
    ctx = FlagContext(user_id="user-123")
    benchmark(client.is_enabled, "test_flag", ctx)
    if benchmark.stats is not None:
        assert benchmark.stats.stats.mean < 0.01


@pytest.mark.asyncio
async def test_client_aevaluate_miss_and_fallback_and_message_prefix() -> None:
    from product_value_system.adapters.model_adapter import Message, Role
    from product_value_system.feature_flags.client import resolve_adapter_flags

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/ok_async"):
            return httpx.Response(
                200,
                json={
                    "key": "ok_async",
                    "enabled": True,
                    "rollout": {"percentage": 100},
                    "variants": [{"key": "treatment_a", "weight": 100}],
                },
            )
        raise httpx.ConnectError("offline")

    async with FeatureFlagClient(
        api_url="http://flags.test",
        api_key="k",
        async_transport=httpx.MockTransport(handler),
        sync_transport=httpx.MockTransport(handler),
    ) as client:
        assert await client.ais_enabled("ok_async", FlagContext("u-1")) is True
        client.invalidate_flag("ok_async")
        assert client.cache_stats().size == 0
        fallback = await client.aevaluate("broken_async", FlagContext("u-1"), default=False)
        assert fallback.enabled is False
        assert fallback.reason.startswith("fallback_on_error:")

        msg = Message(role=Role.USER, content="Compare options")
        res = resolve_adapter_flags(
            client,
            default_model="base-m",
            explicit_model=None,
            messages=[msg],
            model_flag_key="broken_async",
            flag_model_override="alt-m",
            kwargs={"flag_context": FlagContext("u-1")},
            prompt_variant_flag="broken_async",
        )
        assert res.model == "base-m"

        client.set_local_flag(
            {
                "key": "prompt_variant_test",
                "enabled": True,
                "rollout": {"percentage": 100},
                "variants": [{"key": "treatment_a", "weight": 100}],
            }
        )
        client.set_local_flag(
            {"key": "enable_caching", "enabled": True, "rollout": {"percentage": 100}}
        )
        client.set_local_flag(
            {"key": "enable_retry_logic", "enabled": True, "rollout": {"percentage": 100}}
        )
        prefixed = resolve_adapter_flags(
            client,
            default_model="base-m",
            explicit_model=None,
            messages=[msg],
            model_flag_key="broken_async",
            flag_model_override="alt-m",
            kwargs={"flag_context": FlagContext("u-1")},
        )
        assert prefixed.messages[0].content.startswith("[Concise Mode]")
        assert msg.content == "Compare options"


@pytest.mark.asyncio
async def test_client_listen_websocket_handles_ping_refresh_and_reconnect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    from contextlib import asynccontextmanager

    import websockets

    sent_frames: list[str] = []
    connect_calls = 0

    class _FakeWS:
        def __init__(self, frames: list[str]) -> None:
            self._frames = iter(frames)

        def __aiter__(self) -> _FakeWS:
            return self

        async def __anext__(self) -> str:
            try:
                return next(self._frames)
            except StopIteration as exc:
                raise RuntimeError("socket closed") from exc

        async def send(self, data: str) -> None:
            sent_frames.append(data)

    @asynccontextmanager
    async def _fake_connect(_url: str, **_kwargs: Any) -> Any:
        nonlocal connect_calls
        connect_calls += 1
        if connect_calls >= 2:
            raise OSError("connection refused")
        frames = [
            json.dumps({"type": "ping"}),
            json.dumps({"type": "flag_updated", "flag_key": "ws_live"}),
        ]
        yield _FakeWS(frames)

    monkeypatch.setattr(websockets, "connect", _fake_connect)

    def http_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"key": "ws_live", "enabled": True, "rollout": {"percentage": 100}},
        )

    stop = asyncio.Event()
    async with FeatureFlagClient(
        api_url="http://flags.test",
        api_key="k",
        reconnect_delay_sec=0.05,
        async_transport=httpx.MockTransport(http_handler),
    ) as client:
        client.set_local_flag({"key": "ws_live", "enabled": False, "rollout": {"percentage": 0}})
        await client.listen_websocket(stop_event=stop, max_reconnects=2)
        assert sent_frames == [json.dumps({"type": "pong"})]
        assert client.is_enabled("ws_live", FlagContext("u-1")) is True
        assert connect_calls == 2
