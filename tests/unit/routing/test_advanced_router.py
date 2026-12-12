"""Unit tests for AdvancedRouter, ModelRegistry, config loader & integrations (30+ tests)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from product_value_system.adapters.llm_adapter import CachedLLMAdapter, LLMAdapter
from product_value_system.adapters.mock_adapter import MockModelAdapter
from product_value_system.adapters.model_adapter import Message, Role
from product_value_system.harness.context import ExecutionContext
from product_value_system.harness.harness import Harness
from product_value_system.monitoring.metrics import PVSMetrics
from product_value_system.routing.advanced_router import AdvancedRouter
from product_value_system.routing.config_loader import (
    is_advanced_routing_enabled,
    load_routing_bundle,
)
from product_value_system.routing.model_registry import ModelRegistry
from product_value_system.routing.types import (
    ComplexityTier,
    ModelMetadata,
    NoEligibleModelError,
    RoutingConfigError,
    RoutingOutcome,
    RoutingStrategy,
)


class TestModelRegistry:
    def test_register_enable_disable_and_versioning(self) -> None:
        reg = ModelRegistry()
        reg.register_model(
            ModelMetadata(
                name="gpt-4-0613",
                provider="openai",
                complexity_tier=ComplexityTier.COMPLEX,
                cost_per_1k_tokens=0.012,
                latency_p95_ms=2800.0,
                quality_benchmarks={"coding": 0.94},
                version="0613",
            )
        )
        assert reg.get_model("gpt-4-0613") is not None
        reg.disable_model("gpt-4-0613", "maintenance")
        assert all(m.name != "gpt-4-0613" for m in reg.get_all_enabled_models())
        reg.enable_model("gpt-4-0613")
        assert any(m.name == "gpt-4-0613" for m in reg.get_all_enabled_models())

    def test_health_check_and_circuit_breaker_disable_failing_models(self) -> None:
        reg = ModelRegistry(
            health_failure_threshold=0.10,
            circuit_breaker_threshold=0.50,
            min_health_samples=10,
        )
        # 2/10 = 20% failure rate -> trips 10% health check
        for i in range(10):
            reg.record_health_outcome("gpt-3.5-turbo", success=(i >= 2), timestamp=1000.0 + i)
        meta = reg.get_model("gpt-3.5-turbo")
        assert meta is not None and meta.enabled is False
        assert "health_check" in (meta.disabled_reason or "")

        # 6/10 = 60% failure rate -> trips 50% circuit breaker
        for i in range(10):
            reg.record_health_outcome(
                "claude-haiku-4",
                success=(i >= 6),
                timestamp=2000.0 + i,
                use_circuit_breaker_only=True,
            )
        meta2 = reg.get_model("claude-haiku-4")
        assert meta2 is not None and meta2.enabled is False
        assert "circuit_breaker" in (meta2.disabled_reason or "")

    def test_update_performance_and_summary(self) -> None:
        reg = ModelRegistry()
        reg.update_performance(
            "claude-sonnet-4", cost=0.004, latency=1200.0, quality=0.92, domain="coding"
        )
        summary = reg.get_performance_summary("claude-sonnet-4")
        assert summary["samples"] == 1
        assert summary["avg_cost_usd"] == pytest.approx(0.004)
        assert summary["avg_quality"] == pytest.approx(0.92)

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"health_failure_threshold": 0.0},
            {"circuit_breaker_threshold": 1.5},
            {"health_window_seconds": 0.0},
            {"min_health_samples": 0},
        ],
    )
    def test_invalid_registry_init_rejected(self, kwargs: dict[str, object]) -> None:
        with pytest.raises(ValueError):
            ModelRegistry(**kwargs)  # type: ignore[arg-type]

    def test_unknown_model_enable_disable_raises(self) -> None:
        reg = ModelRegistry()
        with pytest.raises(KeyError):
            reg.enable_model("nope")
        with pytest.raises(KeyError):
            reg.disable_model("nope", "err")


class TestAdvancedRouter:
    @pytest.mark.asyncio
    async def test_complexity_routing_strategy(self) -> None:
        router = AdvancedRouter(strategy=RoutingStrategy.COMPLEXITY_BASED)

        d_simple = await router.route("Summarize this.")
        assert d_simple.complexity.tier == ComplexityTier.SIMPLE
        assert d_simple.selected_model in {"gpt-3.5-turbo", "claude-haiku-4"}

        d_complex = await router.route("Design a distributed consensus algorithm.")
        assert d_complex.complexity.tier == ComplexityTier.COMPLEX
        assert d_complex.selected_model in {"gpt-4-turbo", "claude-opus-4"}

    @pytest.mark.asyncio
    async def test_cost_optimized_routing_selects_cheapest_adequate_model(self) -> None:
        router = AdvancedRouter(strategy=RoutingStrategy.COST_OPTIMIZED)
        decision = await router.route(
            "Extract email addresses from this text.", min_quality=0.85
        )
        assert decision.cost_estimate.estimated_cost < 0.005
        assert decision.quality_prediction.predicted_quality >= 0.85

    @pytest.mark.asyncio
    async def test_routing_respects_quality_cost_and_latency_constraints(self) -> None:
        router = AdvancedRouter(strategy=RoutingStrategy.PARETO_OPTIMAL)

        d_high = await router.route("Prove this mathematical theorem.", min_quality=0.92)
        assert d_high.quality_prediction.predicted_quality >= 0.92

        d_cheap = await router.route("Extract customer IDs.", min_quality=0.80, max_cost=0.001)
        assert d_cheap.cost_estimate.estimated_cost <= 0.001

        with pytest.raises(NoEligibleModelError):
            await router.route("Simple task.", min_quality=0.99, max_cost=0.00001)

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "strategy",
        [
            RoutingStrategy.COMPLEXITY_BASED,
            RoutingStrategy.COST_OPTIMIZED,
            RoutingStrategy.BANDIT,
            RoutingStrategy.CASCADE,
            RoutingStrategy.PARETO_OPTIMAL,
        ],
    )
    async def test_all_five_strategies_produce_valid_decisions(
        self, strategy: RoutingStrategy
    ) -> None:
        router = AdvancedRouter(strategy=strategy, seed=42)
        decision = await router.route("Extract top 3 metrics from this report.")
        assert decision.selected_model
        assert decision.strategy == strategy
        assert decision.rationale
        assert len(decision.alternatives) >= 1
        assert decision.routing_latency_ms < 20.0

    @pytest.mark.asyncio
    async def test_cascade_routing_includes_escalation_chain(self) -> None:
        router = AdvancedRouter(strategy=RoutingStrategy.CASCADE)
        decision = await router.route("Ambiguous complexity task.")
        assert decision.selected_model == "claude-haiku-4"
        assert len(decision.alternatives) >= 2

    @pytest.mark.asyncio
    async def test_route_with_fallback_escalates_on_error_and_quality_failure(self) -> None:
        router = AdvancedRouter(
            strategy=RoutingStrategy.CASCADE,
            config={"fallback": {"enabled": True, "max_retries": 2, "backoff_seconds": [0.0, 0.0]}},
        )
        attempts: list[str] = []

        async def _flaky_executor(model: str, prompt: str) -> str:
            attempts.append(model)
            if len(attempts) == 1:
                raise TimeoutError("Model timed out")
            return f"ok:{model}"

        decision, winner = await router.route_with_fallback("Test task", executor=_flaky_executor)
        assert len(attempts) == 2
        assert winner == attempts[1]
        assert decision.fallback_used is True

        # Quality error triggers escalation
        q_attempts: list[str] = []

        async def _low_q_then_good(model: str, prompt: str) -> str:
            q_attempts.append(model)
            return "bad" if len(q_attempts) == 1 else "excellent"

        d2, w2 = await router.route_with_fallback(
            "Test task",
            executor=_low_q_then_good,
            min_quality=0.80,
            quality_evaluator=lambda r: 0.30 if r == "bad" else 0.95,
        )
        assert len(q_attempts) == 2
        assert w2 == q_attempts[1]
        assert d2.fallback_used is True

    @pytest.mark.asyncio
    async def test_route_with_fallback_retries_same_model_on_rate_limit(self) -> None:
        router = AdvancedRouter(
            strategy=RoutingStrategy.CASCADE,
            config={"fallback": {"enabled": True, "max_retries": 2, "backoff_seconds": [0.0, 0.0]}},
        )
        calls = {"n": 0}

        async def _rate_limited(model: str, prompt: str) -> str:
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("HTTP 429 rate limit")
            return "recovered"

        decision, winner = await router.route_with_fallback("Simple task", executor=_rate_limited)
        assert calls["n"] == 2
        assert winner == decision.selected_model

    @pytest.mark.asyncio
    async def test_route_with_fallback_raises_when_all_attempts_exhausted(self) -> None:
        router = AdvancedRouter(
            strategy=RoutingStrategy.CASCADE,
            config={"fallback": {"enabled": True, "max_retries": 2, "backoff_seconds": [0.0, 0.0]}},
        )

        async def _always_fail(model: str, prompt: str) -> str:
            raise RuntimeError("provider down")

        with pytest.raises(RuntimeError, match="All 3 routing fallback attempts failed"):
            await router.route_with_fallback("Failing task", executor=_always_fail)

    @pytest.mark.asyncio
    async def test_ab_testing_splits_traffic_and_computes_report(self) -> None:
        router = AdvancedRouter(
            strategy=RoutingStrategy.COST_OPTIMIZED,
            config={
                "ab_testing": {
                    "enabled": True,
                    "experiment_strategy": "bandit",
                    "experiment_traffic_percent": 50.0,
                }
            },
            seed=42,
        )
        strategies = []
        for _ in range(80):
            d = await router.route("Extract customer IDs.")
            strategies.append(d.strategy)
            router.record_outcome(
                RoutingOutcome(
                    decision=d,
                    actual_cost=d.cost_estimate.estimated_cost,
                    actual_latency_ms=400.0,
                    success=True,
                    quality_score=0.90,
                )
            )
        assert RoutingStrategy.COST_OPTIMIZED in strategies
        assert RoutingStrategy.BANDIT in strategies
        report = router.get_ab_report()
        assert report["control"]["count"] > 10
        assert report["experiment"]["count"] > 10
        assert 0.0 <= report["p_value"] <= 1.0

    @pytest.mark.asyncio
    async def test_error_handling_graceful_degradation(self) -> None:
        router = AdvancedRouter(strategy=RoutingStrategy.COST_OPTIMIZED)
        with patch.object(router.complexity_analyzer, "analyze", side_effect=RuntimeError("boom")):
            d = await router.route("Some prompt")
            assert d.complexity.tier == ComplexityTier.COMPLEX

        with patch.object(
            router.quality_predictor, "predict_batch", side_effect=RuntimeError("boom")
        ):
            d2 = await router.route("Extract emails.")
            assert d2.selected_model

        with patch.object(
            router.cost_optimizer, "compute_pareto_frontier", side_effect=RuntimeError("boom")
        ):
            d3 = await router.route("Summarize this.")
            assert d3.selected_model

    @pytest.mark.asyncio
    async def test_disabled_router_and_disabled_domain_bypass(self) -> None:
        router = AdvancedRouter(
            config={"enabled": False, "default_fallback_model": "gpt-4-turbo"}
        )
        d = await router.route("Summarize this.")
        assert d.selected_model == "gpt-4-turbo"

        router2 = AdvancedRouter(
            config={"enabled": True, "disabled_domains": ["extraction"]}
        )
        d2 = await router2.route("Extract emails from text.")
        assert d2.selected_model == "gpt-4-turbo"

    def test_from_config_environment_overrides_hot_reload_and_invalid_schema(
        self, tmp_path: Path
    ) -> None:
        router = AdvancedRouter.from_config("config/routing/routing_config.yaml", environment="dev")
        assert router.strategy == RoutingStrategy.COST_OPTIMIZED
        assert router.backoff_seconds == [0.05, 0.1]
        router.reload(environment="prod")
        assert router.backoff_seconds == [1.0, 2.0]

        # Fail fast on invalid YAML schema (EH-3.1)
        bad_cfg = tmp_path / "routing_config.yaml"
        bad_cfg.write_text("routing:\n  unknown_typo: 123\n", encoding="utf-8")
        with pytest.raises(RoutingConfigError):
            load_routing_bundle(bad_cfg)

        with pytest.raises(RoutingConfigError):
            load_routing_bundle(tmp_path / "nonexistent.yaml")

    @pytest.mark.asyncio
    async def test_llm_adapter_opt_in_feature_flag_and_routing_integration(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        # Default flag is OFF (backward compatible)
        monkeypatch.delenv("ENABLE_ADVANCED_ROUTING", raising=False)
        assert is_advanced_routing_enabled() is False

        recorded_models: list[str] = []

        async def _client(prompt: str, model: str = "default") -> str:
            recorded_models.append(model)
            return f"{model}:{prompt}"

        router = AdvancedRouter.from_config("config/routing/routing_config.yaml")
        adapter_off = LLMAdapter(client=_client, router=router)
        assert adapter_off.enable_routing is False
        await adapter_off.generate("Summarize this.", bypass_cache=True)
        assert recorded_models[-1] == "gpt-4-turbo"
        assert adapter_off.last_routing_decision is None

        # Enable via env var -> routes automatically
        monkeypatch.setenv("ENABLE_ADVANCED_ROUTING", "true")
        adapter_on = CachedLLMAdapter(client=_client, router=router)
        assert adapter_on.enable_routing is True
        await adapter_on.generate("Extract email addresses from text.", bypass_cache=True)
        assert adapter_on.last_routing_decision is not None
        assert recorded_models[-1] in {"claude-haiku-4", "gpt-3.5-turbo"}

    @pytest.mark.asyncio
    async def test_harness_integration_and_pvs_metrics_emission(self) -> None:
        pvs = PVSMetrics()
        router = AdvancedRouter.from_config(
            "config/routing/routing_config.yaml", metrics_sink=pvs
        )
        created_models: list[tuple[str, str]] = []

        def _factory(provider: str, model: str) -> MockModelAdapter:
            created_models.append((provider, model))
            return MockModelAdapter(default_response=f"reply from {model}")

        harness = Harness(
            context=ExecutionContext(run_id="r1", agent_name="discovery", stage_name="intake"),
            advanced_router=router,
            enable_advanced_routing=True,
            adapter_factory=_factory,
        )
        resp = await harness.invoke_model(
            [Message(role=Role.USER, content="Summarize these 3 bullets.")]
        )
        assert "reply from" in resp.content
        assert harness.last_advanced_routing_decision is not None
        assert len(created_models) == 1

        snap = pvs.get_routing_metrics_snapshot()
        assert snap["total_decisions"] >= 1
        assert snap["cost_saved_usd"] > 0.0
        assert router.get_metrics()["total_decisions"] >= 1
        assert len(router.get_decision_log(limit=10)) >= 1

    @pytest.mark.asyncio
    async def test_adapter_routing_failure_falls_back_to_default_model(self) -> None:
        router = AdvancedRouter()

        async def _safe_client(prompt: str, **kwargs: object) -> str:
            return "safe reply"

        adapter = LLMAdapter(client=_safe_client, router=router, enable_routing=True)
        with patch.object(router, "route", side_effect=RuntimeError("router crash")):
            out = await adapter.generate("Hello", bypass_cache=True)
        assert out == "safe reply"
        assert adapter.last_routing_decision is None
