"""
Scenario Runner for executing customer simulation workflows (EVO-009 & W6-01).

Preserves the full EVO-009 API (``ScenarioRunner(adapter, factory).run_scenario(yaml_path)``
and ``run_hypothesis_validation(...)``) while adding W6-01 declarative ``Scenario`` loading,
multi-persona ``TinyTroupeIntegration`` orchestration, parallel batch execution, and
timeout/partial-result handling.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, overload

import yaml

from product_value_system.simulation.persona_factory import PersonaFactory
from product_value_system.simulation.persona_manager import Persona
from product_value_system.simulation.population_generator import (
    DemographicSegment,
    PopulationGenerator,
    PopulationSpec,
)
from product_value_system.simulation.tinytroupe_adapter import (
    SimulationResult,
    TinyTroupeAdapter,
)
from product_value_system.simulation.tinytroupe_integration import TinyTroupeIntegration

logger = logging.getLogger(__name__)

DEFAULT_SCENARIOS_DIR = Path(__file__).resolve().parent / "scenarios"
MAX_RESULT_BYTES = 100 * 1024  # NFR-2.4: < 100 KB per scenario result


class ScenarioNotFoundError(KeyError):
    """Raised when a scenario ID cannot be located in the scenario library."""


@dataclass
class Scenario:
    """Declarative product-validation scenario executed with synthetic personas (W6-01)."""

    id: str
    name: str
    task: str
    required_personas: int = 1
    expected_duration_minutes: int = 5
    complexity: Literal["low", "medium", "high"] = "medium"
    category: str = "feature_validation"
    description: str = ""
    max_turns: int = 4
    expected_outcomes: list[str] = field(default_factory=list)
    success_criteria: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``Scenario`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "task": self.task,
            "required_personas": self.required_personas,
            "expected_duration_minutes": self.expected_duration_minutes,
            "complexity": self.complexity,
            "category": self.category,
            "max_turns": self.max_turns,
            "expected_outcomes": list(self.expected_outcomes),
            "success_criteria": list(self.success_criteria),
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Scenario:
        """Construct a ``Scenario`` instance from a serialized dictionary.

        Args:
            data: Input value for data.

        Returns:
            Scenario: Computed result of ``from_dict``.
        """
        raw_complexity = str(data.get("complexity", "medium")).lower()
        complexity: Literal["low", "medium", "high"] = (
            "low" if raw_complexity == "low" else ("high" if raw_complexity == "high" else "medium")
        )
        return cls(
            id=str(data["id"]),
            name=str(data["name"]),
            description=str(data.get("description", "")),
            task=str(data["task"]),
            required_personas=max(1, int(data.get("required_personas", 1))),
            expected_duration_minutes=max(1, int(data.get("expected_duration_minutes", 5))),
            complexity=complexity,
            category=str(data.get("category", "feature_validation")),
            max_turns=max(1, int(data.get("max_turns", 4))),
            expected_outcomes=[str(x) for x in (data.get("expected_outcomes") or ())],
            success_criteria=[str(x) for x in (data.get("success_criteria") or ())],
            metadata=dict(data.get("metadata") or {}),
        )


@dataclass
class ScenarioSimulationResult:
    """Structured outcome from executing a W6-01 :class:`Scenario` with synthetic personas."""

    scenario_id: str
    personas: list[Persona]
    transcript: list[dict[str, Any]]
    structured_feedback: dict[str, Any]
    duration_seconds: float
    success: bool
    error_message: str | None = None
    partial_failure: bool = False
    disclaimer: str = (
        "Synthetic customer simulation output — for hypothesis exploration only, "
        "not a replacement for real user research."
    )

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``ScenarioSimulationResult`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "scenario_id": self.scenario_id,
            "personas": [p.to_dict() for p in self.personas],
            "transcript": list(self.transcript),
            "structured_feedback": dict(self.structured_feedback),
            "duration_seconds": round(self.duration_seconds, 6),
            "success": self.success,
            "error_message": self.error_message,
            "partial_failure": self.partial_failure,
            "disclaimer": self.disclaimer,
        }

    def serialized_size_bytes(self) -> int:
        """Execute serialized size bytes for ``ScenarioSimulationResult``.

        Returns:
            int: Computed result of ``serialized_size_bytes``.
        """
        return len(json.dumps(self.to_dict(), default=str).encode("utf-8"))


class ScenarioRunner:
    """
    Run customer simulation scenarios (EVO-009 YAML/hypothesis flows and W6-01
    persona-scenario library execution with parallel batching and timeout protection).
    """

    def __init__(
        self,
        adapter: TinyTroupeAdapter | None = None,
        factory: PersonaFactory | None = None,
        *,
        scenarios_dir: Path | str | None = None,
        timeout_seconds: float = 600.0,
        parallel_limit: int = 5,
    ) -> None:
        if timeout_seconds <= 0.0:
            raise ValueError("timeout_seconds must be > 0")
        if parallel_limit < 1:
            raise ValueError("parallel_limit must be >= 1")
        self.adapter = adapter
        self.factory = factory
        self.population_generator = PopulationGenerator(factory) if factory is not None else None
        self.scenarios_dir = (
            Path(scenarios_dir) if scenarios_dir is not None else DEFAULT_SCENARIOS_DIR
        )
        self.timeout_seconds = float(timeout_seconds)
        self.parallel_limit = int(parallel_limit)

    @overload
    async def run_scenario(self, scenario_or_path: Path | str) -> SimulationResult:
        """Execute run scenario for ``ScenarioRunner``.

        Args:
            scenario_or_path: Input value for scenario or path.

        Returns:
            SimulationResult: Computed result of ``run_scenario``.
        """
        ...

    @overload
    async def run_scenario(
        self,
        scenario_or_path: Scenario,
        personas: Sequence[Persona],
        llm_adapter: Any | None = None,
        *,
        max_turns: int | None = None,
    ) -> ScenarioSimulationResult:
        """Execute run scenario for ``ScenarioRunner``.

        Args:
            scenario_or_path: Input value for scenario or path.
            personas: Input value for personas.
            llm_adapter: Input value for llm adapter.
            max_turns: Input value for max turns.

        Returns:
            ScenarioSimulationResult: Computed result of ``run_scenario``.
        """
        ...

    async def run_scenario(
        self,
        scenario_or_path: Path | str | Scenario,
        personas: Sequence[Persona] | None = None,
        llm_adapter: Any | None = None,
        *,
        max_turns: int | None = None,
    ) -> SimulationResult | ScenarioSimulationResult:
        """Execute either an EVO-009 YAML path or a W6-01 :class:`Scenario` with personas."""
        if isinstance(scenario_or_path, Scenario):
            return await self._run_w6_scenario(
                scenario=scenario_or_path,
                personas=list(personas or ()),
                llm_adapter=llm_adapter,
                max_turns=max_turns,
            )
        return await self._run_legacy_yaml_scenario(scenario_or_path)

    async def _run_w6_scenario(
        self,
        *,
        scenario: Scenario,
        personas: list[Persona],
        llm_adapter: Any | None,
        max_turns: int | None,
    ) -> ScenarioSimulationResult:
        started = time.perf_counter()
        if not personas:
            return ScenarioSimulationResult(
                scenario_id=scenario.id,
                personas=[],
                transcript=[],
                structured_feedback={},
                duration_seconds=time.perf_counter() - started,
                success=False,
                error_message=f"Scenario '{scenario.id}' requires at least 1 persona",
            )

        effective_turns = (
            max_turns if max_turns is not None else max(scenario.max_turns, len(personas) * 2)
        )
        integration = TinyTroupeIntegration(
            llm_adapter=llm_adapter,
            timeout_seconds=self.timeout_seconds,
            retry_base_delay=0.01,
        )
        transcript: list[dict[str, Any]] = []
        try:
            agents = [await integration.create_agent(p) for p in personas]
            transcript = await integration.run_conversation(
                agents,
                task=scenario.task,
                max_turns=effective_turns,
                timeout_seconds=self.timeout_seconds,
                scenario_id=scenario.id,
            )
            feedback = await integration.extract_feedback(transcript)
            timed_out = integration.last_timed_out
            unavailable = [a.persona.id for a in agents if a.unavailable]
            return ScenarioSimulationResult(
                scenario_id=scenario.id,
                personas=personas,
                transcript=transcript,
                structured_feedback=feedback,
                duration_seconds=time.perf_counter() - started,
                success=not timed_out,
                error_message=(
                    f"Scenario '{scenario.id}' timed out after {self.timeout_seconds:.1f}s "
                    f"(returned {len(transcript)} partial turns)"
                    if timed_out
                    else None
                ),
                partial_failure=timed_out or len(unavailable) > 0,
            )
        except Exception as exc:  # EH-3.1: never crash caller; return partial transcript + error
            logger.error("simulation.scenario.failed scenario=%s error=%s", scenario.id, exc)
            feedback = await integration.extract_feedback(transcript) if transcript else {}
            return ScenarioSimulationResult(
                scenario_id=scenario.id,
                personas=personas,
                transcript=transcript,
                structured_feedback=feedback,
                duration_seconds=time.perf_counter() - started,
                success=False,
                error_message=f"Scenario '{scenario.id}' failed: {exc}",
                partial_failure=len(transcript) > 0,
            )

    async def run_batch(
        self,
        scenarios: Sequence[Scenario],
        personas: Sequence[Persona],
        llm_adapter: Any | None = None,
        *,
        max_concurrency: int | None = None,
        max_turns: int | None = None,
    ) -> list[ScenarioSimulationResult]:
        """Run multiple W6-01 scenarios concurrently with bounded semaphore isolation."""
        scenario_list = list(scenarios)
        if not scenario_list:
            return []
        limit = max(1, int(max_concurrency or self.parallel_limit))
        semaphore = asyncio.Semaphore(limit)
        persona_list = list(personas)

        async def _run_one(sc: Scenario) -> ScenarioSimulationResult:
            async with semaphore:
                return await self._run_w6_scenario(
                    scenario=sc,
                    personas=persona_list,
                    llm_adapter=llm_adapter,
                    max_turns=max_turns,
                )

        return list(await asyncio.gather(*(_run_one(sc) for sc in scenario_list)))

    def _discover_scenario_files(self) -> list[Path]:
        if not self.scenarios_dir.is_dir():
            return []
        files = list(self.scenarios_dir.rglob("*.yaml")) + list(self.scenarios_dir.rglob("*.yml"))
        files.extend(self.scenarios_dir.rglob("*.json"))
        return sorted(files)

    def load_scenario(self, scenario_id: str) -> Scenario:
        """Load a :class:`Scenario` by ID or filename stem from ``scenarios_dir``."""
        norm = scenario_id.strip().lower()
        for path in self._discover_scenario_files():
            data = (
                json.loads(path.read_text(encoding="utf-8"))
                if path.suffix.lower() == ".json"
                else (yaml.safe_load(path.read_text(encoding="utf-8")) or {})
            )
            if not isinstance(data, dict) or "id" not in data:
                continue
            if str(data["id"]).lower() == norm or path.stem.lower() == norm:
                return Scenario.from_dict(data)
        raise ScenarioNotFoundError(f"Scenario '{scenario_id}' not found in {self.scenarios_dir}")

    def list_scenarios(
        self,
        *,
        category: str | None = None,
        complexity: str | None = None,
    ) -> list[Scenario]:
        """List all scenarios in ``scenarios_dir`` optionally filtered by category/complexity."""
        items: list[Scenario] = []
        cat_filter = category.strip().lower() if category is not None else None
        comp_filter = complexity.strip().lower() if complexity is not None else None
        for path in self._discover_scenario_files():
            data = (
                json.loads(path.read_text(encoding="utf-8"))
                if path.suffix.lower() == ".json"
                else (yaml.safe_load(path.read_text(encoding="utf-8")) or {})
            )
            if not isinstance(data, dict) or "id" not in data:
                continue
            sc = Scenario.from_dict(data)
            if cat_filter is not None and sc.category.lower() != cat_filter:
                continue
            if comp_filter is not None and sc.complexity.lower() != comp_filter:
                continue
            items.append(sc)
        return items

    # ------------------------------------------------------------------
    # Legacy EVO-009 methods preserved verbatim for backward compatibility
    # ------------------------------------------------------------------

    async def _run_legacy_yaml_scenario(self, scenario_path: Path | str) -> SimulationResult:
        if self.adapter is None or self.factory is None or self.population_generator is None:
            raise ValueError(
                "EVO-009 YAML scenario execution requires ScenarioRunner(adapter, factory)"
            )
        path = Path(scenario_path)
        if not path.exists():
            raise FileNotFoundError(f"Scenario configuration not found: {path}")

        config = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        population_spec = config.get("population", {})
        total_size = int(population_spec.get("size", 10))
        diversity = float(population_spec.get("diversity_factor", 0.3))

        if "template" in population_spec:
            personas_def = self.factory.generate_population(
                template=str(population_spec["template"]),
                size=total_size,
                diversity_factor=diversity,
            )
        elif "template_distribution" in population_spec:
            dist = {str(k): float(v) for k, v in population_spec["template_distribution"].items()}
            segments = [
                DemographicSegment(template=tpl, proportion=prop) for tpl, prop in dist.items()
            ]
            personas_def = self.population_generator.generate(
                PopulationSpec(
                    total_size=total_size,
                    segments=segments,
                    diversity_factor=diversity,
                )
            )
        else:
            raise ValueError(
                "Population spec must define either 'template' or 'template_distribution'"
            )

        personas = self.adapter.create_personas(personas_def)
        scenario_name = str(config.get("scenario_name", path.stem))
        scenario_cfg = dict(config.get("scenario", {}))

        return await self.adapter.run_scenario(
            scenario_name=scenario_name,
            personas=personas,
            scenario_config=scenario_cfg,
        )

    async def run_hypothesis_validation(
        self,
        outcome_hypothesis: dict[str, Any],
        problem_context: dict[str, Any],
        *,
        population_size: int | None = None,
    ) -> SimulationResult:
        """Run a multi-interaction EVO-009 simulation to explore and validate an outcome."""
        if self.adapter is None or self.factory is None:
            raise ValueError("run_hypothesis_validation requires ScenarioRunner(adapter, factory)")
        scenario_config = self._build_validation_scenario(
            outcome_hypothesis=outcome_hypothesis,
            problem_context=problem_context,
        )

        inferred = self._infer_population_from_context(problem_context)
        resolved_size = population_size if population_size is not None else int(inferred["size"])
        personas_def = self.factory.generate_mixed_population(
            template_distribution=inferred["template_distribution"],
            total_size=resolved_size,
        )
        personas = self.adapter.create_personas(personas_def)

        return await self.adapter.run_scenario(
            scenario_name="hypothesis_validation",
            personas=personas,
            scenario_config=scenario_config,
        )

    def _build_validation_scenario(
        self,
        outcome_hypothesis: dict[str, Any],
        problem_context: dict[str, Any],
    ) -> dict[str, Any]:
        """Build 3-round validation interaction script from an outcome hypothesis."""
        hypothesis_text = str(outcome_hypothesis.get("hypothesis", ""))
        segment = str(
            problem_context.get(
                "user_segment",
                problem_context.get("domain", "general users"),
            )
        )

        return {
            "interactions": [
                {
                    "prompt": (
                        f"As a customer in the '{segment}' segment, you encounter this "
                        f"proposed improvement: {hypothesis_text}. "
                        "How would you react? Would you adopt it and why?"
                    ),
                    "target_personas": "all",
                },
                {
                    "prompt": (
                        "What are your primary concerns, friction points, or trust questions "
                        "about this proposed change?"
                    ),
                    "target_personas": "all",
                },
                {
                    "prompt": (
                        "Compared to your current experience, what specific feature or "
                        "safeguard would make this clearly valuable to you?"
                    ),
                    "target_personas": "all",
                },
            ]
        }

    def _infer_population_from_context(
        self,
        problem_context: dict[str, Any],
    ) -> dict[str, Any]:
        """Select a domain-appropriate persona template mix from problem context."""
        context_blob = " ".join(str(v).lower() for v in problem_context.values())

        if any(kw in context_blob for kw in ("payment", "bank", "fintech", "merchant")):
            return {
                "template_distribution": {
                    "tech_early_adopter": 0.3,
                    "mainstream_user": 0.5,
                    "accessibility_focused": 0.2,
                },
                "size": 30,
            }

        return {
            "template_distribution": {
                "tech_early_adopter": 0.5,
                "mainstream_user": 0.5,
            },
            "size": 20,
        }


__all__ = [
    "DEFAULT_SCENARIOS_DIR",
    "MAX_RESULT_BYTES",
    "Scenario",
    "ScenarioNotFoundError",
    "ScenarioRunner",
    "ScenarioSimulationResult",
]
