"""Product validation orchestration powered by synthetic customer simulation (W6-01)."""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from product_value_system.simulation.persona_manager import Persona, PersonaManager
from product_value_system.simulation.realism_evaluator import RealismEvaluator, RealismScore
from product_value_system.simulation.scenario_runner import (
    Scenario,
    ScenarioRunner,
    ScenarioSimulationResult,
)

DEFAULT_VALIDATION_CATEGORIES = (
    "feature_validation",
    "usability_testing",
    "value_proposition",
    "edge_cases",
)


@dataclass
class ProductValidationReport:
    """Comprehensive synthetic product validation report with realism assessment."""

    product_concept: str
    personas_tested: int
    scenarios_executed: int
    simulation_results: list[ScenarioSimulationResult]
    realism_scores: list[RealismScore]
    average_realism_score: float
    average_rating: float
    recommendations: list[str]
    evidence_sources: list[str] = field(default_factory=lambda: ["simulation", "realism_evaluator"])
    duration_seconds: float = 0.0
    markdown_report: str = ""
    disclaimer: str = (
        "Synthetic customer validation report — intended to prioritize hypotheses prior to "
        "real user research, not as a substitute for human validation."
    )

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``ProductValidationReport`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "product_concept": self.product_concept,
            "personas_tested": self.personas_tested,
            "scenarios_executed": self.scenarios_executed,
            "average_realism_score": round(self.average_realism_score, 2),
            "average_rating": round(self.average_rating, 2),
            "recommendations": list(self.recommendations),
            "evidence_sources": list(self.evidence_sources),
            "duration_seconds": round(self.duration_seconds, 4),
            "realism_scores": [s.to_dict() for s in self.realism_scores],
            "simulation_results": [r.to_dict() for r in self.simulation_results],
            "disclaimer": self.disclaimer,
        }


def _select_diverse_personas(
    personas: Sequence[Persona],
    limit: int,
) -> list[Persona]:
    """Select up to ``limit`` personas stratified across age buckets for broad coverage."""
    if len(personas) <= limit:
        return list(personas)
    buckets: dict[str, list[Persona]] = {
        "18-25": [],
        "26-35": [],
        "36-50": [],
        "51-65": [],
        "65+": [],
    }
    for p in personas:
        age = int(p.demographics.get("age", 35))
        key = (
            "18-25"
            if age <= 25
            else "26-35"
            if age <= 35
            else "36-50"
            if age <= 50
            else "51-65"
            if age <= 65
            else "65+"
        )
        buckets[key].append(p)

    selected: list[Persona] = []
    ordered_keys = list(buckets.keys())
    idx = 0
    while len(selected) < limit:
        progressed = False
        for k in ordered_keys:
            if len(selected) >= limit:
                break
            if idx < len(buckets[k]):
                selected.append(buckets[k][idx])
                progressed = True
        if not progressed:
            break
        idx += 1
    return selected


def _synthesize_recommendations(
    results: Sequence[ScenarioSimulationResult],
    scores: Sequence[RealismScore],
) -> list[str]:
    recs: list[str] = []
    seen: set[str] = set()
    for res in results:
        for sug in res.structured_feedback.get("suggestions", ()):
            norm = " ".join(str(sug).split())
            if norm and norm.lower() not in seen:
                seen.add(norm.lower())
                recs.append(norm)
            if len(recs) >= 6:
                break
        if len(recs) >= 6:
            break

    if any(not s.meets_threshold for s in scores):
        recs.append(
            "One or more scenarios scored below the realism threshold; inspect flagged turns "
            "and corroborate findings with targeted human user interviews."
        )
    if not recs:
        recs.append(
            "Validate high-priority assumptions with real user interviews "
            "before committing build capacity."
        )
    return recs


class ProductValidator:
    """Orchestrates multi-persona, multi-scenario synthetic product concept validation."""

    def __init__(
        self,
        persona_manager: PersonaManager | None = None,
        scenario_runner: ScenarioRunner | None = None,
        realism_evaluator: RealismEvaluator | None = None,
        *,
        llm_adapter: Any | None = None,
    ) -> None:
        self.persona_manager = persona_manager or PersonaManager()
        self.scenario_runner = scenario_runner or ScenarioRunner()
        self.realism_evaluator = realism_evaluator or RealismEvaluator()
        self.llm_adapter = llm_adapter

    async def validate(
        self,
        product_concept: str,
        *,
        persona_filters: Mapping[str, Any] | None = None,
        scenario_categories: Sequence[str] | None = None,
        num_personas: int = 10,
        scenarios_per_category: int = 2,
        real_user_baseline: Mapping[str, Any] | Sequence[str] | None = None,
    ) -> ProductValidationReport:
        """Validate a product concept across diverse personas and scenario categories."""
        started = time.perf_counter()
        pool = await self.persona_manager.list_personas(persona_filters)
        selected_personas = _select_diverse_personas(pool, max(1, num_personas))

        categories = list(scenario_categories or DEFAULT_VALIDATION_CATEGORIES)
        chosen_scenarios: list[Scenario] = []
        for cat in categories:
            cat_scenarios = self.scenario_runner.list_scenarios(category=cat)
            for sc in cat_scenarios[: max(1, scenarios_per_category)]:
                # Inject the product concept directly into the scenario task
                chosen_scenarios.append(
                    Scenario(
                        id=sc.id,
                        name=sc.name,
                        description=sc.description,
                        task=f"Product concept: {product_concept}. {sc.task}",
                        required_personas=sc.required_personas,
                        expected_duration_minutes=sc.expected_duration_minutes,
                        complexity=sc.complexity,
                        category=sc.category,
                        max_turns=sc.max_turns,
                        expected_outcomes=list(sc.expected_outcomes),
                        success_criteria=list(sc.success_criteria),
                        metadata=dict(sc.metadata),
                    )
                )

        if not chosen_scenarios:
            chosen_scenarios = [
                Scenario(
                    id="ad_hoc_concept_validation",
                    name="Ad-hoc Concept Validation",
                    task=(
                        "Evaluate the following product concept and share value, "
                        f"concerns, and suggestions: {product_concept}"
                    ),
                    required_personas=min(3, len(selected_personas)),
                    category="feature_validation",
                )
            ]

        sim_results = await self.scenario_runner.run_batch(
            chosen_scenarios,
            selected_personas,
            llm_adapter=self.llm_adapter,
        )
        baselines = (
            [real_user_baseline for _ in sim_results] if real_user_baseline is not None else None
        )
        realism_scores = await self.realism_evaluator.evaluate_batch(
            sim_results,
            real_user_baselines=baselines,
        )

        avg_realism = (
            sum(s.overall_score for s in realism_scores) / len(realism_scores)
            if realism_scores
            else 0.0
        )
        ratings = [
            float(
                r.structured_feedback.get(
                    "rating", r.structured_feedback.get("average_rating", 3.0)
                )
            )
            for r in sim_results
            if r.structured_feedback
        ]
        avg_rating = sum(ratings) / len(ratings) if ratings else 3.0
        recommendations = _synthesize_recommendations(sim_results, realism_scores)
        md_report = self.realism_evaluator.generate_report(realism_scores)

        return ProductValidationReport(
            product_concept=product_concept,
            personas_tested=len(selected_personas),
            scenarios_executed=len(sim_results),
            simulation_results=sim_results,
            realism_scores=realism_scores,
            average_realism_score=round(avg_realism, 2),
            average_rating=round(avg_rating, 2),
            recommendations=recommendations,
            duration_seconds=round(time.perf_counter() - started, 4),
            markdown_report=md_report,
        )

    async def compare_concepts(
        self,
        concept_a: str,
        concept_b: str,
        *,
        persona_filters: Mapping[str, Any] | None = None,
        scenario_categories: Sequence[str] | None = None,
        num_personas: int = 6,
        scenarios_per_category: int = 1,
    ) -> dict[str, Any]:
        """Run identical personas and scenarios against two product concepts (A vs. B)."""
        cats = list(scenario_categories or ("feature_validation", "value_proposition"))
        report_a = await self.validate(
            concept_a,
            persona_filters=persona_filters,
            scenario_categories=cats,
            num_personas=num_personas,
            scenarios_per_category=scenarios_per_category,
        )
        report_b = await self.validate(
            concept_b,
            persona_filters=persona_filters,
            scenario_categories=cats,
            num_personas=num_personas,
            scenarios_per_category=scenarios_per_category,
        )
        rating_delta = round(report_a.average_rating - report_b.average_rating, 3)
        realism_delta = round(report_a.average_realism_score - report_b.average_realism_score, 2)
        if abs(rating_delta) < 0.05:
            preferred = "tie"
        elif rating_delta > 0:
            preferred = "concept_a"
        else:
            preferred = "concept_b"
        return {
            "concept_a": report_a.to_dict(),
            "concept_b": report_b.to_dict(),
            "preferred": preferred,
            "rating_delta": rating_delta,
            "realism_delta": realism_delta,
            "personas_tested": report_a.personas_tested,
            "scenarios_per_concept": report_a.scenarios_executed,
        }


__all__ = [
    "DEFAULT_VALIDATION_CATEGORIES",
    "ProductValidationReport",
    "ProductValidator",
]
