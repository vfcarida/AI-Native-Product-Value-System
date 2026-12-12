"""Unit tests for W6-01 ScenarioRunner, 50-scenario library, and EVO-009 compatibility."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

from product_value_system.simulation.persona_factory import PersonaFactory
from product_value_system.simulation.persona_manager import Persona, PersonaManager
from product_value_system.simulation.scenario_runner import (
    DEFAULT_SCENARIOS_DIR,
    MAX_RESULT_BYTES,
    Scenario,
    ScenarioNotFoundError,
    ScenarioRunner,
    ScenarioSimulationResult,
)
from product_value_system.simulation.tinytroupe_adapter import TinyTroupeAdapter


async def _get_personas(count: int = 3) -> list[Persona]:
    pm = PersonaManager()
    all_p = await pm.list_personas()
    return all_p[:count]


class _SlowChatAdapter:
    async def chat(self, messages: list[dict[str, str]]) -> str:
        await asyncio.sleep(0.2)
        return "Delayed turn"


class TestScenarioSchemaAndLibrary:
    def test_scenario_roundtrip_and_complexity_coercion(self) -> None:
        sc = Scenario.from_dict(
            {
                "id": "sc_test",
                "name": "Test Scenario",
                "task": "Evaluate checkout flow",
                "required_personas": 2,
                "expected_duration_minutes": 4,
                "complexity": "HIGH",
                "category": "usability_testing",
                "expected_outcomes": ["clear friction list"],
                "success_criteria": ["realism >= 70"],
            }
        )
        assert sc.complexity == "high"
        rebuilt = Scenario.from_dict(sc.to_dict())
        assert rebuilt == sc

    def test_runner_validates_init_params(self) -> None:
        with pytest.raises(ValueError, match="timeout_seconds"):
            ScenarioRunner(timeout_seconds=0.0)
        with pytest.raises(ValueError, match="parallel_limit"):
            ScenarioRunner(parallel_limit=0)

    def test_default_library_has_50_scenarios_across_6_categories(self) -> None:
        runner = ScenarioRunner(scenarios_dir=DEFAULT_SCENARIOS_DIR)
        scenarios = runner.list_scenarios()
        assert len(scenarios) == 50

        expected_counts = {
            "feature_validation": 10,
            "usability_testing": 10,
            "value_proposition": 10,
            "edge_cases": 10,
            "group_decision": 5,
            "accessibility": 5,
        }
        for category, expected in expected_counts.items():
            matched = runner.list_scenarios(category=category)
            assert len(matched) == expected, f"Category {category} had {len(matched)}"

    def test_load_scenario_by_id_and_json_and_not_found(self, tmp_path: Path) -> None:
        runner = ScenarioRunner()
        ai_sc = runner.load_scenario("feature_feedback_ai_assistant")
        assert ai_sc.id == "feature_feedback_ai_assistant"
        assert ai_sc.category == "feature_validation"

        # JSON scenario loading support
        (tmp_path / "custom_json.json").write_text(
            json.dumps(
                {
                    "id": "custom_json_sc",
                    "name": "Custom JSON",
                    "task": "Evaluate JSON scenario",
                    "complexity": "low",
                    "category": "edge_cases",
                }
            ),
            encoding="utf-8",
        )
        tmp_runner = ScenarioRunner(scenarios_dir=tmp_path)
        loaded = tmp_runner.load_scenario("custom_json_sc")
        assert loaded.complexity == "low"
        assert len(tmp_runner.list_scenarios(complexity="low")) == 1
        assert tmp_runner.list_scenarios(complexity="high") == []

        with pytest.raises(ScenarioNotFoundError):
            tmp_runner.load_scenario("nonexistent_scenario")

        empty_runner = ScenarioRunner(scenarios_dir=tmp_path / "missing")
        assert empty_runner.list_scenarios() == []


class TestScenarioExecution:
    @pytest.mark.asyncio
    async def test_single_and_multi_persona_execution(self) -> None:
        runner = ScenarioRunner()
        sc = runner.load_scenario("feature_feedback_ai_assistant")
        personas = await _get_personas(3)

        single = await runner.run_scenario(sc, [personas[0]])
        assert isinstance(single, ScenarioSimulationResult)
        assert single.success is True
        assert len(single.transcript) >= 4
        assert single.serialized_size_bytes() < MAX_RESULT_BYTES
        assert "not a replacement for real user research" in single.disclaimer

        multi = await runner.run_scenario(sc, personas)
        assert multi.success is True
        assert {t["persona_id"] for t in multi.transcript} == {p.id for p in personas}
        assert multi.structured_feedback["turn_count"] == len(multi.transcript)

    @pytest.mark.asyncio
    async def test_empty_personas_returns_failed_result(self) -> None:
        runner = ScenarioRunner()
        sc = runner.load_scenario("feature_feedback_ai_assistant")
        res = await runner.run_scenario(sc, [])
        assert res.success is False
        assert "at least 1 persona" in (res.error_message or "")

    @pytest.mark.asyncio
    async def test_timeout_returns_partial_result(self) -> None:
        runner = ScenarioRunner(timeout_seconds=0.05)
        sc = Scenario(id="slow_sc", name="Slow", task="Wait", max_turns=4)
        personas = await _get_personas(2)
        res = await runner.run_scenario(sc, personas, llm_adapter=_SlowChatAdapter())
        assert res.success is False
        assert res.partial_failure is True
        assert "timed out" in (res.error_message or "").lower()

    @pytest.mark.asyncio
    async def test_unexpected_exception_handled_gracefully(self) -> None:
        runner = ScenarioRunner()
        sc = Scenario(id="err_sc", name="Err", task="Explode")
        personas = await _get_personas(1)
        with patch(
            "product_value_system.simulation.scenario_runner.TinyTroupeIntegration.create_agent",
            side_effect=RuntimeError("boom"),
        ):
            res = await runner.run_scenario(sc, personas)
        assert res.success is False
        assert "boom" in (res.error_message or "")

    @pytest.mark.asyncio
    async def test_run_batch_concurrent_and_empty(self) -> None:
        runner = ScenarioRunner(parallel_limit=3)
        assert await runner.run_batch([], []) == []

        personas = await _get_personas(3)
        scenarios = runner.list_scenarios(category="accessibility")
        results = await runner.run_batch(scenarios, personas, max_concurrency=3)
        assert len(results) == 5
        assert all(r.success for r in results)
        assert all(r.serialized_size_bytes() < MAX_RESULT_BYTES for r in results)


class TestLegacyEvo009Compatibility:
    @pytest.mark.asyncio
    async def test_legacy_yaml_and_hypothesis_validation_preserved(self, tmp_path: Path) -> None:
        adapter = TinyTroupeAdapter(max_cost_usd=1.0)
        factory = PersonaFactory(Path("config/simulation/persona_templates.yaml"))
        runner = ScenarioRunner(adapter, factory)

        yaml_path = tmp_path / "legacy_scenario.yaml"
        yaml_path.write_text(
            yaml.safe_dump(
                {
                    "scenario_name": "legacy_checkout",
                    "population": {"template": "mainstream_user", "size": 4},
                    "scenario": {
                        "interactions": [{"prompt": "Test prompt?", "target_personas": "all"}]
                    },
                }
            ),
            encoding="utf-8",
        )
        legacy_res = await runner.run_scenario(yaml_path)
        assert legacy_res.scenario_name == "legacy_checkout"
        assert legacy_res.population_size == 4

        hyp_res = await runner.run_hypothesis_validation(
            outcome_hypothesis={"hypothesis": "One-click fintech checkout increases conversion"},
            problem_context={"domain": "fintech payments"},
            population_size=5,
        )
        assert hyp_res.population_size == 5

        bare_runner = ScenarioRunner()
        with pytest.raises(ValueError, match="ScenarioRunner"):
            await bare_runner.run_scenario(yaml_path)
        with pytest.raises(ValueError, match="ScenarioRunner"):
            await bare_runner.run_hypothesis_validation({}, {})
