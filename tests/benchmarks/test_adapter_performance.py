"""Adapter latency (P50/P95/P99), concurrency throughput, streaming, and timeout benchmarks.

Runs deterministically over sanitized VCR.py HTTP replay cassettes at ``$0`` by default
(measuring end-to-end payload serialization, ``httpx.AsyncClient`` pipeline, SSE frame parsing,
and async concurrency speedup). Set ``RUN_REAL_INTEGRATION_TESTS=1`` and ``VCR_RECORD_MODE=all``
with provider API keys to profile live upstream provider latencies.
"""

from __future__ import annotations

import asyncio
import math
import time
from typing import Any

import pytest

from product_value_system.adapters.anthropic_adapter import AnthropicAdapter
from product_value_system.adapters.gemini_adapter import GeminiAdapter
from product_value_system.adapters.model_adapter import NetworkError
from product_value_system.adapters.openai_adapter import OpenAIAdapter
from tests.fixtures.sample_prompts import BENCHMARK_PROMPT_MESSAGES, STREAM_COUNT_MESSAGES
from tests.integration_real.vcr_transport import (
    DEFAULT_CASSETTE_DIR,
    VCRCassetteTransport,
    get_record_mode,
    resolve_provider_api_key,
)

pytestmark = [pytest.mark.benchmark, pytest.mark.integration_real]


def _percentile(samples_ms: list[float], pct: float) -> float:
    ordered = sorted(samples_ms)
    if not ordered:
        return 0.0
    rank = (pct / 100.0) * (len(ordered) - 1)
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return ordered[low]
    return ordered[low] + (ordered[high] - ordered[low]) * (rank - low)


def _adapter_for(
    provider: str,
    cassette: str,
    *,
    simulated_delay_sec: float = 0.0,
    timeout: float = 30.0,
) -> tuple[Any, VCRCassetteTransport]:
    path = DEFAULT_CASSETTE_DIR / cassette
    mode = get_record_mode("none")
    try:
        key = resolve_provider_api_key(provider, mode=mode, cassette_exists=path.is_file())
    except LookupError as exc:
        pytest.skip(str(exc))
    transport = VCRCassetteTransport(
        path,
        record_mode=mode,
        repeat_last=True,
        simulated_delay_sec=simulated_delay_sec if mode == "none" else 0.0,
    )
    if provider == "openai":
        return OpenAIAdapter(
            api_key=key, model="gpt-3.5-turbo", timeout=timeout, max_retries=1, transport=transport
        ), transport
    if provider == "anthropic":
        return AnthropicAdapter(
            api_key=key,
            model="claude-3-5-haiku-20241022",
            timeout=timeout,
            max_retries=1,
            transport=transport,
        ), transport
    return GeminiAdapter(
        api_key=key, model="gemini-1.5-flash", timeout=timeout, max_retries=1, transport=transport
    ), transport


async def _measure_latencies(provider: str, cassette: str, rounds: int = 20) -> dict[str, float]:
    adapter, _ = _adapter_for(provider, cassette)
    samples_ms: list[float] = []
    total_tokens = 0
    total_cost = 0.0
    try:
        for _ in range(rounds):
            t0 = time.perf_counter()
            resp = await adapter.invoke(BENCHMARK_PROMPT_MESSAGES, max_tokens=16, temperature=0.0)
            samples_ms.append((time.perf_counter() - t0) * 1000.0)
            if resp.usage is not None:
                total_tokens += resp.usage.total_tokens
                total_cost += adapter.calculate_cost(resp.usage)
    finally:
        await adapter.close()
    return {
        "p50_ms": _percentile(samples_ms, 50),
        "p95_ms": _percentile(samples_ms, 95),
        "p99_ms": _percentile(samples_ms, 99),
        "mean_ms": sum(samples_ms) / len(samples_ms),
        "total_tokens": float(total_tokens),
        "total_cost_usd": total_cost,
    }


@pytest.mark.openai
def test_openai_chat_latency(benchmark: Any) -> None:
    """OpenAI adapter latency benchmark enforcing P95 < 5.0s SLO."""
    adapter, _ = _adapter_for("openai", "openai_chat_success.yaml")
    loop = asyncio.new_event_loop()
    try:
        benchmark.pedantic(
            lambda: loop.run_until_complete(adapter.invoke(BENCHMARK_PROMPT_MESSAGES)),
            iterations=10,
            rounds=3,
        )
        metrics = loop.run_until_complete(_measure_latencies("openai", "openai_chat_success.yaml"))
    finally:
        loop.run_until_complete(adapter.close())
        loop.close()
    if benchmark.stats is not None:
        assert benchmark.stats.stats.mean < 5.0
    assert metrics["p95_ms"] < 5000.0
    print(
        f"\n[OpenAI] P50={metrics['p50_ms']:.3f}ms P95={metrics['p95_ms']:.3f}ms "
        f"P99={metrics['p99_ms']:.3f}ms tokens={int(metrics['total_tokens'])}"
    )


