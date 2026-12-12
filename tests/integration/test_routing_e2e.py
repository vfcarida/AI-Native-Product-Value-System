"""End-to-end integration tests for W6-04 Advanced Model Routing (16+ E2E scenarios)."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

from product_value_system.adapters.llm_adapter import LLMAdapter
from product_value_system.adapters.mock_adapter import MockModelAdapter
from product_value_system.adapters.model_adapter import Message, Role
from product_value_system.caching.optimized_cache import OptimizedCache
from product_value_system.harness.context import ExecutionContext
from product_value_system.harness.harness import Harness
from product_value_system.monitoring.metrics import PVSMetrics
from product_value_system.routing.advanced_router import AdvancedRouter
from product_value_system.routing.types import (
    BanditContext,
    ComplexityTier,
    ModelMetadata,
    RoutingOutcome,
    RoutingStrategy,
)


class _ProviderStub:
    def __init__(self, provider_name: str, *, fail_first_n: int = 0) -> None:
        self.provider_name = provider_name
        self.fail_first_n = fail_first_n
        self.calls: list[tuple[str, str]] = []

    async def generate(self, prompt: str, model: str = "default", **kwargs: object) -> str:
        self.calls.append((model, prompt))
        if len(self.calls) <= self.fail_first_n:
            raise RuntimeError(f"{self.provider_name} transient failure")
        return f"[{self.provider_name}/{model}] Answer for: {prompt[:40]}"


@pytest.mark.asyncio
async def test_e2e_simple_prompt_routes_to_fast_cheap_model(tmp_path: Path) -> None:
    router = AdvancedRouter.from_config("config/routing/routing_config.yaml")
    anth = _ProviderStub("anthropic")
    oai = _ProviderStub("openai")
    adapter = LLMAdapter(
        client=oai,
        provider_clients={"anthropic": anth, "openai": oai},
        router=router,
        enable_routing=True,
        cache=OptimizedCache(l1_enabled=True, l2_enabled=True, disk_cache_path=tmp_path),
    )

    result = await adapter.generate("Extract email addresses from support ticket #42.")
    assert adapter.last_routing_decision is not None
    assert adapter.last_routing_decision.complexity.tier == ComplexityTier.SIMPLE
    assert adapter.last_routing_decision.selected_model in {"claude-haiku-4", "gpt-3.5-turbo"}
    assert "Answer for:" in result


@pytest.mark.asyncio
async def test_e2e_complex_prompt_routes_to_frontier_model(tmp_path: Path) -> None:
    router = AdvancedRouter.from_config("config/routing/routing_config.yaml")
    oai = _ProviderStub("openai")
    anth = _ProviderStub("anthropic")
    adapter = LLMAdapter(
        client=oai,
        provider_clients={"openai": oai, "anthropic": anth},
        router=router,
        enable_routing=True,
        cache=OptimizedCache(l1_enabled=True, l2_enabled=False, disk_cache_path=tmp_path),
    )

    prompt = (
        "Design a distributed consensus architecture for a globally replicated financial ledger "
        "with Byzantine fault isolation, formal safety proofs, and sub-100ms latency at 10K users."
    )
    result = await adapter.generate(prompt, min_quality=0.90)
    assert adapter.last_routing_decision is not None
    assert adapter.last_routing_decision.complexity.tier == ComplexityTier.COMPLEX
    assert adapter.last_routing_decision.selected_model in {"gpt-4-turbo", "claude-opus-4"}
    assert "Answer for:" in result


@pytest.mark.asyncio
async def test_e2e_medium_prompt_routes_to_mid_tier_model() -> None:
    router = AdvancedRouter.from_config("config/routing/routing_config.yaml")
    decision = await router.route(
        "Compare blue-green and canary deployment strategies for our API "
        "and outline rollback checks."
    )
    assert decision.complexity.tier == ComplexityTier.MEDIUM
    assert decision.selected_model == "claude-sonnet-4"


@pytest.mark.asyncio
async def test_e2e_fallback_escalates_on_rate_limit_and_timeout() -> None:
    router = AdvancedRouter.from_config(
        "config/routing/routing_config.yaml", environment="dev"
    )
    router.strategy = RoutingStrategy.CASCADE
    router.backoff_seconds = [0.0, 0.0]

    seen: list[str] = []

    async def _executor(model: str, prompt: str) -> str:
        seen.append(model)
        if model == "claude-haiku-4":
            raise RuntimeError("HTTP 429 rate limit exceeded")
        return f"succeeded on {model}"

    decision, winner = await router.route_with_fallback(
        "Summarize quarterly goals.", executor=_executor
    )
    assert winner == "claude-sonnet-4"
    assert decision.fallback_used is True
    assert seen[0] == "claude-haiku-4"


@pytest.mark.asyncio
async def test_e2e_fallback_escalates_on_low_quality_response() -> None:
    router = AdvancedRouter(
        strategy=RoutingStrategy.CASCADE,
        config={"fallback": {"enabled": True, "max_retries": 2, "backoff_seconds": [0.0, 0.0]}},
    )

    async def _executor(model: str, prompt: str) -> str:
        return "incomplete" if model == "claude-haiku-4" else "complete verified answer"

    decision, winner = await router.route_with_fallback(
        "Analyze risk tradeoffs.",
        executor=_executor,
        min_quality=0.80,
        quality_evaluator=lambda txt: 0.40 if txt == "incomplete" else 0.94,
    )
    assert winner != "claude-haiku-4"
    assert decision.fallback_used is True


@pytest.mark.asyncio
async def test_e2e_bandit_learns_from_production_outcomes_and_persists(tmp_path: Path) -> None:
    state_path = tmp_path / "bandit_prod.json"
    router = AdvancedRouter(strategy=RoutingStrategy.BANDIT, seed=42)
    router.bandit_router.min_samples_per_model = 5
    router.bandit_router.epsilon_greedy_fallback = 0.02
    router.bandit_router.state_file = state_path

    for _ in range(60):
        d = await router.route("Extract customer IDs from invoice text.")
        is_best = d.selected_model == "claude-haiku-4"
        router.record_outcome(
            RoutingOutcome(
                decision=d,
                actual_cost=d.cost_estimate.estimated_cost,
                actual_latency_ms=420.0,
                success=is_best,
                quality_score=0.93 if is_best else 0.55,
            )
        )

    router.bandit_router.save_state()
    assert state_path.is_file()

    ctx = BanditContext(ComplexityTier.SIMPLE, "extraction", 12)
    state = router.bandit_router.get_state(ctx)
    assert state["claude-haiku-4"].success_rate > 0.75


@pytest.mark.asyncio
async def test_e2e_circuit_breaker_disables_unhealthy_model_and_reroutes() -> None:
    router = AdvancedRouter(
        strategy=RoutingStrategy.COST_OPTIMIZED,
        config={
            "circuit_breaker": {
                "enabled": True,
                "failure_rate_threshold": 0.50,
                "window_minutes": 60,
                "min_sample_size": 10,
            }
        },
    )

    for _ in range(10):
        d = await router.route("Extract email addresses from support log.")
        router.record_outcome(
            RoutingOutcome(
                decision=d,
                actual_cost=0.0,
                actual_latency_ms=100.0,
                success=False,
                quality_score=0.0,
            ),
            override_model="claude-haiku-4",
        )

    haiku = router.model_registry.get_model("claude-haiku-4")
    assert haiku is not None and haiku.enabled is False

    d_after = await router.route("Extract email addresses from support log.")
    assert d_after.selected_model != "claude-haiku-4"


@pytest.mark.asyncio
async def test_e2e_pareto_user_preference_weights_shift_selection() -> None:
    router = AdvancedRouter(strategy=RoutingStrategy.PARETO_OPTIMAL)
    prompt = "Extract invoice fields from memo."
    d_cost = await router.route(
        prompt,
        min_quality=0.80,
        context={"quality_weight": 0.1, "cost_weight": 0.8, "latency_weight": 0.1},
    )
    d_qual = await router.route(
        prompt,
        min_quality=0.80,
        context={"quality_weight": 0.9, "cost_weight": 0.05, "latency_weight": 0.05},
    )
    assert d_cost.cost_estimate.estimated_cost <= d_qual.cost_estimate.estimated_cost


@pytest.mark.asyncio
async def test_e2e_ab_testing_experiment_lifecycle() -> None:
    router = AdvancedRouter.from_config(
        "config/routing/routing_config.yaml", environment="staging", seed=99
    )
    assert router.ab_enabled is True
    for i in range(100):
        d = await router.route(f"Summarize note #{i} in two lines.")
        router.record_outcome(
            RoutingOutcome(
                decision=d,
                actual_cost=d.cost_estimate.estimated_cost,
                actual_latency_ms=450.0,
                success=True,
                quality_score=0.89,
            )
        )
    report = router.get_ab_report()
    assert report["control"]["count"] + report["experiment"]["count"] == 100
    assert report["experiment"]["count"] > 5


@pytest.mark.asyncio
async def test_e2e_dynamic_model_registration_immediately_routable() -> None:
    router = AdvancedRouter(strategy=RoutingStrategy.COST_OPTIMIZED)
    router.model_registry.register_model(
        ModelMetadata(
            name="ultra-cheap-flash",
            provider="gemini",
            complexity_tier=ComplexityTier.SIMPLE,
            cost_per_1k_tokens=0.0002,
            latency_p95_ms=250.0,
            quality_benchmarks={"extraction": 0.91},
            enabled=True,
        )
    )
    decision = await router.route("Extract invoice numbers from receipt.", min_quality=0.85)
    assert decision.selected_model == "ultra-cheap-flash"


@pytest.mark.asyncio
async def test_e2e_harness_agent_loop_with_advanced_router_and_pvs_metrics() -> None:
    pvs = PVSMetrics()
    router = AdvancedRouter.from_config(
        "config/routing/routing_config.yaml", metrics_sink=pvs
    )
    routed_calls: list[tuple[str, str]] = []

    def _factory(provider: str, model: str) -> MockModelAdapter:
        routed_calls.append((provider, model))
        return MockModelAdapter(default_response=f"handled by {provider}:{model}")

    harness = Harness(
        context=ExecutionContext(run_id="e2e-run", agent_name="strategy", stage_name="discover"),
        advanced_router=router,
        enable_advanced_routing=True,
        adapter_factory=_factory,
    )
    r1 = await harness.invoke_model([Message(role=Role.USER, content="List 3 key user KPIs.")])
    r2 = await harness.invoke_model(
        [
            Message(
                role=Role.USER,
                content=(
                    "Design a distributed system architecture with Raft consensus, "
                    "conflict resolution, scalability analysis, and sub-100ms latency."
                ),
            )
        ]
    )
    assert "handled by" in r1.content and "handled by" in r2.content
    assert len(routed_calls) == 2
    assert routed_calls[0][1] != routed_calls[1][1]
    snap = pvs.get_routing_metrics_snapshot()
    assert snap["total_decisions"] == 2
    assert snap["cost_saved_usd"] > 0.0


@pytest.mark.asyncio
async def test_e2e_concurrent_async_routing_100_requests() -> None:
    router = AdvancedRouter.from_config("config/routing/routing_config.yaml", seed=42)
    prompts = [f"Extract item #{i} from invoice summary." for i in range(100)]
    decisions = await asyncio.gather(*(router.route(p) for p in prompts))
    assert len(decisions) == 100
    assert all(d.selected_model in {"claude-haiku-4", "gpt-3.5-turbo"} for d in decisions)
    assert router.get_metrics()["total_decisions"] == 100


@pytest.mark.asyncio
async def test_e2e_hot_reload_applies_updated_strategy(tmp_path: Path) -> None:
    cfg = tmp_path / "routing_config.yaml"
    cfg.write_text(
        "routing:\n  enabled: true\n  default_strategy: cost_optimized\n",
        encoding="utf-8",
    )
    router = AdvancedRouter.from_config(cfg)
    assert (await router.route("Summarize this.")).strategy == RoutingStrategy.COST_OPTIMIZED

    cfg.write_text(
        "routing:\n  enabled: true\n  default_strategy: complexity\n",
        encoding="utf-8",
    )
    router.reload()
    assert (await router.route("Summarize this.")).strategy == RoutingStrategy.COMPLEXITY_BASED


@pytest.mark.asyncio
async def test_e2e_caching_and_routing_work_together_seamlessly(tmp_path: Path) -> None:
    router = AdvancedRouter.from_config("config/routing/routing_config.yaml")
    stub = _ProviderStub("anthropic")
    adapter = LLMAdapter(
        client=stub,
        provider_clients={"anthropic": stub, "openai": stub},
        router=router,
        enable_routing=True,
        cache=OptimizedCache(l1_enabled=True, l2_enabled=True, disk_cache_path=tmp_path),
    )
    r1 = await adapter.generate("Extract order total from receipt #100.")
    r2 = await adapter.generate("Extract order total from receipt #100.")
    assert r1 == r2
    assert len(stub.calls) == 1  # Second call served by L1 cache
    assert adapter.last_cache_metrics is not None and adapter.last_cache_metrics.cache_hit is True


@pytest.mark.asyncio
async def test_e2e_quality_predictor_learns_from_routed_feedback() -> None:
    router = AdvancedRouter(strategy=RoutingStrategy.COST_OPTIMIZED)
    prompt = "Extract invoice IDs from report."
    d = await router.route(prompt)
    for _ in range(20):
        router.record_outcome(
            RoutingOutcome(
                decision=d,
                actual_cost=d.cost_estimate.estimated_cost,
                actual_latency_ms=300.0,
                success=False,
                quality_score=0.40,
            )
        )
    # After repeated low quality on the cheap model, predictor lowers its score and routes higher
    d_next = await router.route(prompt, min_quality=0.80)
    assert d_next.selected_model != d.selected_model


@pytest.mark.asyncio
@pytest.mark.integration_real
async def test_e2e_live_llm_routing_smoke() -> None:
    """Opt-in real LLM smoke test (skipped cleanly when OPENAI_API_KEY is not set)."""
    if not os.environ.get("OPENAI_API_KEY"):
        pytest.skip("Requires live OPENAI_API_KEY for real LLM routing smoke test")
    from product_value_system.adapters.openai_adapter import OpenAIAdapter

    router = AdvancedRouter.from_config("config/routing/routing_config.yaml")
    decision = await router.route("What is 2 + 2?", min_quality=0.80)
    adapter = LLMAdapter(client=OpenAIAdapter(model=decision.selected_model), router=router)
    text = await adapter.generate(
        "What is 2 + 2?", model=decision.selected_model, bypass_cache=True
    )
    assert "4" in text
