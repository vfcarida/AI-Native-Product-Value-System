"""Performance benchmarks for W6-01 TinyTroupe synthetic customer simulation."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from product_value_system.simulation.persona_manager import PersonaManager
from product_value_system.simulation.realism_evaluator import RealismEvaluator
from product_value_system.simulation.scenario_runner import ScenarioRunner
from product_value_system.simulation.tinytroupe_integration import TinyTroupeIntegration


@pytest.mark.benchmark
def test_benchmark_persona_initialization_under_2s(benchmark: Any) -> None:
    """NFR-1.1: Persona initialization must remain well under 2 seconds per persona."""
    pm = PersonaManager()
    personas = asyncio.run(pm.list_personas())[:10]
    integration = TinyTroupeIntegration()

    async def _init_ten() -> int:
        agents = [await integration.create_agent(p) for p in personas]
        return len(agents)

    count = benchmark(lambda: asyncio.run(_init_ten()))
    assert count == 10
    if benchmark.stats is not None:
        # 10 personas total must be < 20s (< 2s/persona)
        assert benchmark.stats["mean"] < 20.0


@pytest.mark.benchmark
def test_benchmark_10_persona_scenario_under_300s(benchmark: Any) -> None:
    """NFR-1.2: 10-persona 5-turn scenario execution must complete well within 5 minutes."""
    pm = PersonaManager()
    personas = asyncio.run(pm.list_personas())[:10]
    runner = ScenarioRunner()
    scenario = runner.load_scenario("feature_feedback_ai_assistant")

    res = benchmark(lambda: asyncio.run(runner.run_scenario(scenario, personas, max_turns=50)))
    assert res.success is True
    assert len(res.transcript) == 50
    if benchmark.stats is not None:
        assert benchmark.stats["mean"] < 300.0


@pytest.mark.benchmark
def test_benchmark_realism_evaluation_under_30s(benchmark: Any) -> None:
    """NFR-1.4: Realism evaluation must complete well under 30 seconds per scenario."""
    pm = PersonaManager()
    personas = asyncio.run(pm.list_personas())[:10]
    runner = ScenarioRunner()
    scenario = runner.load_scenario("feature_feedback_ai_assistant")
    sim_res = asyncio.run(runner.run_scenario(scenario, personas))
    evaluator = RealismEvaluator()

    score = benchmark(lambda: asyncio.run(evaluator.evaluate(sim_res)))
    assert score.overall_score >= 70.0
    if benchmark.stats is not None:
        assert benchmark.stats["mean"] < 30.0


@pytest.mark.benchmark
def test_benchmark_50_persona_scenario_batch_under_30min(benchmark: Any) -> None:
    """NFR-1.3: 50 persona-scenario combinations (10 personas x 5 scenarios) under 30 minutes."""
    pm = PersonaManager()
    personas = asyncio.run(pm.list_personas())[:10]
    runner = ScenarioRunner(parallel_limit=5)
    scenarios = runner.list_scenarios(category="feature_validation")[:5]

    results = benchmark(lambda: asyncio.run(runner.run_batch(scenarios, personas)))
    assert len(results) == 5
    assert all(r.success for r in results)
    if benchmark.stats is not None:
        assert benchmark.stats["mean"] < 1800.0
