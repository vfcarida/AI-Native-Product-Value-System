"""
Synthetic customer simulation module powered by Microsoft TinyTroupe (EVO-009 & W6-01).
"""

from product_value_system.simulation.persona_factory import PersonaFactory
from product_value_system.simulation.persona_manager import (
    DEFAULT_PERSONAS_DIR,
    MAX_PERSONA_FILE_BYTES,
    Persona,
    PersonaManager,
    PersonaNotFoundError,
    PersonaValidationError,
)
from product_value_system.simulation.population_generator import (
    DemographicSegment,
    PopulationGenerator,
    PopulationSpec,
)
from product_value_system.simulation.realism_evaluator import (
    RealismEvaluator,
    RealismScore,
)
from product_value_system.simulation.scenario_runner import (
    DEFAULT_SCENARIOS_DIR,
    MAX_RESULT_BYTES,
    Scenario,
    ScenarioNotFoundError,
    ScenarioRunner,
    ScenarioSimulationResult,
)
from product_value_system.simulation.simulation_validator import (
    SimulationValidator,
    StatisticalTestResult,
    ValidationReport,
)
from product_value_system.simulation.tinytroupe_adapter import (
    TINYTROUPE_AVAILABLE,
    LocalTinyPerson,
    LocalTinyWorld,
    PersonaDefinition,
    SimulationResult,
    TinyTroupeAdapter,
)
from product_value_system.simulation.tinytroupe_integration import (
    SimulatedPersonaAgent,
    TinyTroupeIntegration,
    TinyTroupeUnavailableError,
    get_tinytroupe_version,
)

__all__ = [
    "DEFAULT_PERSONAS_DIR",
    "DEFAULT_SCENARIOS_DIR",
    "MAX_PERSONA_FILE_BYTES",
    "MAX_RESULT_BYTES",
    "TINYTROUPE_AVAILABLE",
    "DemographicSegment",
    "LocalTinyPerson",
    "LocalTinyWorld",
    "Persona",
    "PersonaDefinition",
    "PersonaFactory",
    "PersonaManager",
    "PersonaNotFoundError",
    "PersonaValidationError",
    "PopulationGenerator",
    "PopulationSpec",
    "RealismEvaluator",
    "RealismScore",
    "Scenario",
    "ScenarioNotFoundError",
    "ScenarioRunner",
    "ScenarioSimulationResult",
    "SimulatedPersonaAgent",
    "SimulationResult",
    "SimulationValidator",
    "StatisticalTestResult",
    "TinyTroupeAdapter",
    "TinyTroupeIntegration",
    "TinyTroupeUnavailableError",
    "ValidationReport",
    "get_tinytroupe_version",
]
