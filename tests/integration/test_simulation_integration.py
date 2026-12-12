"""Integration tests for W6-01 TinyTroupe synthetic customer simulation workflows."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from product_value_system.agents.discovery_agent import DiscoveryAgent
from product_value_system.agents.validation_agent import ValidationAgent
from product_value_system.contracts.config_schemas import SimulationConfigFile, validate_config_file
from product_value_system.orchestrator.trajectory_recorder import TrajectoryRecorder
from product_value_system.simulation.persona_manager import PersonaManager
from product_value_system.simulation.realism_evaluator import RealismEvaluator
from product_value_system.simulation.scenario_runner import ScenarioRunner
from product_value_system.simulation.tinytroupe_adapter import TINYTROUPE_AVAILABLE
from product_value_system.validation.product_validator import ProductValidator

BASELINES_DIR = Path("tests/fixtures/real_user_baselines")


def _load_proxy_baseline(filename: str) -> list[str]:
    path = BASELINES_DIR / filename
    return [
        json.loads(line)["response"]
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


class TestSimulationEndToEndWorkflow:
    @pytest.mark.asyncio
    async def test_ai_assistant_scenario_meets_realism_and_proxy_baseline_targets(self) -> None:
        pm = PersonaManager()
        runner = ScenarioRunner()
        evaluator = RealismEvaluator(threshold=70.0)

        scenario = runner.load_scenario("feature_feedback_ai_assistant")
        persona_ids = [
            "genz_cs_student",
            "young_retail_associate",
            "tech_savvy_millennial",
            "pediatric_registered_nurse",
            "enterprise_vp_engineering",
            "small_bakery_owner",
            "regional_bank_director",
            "veteran_solutions_architect",
            "retired_civil_engineer",
            "retired_software_pioneer",
        ]
        personas = [await pm.load_persona(pid) for pid in persona_ids]
        result = await runner.run_scenario(scenario, personas)
        assert result.success is True
        assert len(result.transcript) >= 10

        baseline = _load_proxy_baseline("ai_assistant_feedback.jsonl")
        score = await evaluator.evaluate(result, real_user_baseline={"responses": baseline})
        assert score.overall_score >= 70.0
        assert score.meets_threshold is True
        assert score.hallucinations == []
        assert score.baseline_comparison is not None
        assert score.baseline_comparison["kl_divergence"] < 0.30
        assert score.baseline_comparison["sentiment_alignment"] >= 0.70

    @pytest.mark.asyncio
    async def test_feature_feedback_proxy_baseline_alignment(self) -> None:
        pm = PersonaManager()
        runner = ScenarioRunner()
        evaluator = RealismEvaluator(threshold=70.0)

        scenario = runner.load_scenario("feature_predictive_search")
        personas = (await pm.list_personas())[:10]
        result = await runner.run_scenario(scenario, personas)
        baseline = _load_proxy_baseline("feature_feedback_baseline.jsonl")
        score = await evaluator.evaluate(result, real_user_baseline={"responses": baseline})
        assert score.overall_score >= 70.0
        assert score.baseline_comparison is not None
        assert score.baseline_comparison["kl_divergence"] < 0.30

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "category",
        [
            "feature_validation",
            "usability_testing",
            "value_proposition",
            "edge_cases",
            "group_decision",
            "accessibility",
        ],
    )
    async def test_all_six_scenario_categories_execute_with_high_realism(
        self, category: str
    ) -> None:
        pm = PersonaManager()
        runner = ScenarioRunner()
        evaluator = RealismEvaluator(threshold=70.0)

        scenarios = runner.list_scenarios(category=category)
        assert len(scenarios) >= 5
        filters = {"has_accessibility_needs": True} if category == "accessibility" else None
        personas = (await pm.list_personas(filters))[:4]
        assert len(personas) >= 3

        result = await runner.run_scenario(scenarios[0], personas)
        assert result.success is True
        score = await evaluator.evaluate(result)
        assert score.overall_score >= 70.0


class TestAgentAndValidatorIntegration:
    @pytest.mark.asyncio
    async def test_validation_agent_simulate_customer_feedback(self) -> None:
        agent = ValidationAgent()
        out = await agent.simulate_customer_feedback(
            "AI-assisted sprint retro synthesizer with automated action tracking",
            num_personas=10,
        )
        assert out["personas_tested"] == 10
        assert out["success"] is True
        assert out["realism_score"] >= 70.0
        assert len(out["transcript"]) >= 10
        assert "not a replacement" in out["disclaimer"]

    @pytest.mark.asyncio
    async def test_validation_agent_test_with_personas_and_validate_with_simulation(self) -> None:
        pm = PersonaManager()
        runner = ScenarioRunner()
        agent = ValidationAgent(persona_manager=pm, scenario_runner=runner)

        personas = (await pm.list_personas({"region": ["US", "Europe"]}))[:4]
        scenarios = [
            runner.load_scenario("feature_feedback_ai_assistant"),
            runner.load_scenario("value_prop_freemium_vs_pro"),
        ]
        baseline = _load_proxy_baseline("feature_feedback_baseline.jsonl")
        direct = await agent.test_with_personas(personas, scenarios, real_user_baseline=baseline)
        assert direct["scenarios_executed"] == 2
        assert direct["average_realism_score"] >= 70.0
        assert "# Simulation Realism Report" in direct["report_markdown"]

        validated = await agent.validate_with_simulation(
            "Self-service SaaS budget forecasting assistant",
            num_personas=10,
            scenario_categories=["feature_validation", "value_proposition"],
            scenarios_per_category=1,
            real_user_baseline=baseline,
        )
        assert validated["simulation_feedback"]["personas_tested"] == 10
        assert validated["simulation_feedback"]["scenarios_executed"] == 2
        assert validated["simulation_feedback"]["realism_score"] >= 70.0
        assert "simulation" in validated["evidence_sources"]
        assert len(validated["simulation_feedback"]["recommendations"]) >= 1

    @pytest.mark.asyncio
    async def test_validation_agent_captures_w401_trajectory_steps(self) -> None:
        agent = ValidationAgent()
        recorder = TrajectoryRecorder(enabled=True)
        async with recorder.capture_trajectory(
            task="w601_validation_trace",
            agent_type="validation",
        ):
            await agent.simulate_customer_feedback(
                "Smart invoice reconciler",
                num_personas=3,
                max_turns=3,
            )
        traj = recorder.last_trajectory
        assert traj is not None
        actions = [s.action for s in traj.steps]
        assert "simulation.persona_turn" in actions
        assert "validation_agent.simulate_customer_feedback" in actions

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "domain",
        ["fintech", "healthcare", "edtech", "devtools", "ecommerce"],
    )
    async def test_discovery_agent_get_synthetic_insights_across_5_domains(
        self, domain: str
    ) -> None:
        # DiscoveryAgent.get_synthetic_insights works independently of legacy execute() deps
        agent = DiscoveryAgent.__new__(DiscoveryAgent)
        insights = await agent.get_synthetic_insights(domain=domain, num_personas=5)
        assert insights["domain"] == domain
        assert insights["personas_consulted"] == 5
        assert insights["realism_score"] >= 70.0
        assert len(insights["transcript"]) >= 5
        assert "not a replacement" in insights["disclaimer"]

    @pytest.mark.asyncio
    async def test_product_validator_validate_and_compare_concepts(self) -> None:
        validator = ProductValidator()
        report = await validator.validate(
            "Unified API contract monitor with instant Slack alerts",
            persona_filters={"tech_savviness": ["intermediate", "expert"]},
            scenario_categories=["feature_validation", "usability_testing"],
            num_personas=6,
            scenarios_per_category=1,
        )
        assert report.personas_tested == 6
        assert report.scenarios_executed == 2
        assert report.average_realism_score >= 70.0
        assert "simulation" in report.evidence_sources
        assert report.to_dict()["personas_tested"] == 6

        comparison = await validator.compare_concepts(
            "Flat 19 USD/month unlimited team seats",
            "Pay-per-query usage credits with 10 USD minimum",
            num_personas=4,
            scenario_categories=["value_proposition"],
        )
        assert comparison["preferred"] in {"concept_a", "concept_b", "tie"}
        assert comparison["personas_tested"] == 4
        assert comparison["scenarios_per_concept"] == 1


class TestSimulationConfigContract:
    def test_simulation_yaml_validates_and_defaults_opt_in_disabled(self) -> None:
        cfg = validate_config_file(Path("config/simulation.yaml"), schema=SimulationConfigFile)
        assert isinstance(cfg, SimulationConfigFile)
        assert cfg.simulation.tinytroupe.enabled is False
        assert cfg.simulation.personas.min_library_size == 50
        assert cfg.simulation.scenarios.min_library_size == 50
        assert cfg.simulation.realism_evaluation.realism_threshold == 70.0
        assert cfg.simulation.validation_workflow.always_label_synthetic_output is True


@pytest.mark.integration_real
@pytest.mark.skipif(
    not (TINYTROUPE_AVAILABLE and bool(os.getenv("OPENAI_API_KEY"))),
    reason="Requires optional tinytroupe extra and live OPENAI_API_KEY",
)
@pytest.mark.asyncio
async def test_live_tinytroupe_smoke() -> None:
    """Opt-in live TinyTroupe smoke test (skipped in offline CI)."""
    agent = ValidationAgent()
    result = await agent.simulate_customer_feedback(
        "Live smoke concept", num_personas=2, max_turns=2
    )
    assert result["success"] is True
