"""Unit tests for OptimizedCache multi-tier facade, warming, metrics & CLI (30+ tests)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from product_value_system.adapters.llm_adapter import CachedLLMAdapter, LLMAdapter
from product_value_system.adapters.mock_adapter import MockModelAdapter
from product_value_system.caching.__main__ import main as cli_main
from product_value_system.caching.l1_memory_cache import L1MemoryCache
from product_value_system.caching.l2_disk_cache import L2DiskCache
from product_value_system.caching.optimized_cache import OptimizedCache
from product_value_system.caching.redis_cache import RedisCache
from product_value_system.caching.semantic_cache import SemanticCache
from product_value_system.monitoring.metrics import PVSMetrics
from tests.unit.caching.test_redis_cache import _FakeAsyncRedis


class TestOptimizedCacheMultiTierFlow:
    @pytest.mark.asyncio
    async def test_l1_hit_after_miss_and_write_through(self, tmp_path: Path) -> None:
        cache = OptimizedCache(l1_enabled=True, l2_enabled=True, disk_cache_path=tmp_path)
        calls = 0

        async def mock_llm(prompt: str) -> str:
            nonlocal calls
            calls += 1
            return f"LLM reply: {prompt}"

        r1, m1 = await cache.get_or_call_llm("Hello prompt", mock_llm)
        assert r1 == "LLM reply: Hello prompt"
        assert m1.cache_hit is False
        assert m1.cache_tier is None
        assert calls == 1

        r2, m2 = await cache.get_or_call_llm("  HELLO   prompt ", mock_llm)
        assert r2 == r1
        assert m2.cache_hit is True
        assert m2.cache_tier == "L1"
        assert m2.tokens_saved > 0
        assert m2.cost_saved_usd > 0.0
        assert calls == 1

    @pytest.mark.asyncio
    async def test_l2_fallback_promotes_to_l1(self, tmp_path: Path) -> None:
        cache = OptimizedCache(l1_enabled=True, l2_enabled=True, disk_cache_path=tmp_path)

        async def mock_llm(prompt: str) -> str:
            return f"Reply for {prompt}"

        await cache.get_or_call_llm("warm on disk", mock_llm)
        assert cache.l1 is not None
        await cache.l1.clear()

        r2, m2 = await cache.get_or_call_llm("warm on disk", mock_llm)
        assert r2 == "Reply for warm on disk"
        assert m2.cache_hit is True
        assert m2.cache_tier == "L2"

        # Next lookup hits promoted L1 entry
        r3, m3 = await cache.get_or_call_llm("warm on disk", mock_llm)
        assert r3 == r2
        assert m3.cache_tier == "L1"

    @pytest.mark.asyncio
    async def test_l3_redis_fallback_promotes_to_l1_and_l2(self, tmp_path: Path) -> None:
        fake_redis = _FakeAsyncRedis()
        l3 = RedisCache(client=fake_redis)
        cache = OptimizedCache(
            l1_enabled=True,
            l2_enabled=True,
            l3_enabled=True,
            l3_cache=l3,
            disk_cache_path=tmp_path,
        )

        async def mock_llm(prompt: str) -> str:
            return "from redis tier"

        await cache.get_or_call_llm("distributed prompt", mock_llm)
        assert cache.l1 is not None and cache.l2 is not None
        await cache.l1.clear()
        await cache.l2.clear()

        r2, m2 = await cache.get_or_call_llm("distributed prompt", mock_llm)
        assert r2 == "from redis tier"
        assert m2.cache_hit is True
        assert m2.cache_tier == "L3"
        assert await cache.l1.size() == 1

    @pytest.mark.asyncio
    async def test_l4_semantic_fallback_matches_paraphrase(self, tmp_path: Path) -> None:
        cache = OptimizedCache(
            l1_enabled=True,
            l2_enabled=True,
            l4_enabled=True,
            l4_cache=SemanticCache(similarity_threshold=0.95),
            disk_cache_path=tmp_path,
        )

        async def mock_llm(prompt: str) -> str:
            return "Paris is the capital of France."

        r1, m1 = await cache.get_or_call_llm("What is the capital of France?", mock_llm)
        assert m1.cache_hit is False

        r2, m2 = await cache.get_or_call_llm("What's the capital city of France?", mock_llm)
        assert r2 == r1
        assert m2.cache_hit is True
        assert m2.cache_tier == "L4"
        assert m2.similarity_score is not None and m2.similarity_score >= 0.95

    @pytest.mark.asyncio
    async def test_bypass_cache_forces_fresh_llm_call(self, tmp_path: Path) -> None:
        cache = OptimizedCache(l1_enabled=True, l2_enabled=False, disk_cache_path=tmp_path)
        counter = 0

        async def mock_llm(prompt: str) -> str:
            nonlocal counter
            counter += 1
            return f"call #{counter}"

        r1, _ = await cache.get_or_call_llm("p", mock_llm)
        r2, m2 = await cache.get_or_call_llm("p", mock_llm, bypass_cache=True)
        assert r1 == "call #1"
        assert r2 == "call #2"
        assert m2.cache_hit is False

    @pytest.mark.asyncio
    async def test_hit_rate_calculation_and_metrics_sink_emission(self, tmp_path: Path) -> None:
        pvs_metrics = PVSMetrics(enabled=True, enable_prometheus=False)
        cache = OptimizedCache(
            l1_enabled=True,
            l2_enabled=True,
            disk_cache_path=tmp_path,
            metrics_sink=pvs_metrics,
        )

        async def mock_llm(prompt: str) -> str:
            return f"reply {prompt}"

        for i in range(10):
            await cache.get_or_call_llm(f"prompt {i}", mock_llm)
            await cache.get_or_call_llm(f"prompt {i}", mock_llm)

        agg = await cache.metrics()
        assert agg.hit_count == 10 and agg.miss_count == 10
        assert agg.hit_rate == pytest.approx(0.5)
        assert agg.tier_distribution["L1"] == 10

        snap = pvs_metrics.get_cache_metrics_snapshot()
        assert snap["hits"] == 10
        assert snap["misses"] == 10
        assert snap["hit_rate"] == pytest.approx(0.5)
        assert snap["tokens_saved"] > 0

    @pytest.mark.asyncio
    async def test_all_tier_failures_gracefully_fall_back_to_llm(self, tmp_path: Path) -> None:
        l1 = L1MemoryCache()
        l2 = L2DiskCache(path=tmp_path)
        l3 = RedisCache(client=_FakeAsyncRedis())
        l4 = SemanticCache()
        cache = OptimizedCache(
            l1_enabled=True,
            l2_enabled=True,
            l3_enabled=True,
            l4_enabled=True,
            l1_cache=l1,
            l2_cache=l2,
            l3_cache=l3,
            l4_cache=l4,
        )

        async def mock_llm(prompt: str) -> str:
            return "direct fallback reply"

        with (
            patch.object(l1, "get", side_effect=RuntimeError("l1 down")),
            patch.object(l1, "set", side_effect=RuntimeError("l1 write down")),
            patch.object(l2, "get", side_effect=RuntimeError("l2 down")),
            patch.object(l2, "set", side_effect=RuntimeError("l2 write down")),
            patch.object(l3, "get", side_effect=RuntimeError("l3 down")),
            patch.object(l3, "set", side_effect=RuntimeError("l3 write down")),
            patch.object(l4, "find_similar", side_effect=RuntimeError("l4 down")),
            patch.object(l4, "set", side_effect=RuntimeError("l4 write down")),
        ):
            resp, m = await cache.get_or_call_llm("resilience prompt", mock_llm)
            assert resp == "direct fallback reply"
            assert m.cache_hit is False

    @pytest.mark.asyncio
    async def test_warm_cache_and_warm_from_file(self, tmp_path: Path) -> None:
        cache = OptimizedCache(l1_enabled=True, l2_enabled=True, disk_cache_path=tmp_path)
        count = await cache.warm_from_file("config/warm_cache_prompts.txt")
        assert count >= 5
        assert await cache.warm_from_file(tmp_path / "missing.txt") == 0

        # Warmed prompts hit L1 directly
        async def _should_not_run(prompt: str) -> str:
            raise AssertionError("Should have hit warmed cache")

        resp, m = await cache.get_or_call_llm(
            "Explain the dual-approval HITL quorum requirements for Tier-1 repositories.",
            _should_not_run,
        )
        assert m.cache_hit is True
        assert "[warmed-placeholder]" in resp

        # Warm with explicit callable
        async def _warm_llm(p: str) -> str:
            return f"warmed:{p}"

        loaded = await cache.warm_cache(
            ["# comment", "", "Startup prompt A"], llm_callable=_warm_llm
        )
        assert loaded == 1

    @pytest.mark.asyncio
    async def test_invalidate_exact_key_pattern_and_clear(self, tmp_path: Path) -> None:
        cache = OptimizedCache(l1_enabled=True, l2_enabled=True, disk_cache_path=tmp_path)

        async def mock_llm(prompt: str) -> str:
            return f"v1:{prompt}"

        await cache.get_or_call_llm("p_alpha", mock_llm)
        await cache.get_or_call_llm("p_beta", mock_llm)
        key_alpha = cache.make_key("p_alpha")
        assert await cache.invalidate(key_alpha) >= 1
        assert await cache.clear() >= 1

    @pytest.mark.asyncio
    async def test_kwargs_forwarded_and_differentiate_keys(self, tmp_path: Path) -> None:
        cache = OptimizedCache(l1_enabled=True, l2_enabled=False, disk_cache_path=tmp_path)

        async def mock_llm(prompt: str, temperature: float = 0.0) -> str:
            return f"{prompt}@temp={temperature}"

        r0, _ = await cache.get_or_call_llm("same", mock_llm, temperature=0.0)
        r1, m1 = await cache.get_or_call_llm("same", mock_llm, temperature=0.7)
        assert r0 != r1
        assert m1.cache_hit is False

    @pytest.mark.asyncio
    async def test_corrupt_yaml_config_falls_back_safely(self, tmp_path: Path) -> None:
        bad_cfg = tmp_path / "bad.yaml"
        bad_cfg.write_text(":::bad: [yaml", encoding="utf-8")
        cache = OptimizedCache(config_path=bad_cfg, l2_enabled=False)
        assert cache.enabled is True


class TestCachedLLMAdapterAndCLI:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "client_kind", ["mock_adapter", "generate", "chat", "callable", "dict"]
    )
    async def test_cached_llm_adapter_wraps_all_client_interfaces(
        self,
        tmp_path: Path,
        client_kind: str,
    ) -> None:
        if client_kind == "mock_adapter":
            client: object = MockModelAdapter(default_response="mock adapter answer")
        elif client_kind == "generate":
            client = type("G", (), {"generate": AsyncMock(return_value="gen answer")})()
        elif client_kind == "chat":
            client = type("C", (), {"chat": AsyncMock(return_value={"content": "chat answer"})})()
        elif client_kind == "dict":
            client = lambda p: {"text": f"dict:{p}"}  # noqa: E731
        else:
            client = AsyncMock(return_value="callable answer")

        cache = OptimizedCache(l1_enabled=True, l2_enabled=True, disk_cache_path=tmp_path)
        adapter = LLMAdapter(client=client, cache=cache)
        r1 = await adapter.call_llm("test query")
        assert adapter.last_cache_metrics is not None
        assert adapter.last_cache_metrics.cache_hit is False

        r2 = await adapter.call_llm("test query")
        assert r2 == r1
        assert adapter.last_cache_metrics.cache_hit is True

        # Bypass forces miss
        await adapter.call_llm("test query", bypass=True)
        assert adapter.last_cache_metrics.cache_hit is False

    @pytest.mark.asyncio
    async def test_cached_llm_adapter_error_paths(self) -> None:
        with pytest.raises(RuntimeError, match="requires a 'client'"):
            await CachedLLMAdapter(client=None).call_llm("hi")
        with pytest.raises(TypeError, match="Unsupported LLM client"):
            await CachedLLMAdapter(client=12345).call_llm("hi")

    @pytest.mark.asyncio
    @pytest.mark.parametrize("tier_flags", [(True, False), (False, True), (True, True)])
    async def test_feature_flag_combinations_l1_l2(
        self,
        tmp_path: Path,
        tier_flags: tuple[bool, bool],
    ) -> None:
        l1_on, l2_on = tier_flags
        cache = OptimizedCache(l1_enabled=l1_on, l2_enabled=l2_on, disk_cache_path=tmp_path)

        async def mock_llm(p: str) -> str:
            return f"ok:{p}"

        await cache.get_or_call_llm("flag test", mock_llm)
        _, m = await cache.get_or_call_llm("flag test", mock_llm)
        assert m.cache_hit is True
        expected_tier = "L1" if l1_on else "L2"
        assert m.cache_tier == expected_tier

    @pytest.mark.asyncio
    async def test_100_concurrent_lookups_no_contention(self, tmp_path: Path) -> None:
        cache = OptimizedCache(l1_enabled=True, l2_enabled=True, disk_cache_path=tmp_path)

        async def mock_llm(p: str) -> str:
            return f"res:{p}"

        await cache.get_or_call_llm("hot prompt", mock_llm)
        results = await asyncio.gather(
            *(cache.get_or_call_llm("hot prompt", mock_llm) for _ in range(120))
        )
        assert all(m.cache_hit and m.cache_tier == "L1" for _, m in results)

    def test_cli_stats_and_clear_commands(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        rc1 = cli_main(["stats", "--disk-path", str(tmp_path)])
        assert rc1 == 0
        out1 = json.loads(capsys.readouterr().out)
        assert out1["command"] == "stats"

        rc2 = cli_main(["clear", "--disk-path", str(tmp_path)])
        assert rc2 == 0
        out2 = json.loads(capsys.readouterr().out)
        assert out2["command"] == "clear"

    @pytest.mark.parametrize("tier_flag", ["L1", "L2", "all"])
    def test_cli_clear_with_tier_selection(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        tier_flag: str,
    ) -> None:
        rc = cli_main(["clear", "--tier", tier_flag, "--disk-path", str(tmp_path)])
        assert rc == 0
        out = json.loads(capsys.readouterr().out)
        assert out["command"] == "clear"

    @pytest.mark.asyncio
    async def test_pvs_metrics_receives_cache_events_and_snapshot(self, tmp_path: Path) -> None:
        from product_value_system.monitoring.metrics import PVSMetrics

        pvs = PVSMetrics()
        cache = OptimizedCache(
            l1_enabled=True,
            l2_enabled=True,
            disk_cache_path=tmp_path,
            metrics_sink=pvs,
        )

        async def mock_llm(p: str) -> str:
            return f"metrics:{p}"

        await cache.get_or_call_llm("metric prompt", mock_llm)
        await cache.get_or_call_llm("metric prompt", mock_llm)
        snap = pvs.get_cache_metrics_snapshot()
        assert snap["misses"] >= 1
        assert snap["tier_hits"].get("L1", 0) >= 1
        assert snap["cost_saved_usd"] > 0.0

    @pytest.mark.asyncio
    async def test_cached_llm_adapter_delegates_metrics_invalidate_and_clear(
        self, tmp_path: Path
    ) -> None:
        cache = OptimizedCache(l1_enabled=True, l2_enabled=True, disk_cache_path=tmp_path)
        adapter = CachedLLMAdapter(client=MockModelAdapter(default_response="ok"), cache=cache)
        await adapter.call_llm("delegate test")
        await adapter.call_llm("delegate test")
        m = await adapter.cache.metrics()
        assert m.hit_count == 1
        assert adapter.last_cache_metrics is not None and adapter.last_cache_metrics.cache_hit
        assert await adapter.cache.invalidate(cache.make_key("delegate test")) >= 1
        await adapter.call_llm("delegate test 2")
        assert await adapter.cache.clear() >= 1
        await cache.close()
