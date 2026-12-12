"""Validation Agent integrating TinyTroupe synthetic customer simulation (W6-01)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from product_value_system.simulation.persona_manager import Persona, PersonaManager
from product_value_system.simulation.realism_evaluator import RealismEvaluator
from product_value_system.simulation.scenario_runner import Scenario, ScenarioRunner
from product_value_system.validation.product_validator import (
    ProductValidator,
    _select_diverse_personas,
)


class ValidationAgent:
    """
    Agent specializing in rapid hypothesis validation via synthetic customer personas.

    Wraps :class:`PersonaManager`, :class:`ScenarioRunner`, :class:`RealismEvaluator`,
    and :class:`ProductValidator`, and automatically emits trajectory steps whenever an
    active W4-01 :class:`TrajectoryRecorder` is present.
    """

    def __init__(
        self,
        persona_manager: PersonaManager | None = None,
        scenario_runner: ScenarioRunner | None = None,
        realism_evaluator: RealismEvaluator | None = None,
        product_validator: ProductValidator | None = None,
        *,
        llm_adapter: Any | None = None,
    ) -> None:
        self.persona_manager = persona_manager or PersonaManager()
        self.scenario_runner = scenario_runner or ScenarioRunner()
        self.realism_evaluator = realism_evaluator or RealismEvaluator()
        self.llm_adapter = llm_adapter
        self.product_validator = product_validator or ProductValidator(
            persona_manager=self.persona_manager,
            scenario_runner=self.scenario_runner,
            realism_evaluator=self.realism_evaluator,
            llm_adapter=self.llm_adapter,
        )

    async def simulate_customer_feedback(
        self,
        product_concept: str,
        num_personas: int = 10,
        *,
        persona_filters: Mapping[str, Any] | None = None,
        max_turns: int | None = None,
    ) -> dict[str, Any]:
        """Gather rapid synthetic customer feedback for a concept across diverse personas."""
        pool = await self.persona_manager.list_personas(persona_filters)
        personas = _select_diverse_personas(pool, max(1, num_personas))
        scenario = Scenario(
            id="concept_feedback_simulation",
            name="Concept Feedback Simulation",
            category="feature_validation",
            task=(
                f"Evaluate the product concept '{product_concept}'. Share your honest first "
                "impression, primary concerns, willingness to adopt, and concrete suggestions."
            ),
            required_personas=len(personas),
            max_turns=max_turns or max(4, len(personas) * 2),
        )
        result = await self.scenario_runner.run_scenario(
            scenario,
            personas,
            llm_adapter=self.llm_adapter,
            max_turns=max_turns,
        )
        realism = await self.realism_evaluator.evaluate(result)
        self._record_trajectory(
            action="simulate_customer_feedback",
            observation=f"concept={product_concept[:80]} personas={len(personas)}",
            outcome=(
                f"realism={realism.overall_score:.1f} "
                f"rating={result.structured_feedback.get('rating', 0.0)}"
            ),
            success=result.success,
        )
        return {
            "product_concept": product_concept,
            "personas_tested": len(personas),
            "persona_ids": [p.id for p in personas],
            "scenario_id": result.scenario_id,
            "transcript": result.transcript,
            "structured_feedback": result.structured_feedback,
            "realism_score": realism.overall_score,
            "realism_details": realism.to_dict(),
            "duration_seconds": result.duration_seconds,
            "success": result.success,
            "disclaimer": result.disclaimer,
        }

    async def test_with_personas(
        self,
        personas: Sequence[Persona],
        scenarios: Sequence[Scenario],
        *,
        real_user_baseline: Mapping[str, Any] | Sequence[str] | None = None,
    ) -> dict[str, Any]:
        """Execute specific personas against explicit validation scenarios and score realism."""
        results = await self.scenario_runner.run_batch(
            list(scenarios),
            list(personas),
            llm_adapter=self.llm_adapter,
        )
        baselines = (
            [real_user_baseline for _ in results] if real_user_baseline is not None else None
        )
        realism_scores = await self.realism_evaluator.evaluate_batch(
            results,
            real_user_baselines=baselines,
        )
        avg_realism = (
            sum(s.overall_score for s in realism_scores) / len(realism_scores)
            if realism_scores
            else 0.0
        )
        self._record_trajectory(
            action="test_with_personas",
            observation=f"personas={len(personas)} scenarios={len(scenarios)}",
            outcome=f"completed={len(results)} avg_realism={avg_realism:.1f}",
            success=all(r.success for r in results),
        )
        return {
            "personas_tested": len(personas),
            "scenarios_executed": len(results),
            "results": [r.to_dict() for r in results],
            "realism_scores": [s.to_dict() for s in realism_scores],
            "average_realism_score": round(avg_realism, 2),
            "report_markdown": self.realism_evaluator.generate_report(realism_scores),
        }

    async def validate_with_simulation(
        self,
        product_concept: str,
        *,
        num_personas: int = 10,
        scenario_categories: Sequence[str] | None = None,
        persona_filters: Mapping[str, Any] | None = None,
        scenarios_per_category: int = 1,
        real_user_baseline: Mapping[str, Any] | Sequence[str] | None = None,
    ) -> dict[str, Any]:
        """Run full multi-category validation and return a structured validation artifact."""
        report = await self.product_validator.validate(
            product_concept,
            persona_filters=persona_filters,
            scenario_categories=scenario_categories,
            num_personas=num_personas,
            scenarios_per_category=scenarios_per_category,
            real_user_baseline=real_user_baseline,
        )
        self._record_trajectory(
            action="validate_with_simulation",
            observation=f"concept={product_concept[:80]} personas={report.personas_tested}",
            outcome=(
                f"scenarios={report.scenarios_executed} "
                f"avg_realism={report.average_realism_score:.1f}"
            ),
            success=report.average_realism_score >= self.realism_evaluator.threshold,
        )
        return {
            "product_concept": product_concept,
            "simulation_feedback": {
                "personas_tested": report.personas_tested,
                "scenarios_executed": report.scenarios_executed,
                "realism_score": report.average_realism_score,
                "average_rating": report.average_rating,
                "recommendations": report.recommendations,
                "report_markdown": report.markdown_report,
            },
            "evidence_sources": list(report.evidence_sources),
            "duration_seconds": report.duration_seconds,
            "disclaimer": report.disclaimer,
        }

    @staticmethod
    def _record_trajectory(
        *,
        action: str,
        observation: str,
        outcome: str,
        success: bool,
    ) -> None:
        from product_value_system.orchestrator.trajectory_recorder import get_active_recorder

        recorder = get_active_recorder()
        if recorder is not None:
            recorder.record_step_sync(
                observation=observation,
                thought="Synthesize customer validation evidence from TinyTroupe simulation",
                action=f"validation_agent.{action}",
                action_input={"success": success},
                result=outcome,
                error=None if success else outcome,
            )


__all__ = ["ValidationAgent"]