@pytest.mark.anthropic
def test_anthropic_chat_latency(benchmark: Any) -> None:
    """Anthropic adapter latency benchmark enforcing P95 < 5.0s SLO."""
    adapter, _ = _adapter_for("anthropic", "anthropic_messages_success.yaml")
    loop = asyncio.new_event_loop()
    try:
        benchmark.pedantic(
            lambda: loop.run_until_complete(adapter.invoke(BENCHMARK_PROMPT_MESSAGES)),
            iterations=10,
            rounds=3,
        )
        metrics = loop.run_until_complete(
            _measure_latencies("anthropic", "anthropic_messages_success.yaml")
        )
    finally:
        loop.run_until_complete(adapter.close())
        loop.close()
    if benchmark.stats is not None:
        assert benchmark.stats.stats.mean < 5.0
    assert metrics["p95_ms"] < 5000.0
    print(
        f"\n[Anthropic] P50={metrics['p50_ms']:.3f}ms P95={metrics['p95_ms']:.3f}ms "
        f"P99={metrics['p99_ms']:.3f}ms tokens={int(metrics['total_tokens'])}"
    )


@pytest.mark.gemini
def test_gemini_chat_latency(benchmark: Any) -> None:
    """Gemini adapter latency benchmark enforcing P95 < 5.0s SLO."""
    adapter, _ = _adapter_for("gemini", "gemini_generate_success.yaml")
    loop = asyncio.new_event_loop()
    try:
        benchmark.pedantic(
            lambda: loop.run_until_complete(adapter.invoke(BENCHMARK_PROMPT_MESSAGES)),
            iterations=10,
            rounds=3,
        )
        metrics = loop.run_until_complete(
            _measure_latencies("gemini", "gemini_generate_success.yaml")
        )
    finally:
        loop.run_until_complete(adapter.close())
        loop.close()
    if benchmark.stats is not None:
        assert benchmark.stats.stats.mean < 5.0
    assert metrics["p95_ms"] < 5000.0
    print(
        f"\n[Gemini] P50={metrics['p50_ms']:.3f}ms P95={metrics['p95_ms']:.3f}ms "
        f"P99={metrics['p99_ms']:.3f}ms tokens={int(metrics['total_tokens'])}"
    )


@pytest.mark.parity
async def test_adapter_parity_latency() -> None:
    """Compare P50/P95/P99 latencies across all 3 adapters (all strictly < 10.0s)."""
    specs = {
        "openai": "openai_chat_success.yaml",
        "anthropic": "anthropic_messages_success.yaml",
        "gemini": "gemini_generate_success.yaml",
    }
    report: dict[str, dict[str, float]] = {}
    for name, cassette in specs.items():
        stats = await _measure_latencies(name, cassette, rounds=25)
        assert stats["p95_ms"] < 10_000.0, f"{name} P95 {stats['p95_ms']:.2f}ms exceeds 10s"
        assert stats["total_tokens"] > 0
        assert stats["total_cost_usd"] > 0.0
        report[name] = stats
    summary = ", ".join(
        f"{k}: p50={v['p50_ms']:.3f}ms/p95={v['p95_ms']:.3f}ms/p99={v['p99_ms']:.3f}ms"
        for k, v in report.items()
    )
    print(f"\n[Parity Latency] {summary}")


async def test_concurrent_requests_throughput() -> None:
    """Validate 10 concurrent async invocations deliver >= 2.0x speedup over sequential calls."""
    adapter, _ = _adapter_for("openai", "openai_chat_success.yaml", simulated_delay_sec=0.025)
    try:
        t_seq = time.perf_counter()
        for _ in range(10):
            await adapter.invoke(BENCHMARK_PROMPT_MESSAGES)
        seq_sec = time.perf_counter() - t_seq

        t_conc = time.perf_counter()
        responses = await asyncio.gather(
            *(adapter.invoke(BENCHMARK_PROMPT_MESSAGES) for _ in range(10))
        )
        conc_sec = time.perf_counter() - t_conc
        assert len(responses) == 10
        speedup = seq_sec / max(conc_sec, 1e-6)
        throughput = len(responses) / max(conc_sec, 1e-6)
        assert speedup >= 2.0, f"Concurrent speedup {speedup:.2f}x below 2.0x threshold"
        print(
            f"\n[Throughput] seq={seq_sec:.3f}s conc={conc_sec:.3f}s "
            f"speedup={speedup:.2f}x rps={throughput:.1f}"
        )
    finally:
        await adapter.close()


async def test_streaming_throughput_all_providers() -> None:
    """Profile incremental SSE streaming overhead across OpenAI, Anthropic, and Gemini."""
    specs = (
        ("openai", "openai_chat_streaming.yaml"),
        ("anthropic", "anthropic_stream_success.yaml"),
        ("gemini", "gemini_stream_success.yaml"),
    )
    for provider, cassette in specs:
        adapter, _ = _adapter_for(provider, cassette)
        try:
            t0 = time.perf_counter()
            chunks = 0
            for _ in range(10):
                async for _chunk in adapter.stream(STREAM_COUNT_MESSAGES):
                    chunks += 1
            elapsed = time.perf_counter() - t0
            assert chunks >= 30
            assert elapsed < 5.0, f"{provider} streaming 10 runs took {elapsed:.2f}s"
        finally:
            await adapter.close()


async def test_timeout_behavior_under_slow_upstream() -> None:
    """Verify configured httpx read timeout aborts promptly well before 30s upper bound."""
    adapter, _ = _adapter_for(
        "openai", "openai_chat_success.yaml", simulated_delay_sec=0.20, timeout=0.03
    )
    try:
        t0 = time.perf_counter()
        with pytest.raises(NetworkError):
            await adapter.invoke(BENCHMARK_PROMPT_MESSAGES)
        elapsed = time.perf_counter() - t0
        assert elapsed < 0.5, f"Timeout enforcement drifted to {elapsed:.3f}s"
    finally:
        await adapter.close()
