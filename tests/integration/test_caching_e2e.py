"""End-to-end integration tests for W6-03 Multi-Tier Prompt Caching System (16+ tests)."""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path

import pytest

from product_value_system.adapters.llm_adapter import CachedLLMAdapter, LLMAdapter
from product_value_system.adapters.mock_adapter import MockModelAdapter
from product_value_system.caching.optimized_cache import OptimizedCache
from product_value_system.caching.redis_cache import RedisCache
from product_value_system.caching.semantic_cache import SemanticCache
from product_value_system.contracts.config_schemas import CachingConfigFile, validate_config_file
from product_value_system.monitoring.metrics import PVSMetrics
from tests.unit.caching.test_redis_cache import _FakeAsyncRedis


class TestCachingEndToEnd:
    @pytest.mark.asyncio
    async def test_full_4_tier_cascade_l1_l2_l3_l4_and_llm_miss(self, tmp_path: Path) -> None:
        fake_redis = _FakeAsyncRedis()
        l3 = RedisCache(client=fake_redis)
        l4 = SemanticCache(similarity_threshold=0.95)
        cache = OptimizedCache(
            l1_enabled=True,
            l2_enabled=True,
            l3_enabled=True,
            l4_enabled=True,
            l3_cache=l3,
            l4_cache=l4,
            disk_cache_path=tmp_path,
        )
        llm = LLMAdapter(client=MockModelAdapter(default_response="Paris"), cache=cache)

        # 1. Cold miss -> writes through to L1, L2, L3, L4
        r1 = await llm.call_llm("What is the capital of France?")
        assert r1 == "Paris"
        assert llm.last_cache_metrics is not None and llm.last_cache_metrics.cache_hit is False

        # 2. Exact hit -> L1
        r2 = await llm.call_llm("What is the capital of France?")
        assert r2 == "Paris"
        assert llm.last_cache_metrics.cache_tier == "L1"

        # 3. Clear L1 -> L2 hit (and promotes back to L1)
        assert cache.l1 is not None
        await cache.l1.clear()
        r3 = await llm.call_llm("What is the capital of France?")
        assert r3 == "Paris"
        assert llm.last_cache_metrics.cache_tier == "L2"

        # 4. Clear L1 + L2 -> L3 Redis hit
        assert cache.l2 is not None
        await cache.l1.clear()
        await cache.l2.clear()
        r4 = await llm.call_llm("What is the capital of France?")
        assert r4 == "Paris"
        assert llm.last_cache_metrics.cache_tier == "L3"

        # 5. Clear L1 + L2 + L3 -> paraphrase hits L4 Semantic!
        await cache.l1.clear()
        await cache.l2.clear()
        await l3.clear()
        r5 = await llm.call_llm("What's the capital city of France?")
        assert r5 == "Paris"
        assert llm.last_cache_metrics.cache_tier == "L4"

    @pytest.mark.asyncio
    async def test_speedup_vs_simulated_slow_llm_baseline(self, tmp_path: Path) -> None:
        async def slow_llm(prompt: str) -> str:
            await asyncio.sleep(0.05)  # 50ms simulated LLM latency
            return f"Answer for {prompt}"

        cache = OptimizedCache(l1_enabled=True, l2_enabled=True, disk_cache_path=tmp_path)
        llm = CachedLLMAdapter(client=slow_llm, cache=cache)

        t0 = time.perf_counter()
        r1 = await llm.call_llm("Explain progressive canary delivery")
        miss_s = time.perf_counter() - t0

        t1 = time.perf_counter()
        r2 = await llm.call_llm("Explain progressive canary delivery")
        hit_s = time.perf_counter() - t1

        assert r1 == r2
        assert hit_s < 0.01  # <10ms
        assert miss_s / max(hit_s, 1e-6) >= 10.0

    @pytest.mark.asyncio
    async def test_cache_invalidation_forces_recomputation(self, tmp_path: Path) -> None:
        calls = 0

        async def counting_llm(prompt: str) -> str:
            nonlocal calls
            calls += 1
            return f"version-{calls}"

        cache = OptimizedCache(l1_enabled=True, l2_enabled=True, disk_cache_path=tmp_path)
        llm = LLMAdapter(client=counting_llm, cache=cache)

        assert await llm.call_llm("prompt A") == "version-1"
        assert await llm.call_llm("prompt A") == "version-1"
        count = await cache.invalidate("*")
        assert count > 0
        assert await llm.call_llm("prompt A") == "version-2"

    @pytest.mark.asyncio
    async def test_event_driven_invalidation_on_model_change(self, tmp_path: Path) -> None:
        cache = OptimizedCache(l1_enabled=True, l2_enabled=True, disk_cache_path=tmp_path)
        llm = LLMAdapter(client=MockModelAdapter(default_response="v1"), cache=cache)
        await llm.call_llm("architecture question")
        assert (await cache.metrics()).miss_count == 1

        removed = await cache.invalidator.on_event("model_changed")
        assert removed >= 2  # L1 + L2 cleared

        await llm.call_llm("architecture question")
        assert llm.last_cache_metrics is not None and llm.last_cache_metrics.cache_hit is False

    @pytest.mark.asyncio
    async def test_cost_reduction_40_to_60pct_on_1000_prompt_workload(self, tmp_path: Path) -> None:
        """AR-1 & AR-3: Validate >60% hit rate and 40-60%+ cost reduction on 1,000 prompts."""
        prompts = [
            line.strip()
            for line in Path("tests/fixtures/production_prompts.txt")
            .read_text(encoding="utf-8")
            .splitlines()
            if line.strip()
        ]
        assert len(prompts) == 1000

        metrics_sink = PVSMetrics(enabled=True, enable_prometheus=False)
        cache = OptimizedCache(
            l1_enabled=True,
            l2_enabled=True,
            l3_enabled=False,
            l4_enabled=True,
            disk_cache_path=tmp_path,
            metrics_sink=metrics_sink,
            cost_per_1k_tokens_usd=0.015,
        )
        llm_calls = 0

        async def mock_llm(prompt: str) -> str:
            nonlocal llm_calls
            llm_calls += 1
            return f"Detailed product value analysis for: {prompt}"

        for prompt in prompts:
            await cache.get_or_call_llm(prompt, mock_llm)

        agg = await cache.metrics()
        assert agg.hit_rate >= 0.60
        assert agg.tier_distribution["L1"] >= 350
        assert agg.tier_distribution["L4"] >= 150
        cost_reduction_pct = 1.0 - (llm_calls / len(prompts))
        assert 0.40 <= cost_reduction_pct <= 0.80
        assert agg.cost_saved_usd > 0.0
        assert metrics_sink.get_cache_metrics_snapshot()["hits"] == agg.hit_count

    @pytest.mark.asyncio
    async def test_startup_cache_warming_from_config_file(self, tmp_path: Path) -> None:
        cache = OptimizedCache(l1_enabled=True, l2_enabled=True, disk_cache_path=tmp_path)
        calls = 0

        async def warm_llm(prompt: str) -> str:
            nonlocal calls
            calls += 1
            return f"Warmed response #{calls}"

        loaded = await cache.warm_from_file("config/warm_cache_prompts.txt", llm_callable=warm_llm)
        assert loaded >= 5
        assert calls == loaded

        # Replaying the warmed prompts causes zero additional LLM calls
        lines = [
            ln.strip()
            for ln in Path("config/warm_cache_prompts.txt").read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        ]
        for ln in lines:
            _, m = await cache.get_or_call_llm(ln, warm_llm)
            assert m.cache_hit is True
            assert m.cache_tier == "L1"
        assert calls == loaded

    @pytest.mark.asyncio
    async def test_disk_persistence_across_cache_restarts(self, tmp_path: Path) -> None:
        cache1 = OptimizedCache(l1_enabled=True, l2_enabled=True, disk_cache_path=tmp_path)
        llm1 = LLMAdapter(client=MockModelAdapter(default_response="persisted"), cache=cache1)
        assert await llm1.call_llm("survives restart") == "persisted"

        # New process / fresh OptimizedCache pointing at same L2 disk dir
        cache2 = OptimizedCache(l1_enabled=True, l2_enabled=True, disk_cache_path=tmp_path)
        llm2 = LLMAdapter(client=MockModelAdapter(default_response="fresh"), cache=cache2)
        assert await llm2.call_llm("survives restart") == "persisted"
        assert llm2.last_cache_metrics is not None
        assert llm2.last_cache_metrics.cache_hit is True
        assert llm2.last_cache_metrics.cache_tier == "L2"

    @pytest.mark.asyncio
    async def test_concurrent_multi_agent_load_150_tasks(self, tmp_path: Path) -> None:
        cache = OptimizedCache(l1_enabled=True, l2_enabled=True, disk_cache_path=tmp_path)
        llm = LLMAdapter(client=MockModelAdapter(default_response="concurrent ok"), cache=cache)
        prompts = [f"shared prompt {i % 15}" for i in range(150)]
        responses = await asyncio.gather(*(llm.call_llm(p) for p in prompts))
        assert len(responses) == 150
        assert all(r == "concurrent ok" for r in responses)
        m = await cache.metrics()
        assert m.hit_rate > 0.70

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "p_orig,p_sim",
        [
            ("Explain OWASP prompt injection", "Describe OWASP prompt injection"),
            ("Optimize PostgreSQL query cost", "Improve PostgreSQL query pricing"),
            ("List canary rollback steps", "Give me a canary rollback guide"),
            ("Summarize weekly DORA metrics", "Give me an overview of weekly DORA metrics"),
            ("Diagnose Redis timeout error", "Troubleshoot Redis timeout failure"),
            ("Reset my password", "Reset my account password"),
        ],
    )
    async def test_semantic_e2e_paraphrase_hits_across_domains(
        self,
        tmp_path: Path,
        p_orig: str,
        p_sim: str,
    ) -> None:
        cache = OptimizedCache(
            l1_enabled=True,
            l2_enabled=True,
            l4_enabled=True,
            disk_cache_path=tmp_path,
        )
        llm = LLMAdapter(client=MockModelAdapter(default_response=f"ans:{p_orig}"), cache=cache)
        r1 = await llm.call_llm(p_orig)
        r2 = await llm.call_llm(p_sim)
        assert r2 == r1
        assert llm.last_cache_metrics is not None
        assert llm.last_cache_metrics.cache_hit is True
        assert llm.last_cache_metrics.cache_tier == "L4"

    def test_caching_yaml_validates_with_safe_tier_defaults(self) -> None:
        cfg = validate_config_file(Path("config/caching.yaml"), schema=CachingConfigFile)
        assert isinstance(cfg, CachingConfigFile)
        assert cfg.caching.l1_memory.enabled is True
        assert cfg.caching.l2_disk.enabled is True
        assert cfg.caching.l3_redis.enabled is False
        assert cfg.caching.l4_semantic.enabled is False


@pytest.mark.integration_real
@pytest.mark.skipif(
    not bool(os.getenv("OPENAI_API_KEY")),
    reason="Requires live OPENAI_API_KEY for real LLM caching smoke test",
)
@pytest.mark.asyncio
async def test_live_llm_caching_smoke(tmp_path: Path) -> None:
    """Opt-in live LLM caching test (skipped in offline CI)."""
    from product_value_system.adapters.openai_adapter import OpenAIModelAdapter

    cache = OptimizedCache(l1_enabled=True, l2_enabled=True, disk_cache_path=tmp_path)
    llm = LLMAdapter(client=OpenAIModelAdapter(), cache=cache)
    r1 = await llm.call_llm("What is 2 + 2? Answer with a single digit.")
    r2 = await llm.call_llm("What is 2 + 2? Answer with a single digit.")
    assert r1 == r2
    assert llm.last_cache_metrics is not None and llm.last_cache_metrics.cache_hit is True
