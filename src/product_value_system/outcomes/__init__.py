"""
Post-Launch Outcome Measurement, Causal Attribution & Learning Loop System (W7-03 / CAP-003).

Uses PEP 562 lazy exports so importing ``UnifiedOutcomeHub`` or ``outcomes``
does not eagerly pull optional scientific extras (``pandas``, ``numpy``, ``scipy``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from product_value_system._lazy import resolve_lazy_export

if TYPE_CHECKING:
    from product_value_system.outcomes.attribution_model import (
        AttributionMethod,
        AttributionResult,
        CausalAttributionModel,
    )
    from product_value_system.outcomes.learning_loop import (
        ConfigurationUpdate,
        LearningLoopFeedback,
        LearningLoopSystem,
        ParameterProfile,
    )
    from product_value_system.outcomes.outcome_definitions import (
        OUTCOME_DEFINITIONS,
        OutcomeDefinition,
        OutcomeDirection,
        OutcomeTaxonomy,
        OutcomeType,
        get_outcome_definition,
    )
    from product_value_system.outcomes.outcome_tracker import (
        OutcomeCheckpoint,
        OutcomeMeasurementRecord,
        OutcomeTrackerService,
        TrackedRecommendation,
    )
    from product_value_system.outcomes.unified import UnifiedOutcomeHub

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "OUTCOME_DEFINITIONS": (
        "product_value_system.outcomes.outcome_definitions",
        "OUTCOME_DEFINITIONS",
    ),
    "AttributionMethod": (
        "product_value_system.outcomes.attribution_model",
        "AttributionMethod",
    ),
    "AttributionResult": (
        "product_value_system.outcomes.attribution_model",
        "AttributionResult",
    ),
    "CausalAttributionModel": (
        "product_value_system.outcomes.attribution_model",
        "CausalAttributionModel",
    ),
    "ConfigurationUpdate": (
        "product_value_system.outcomes.learning_loop",
        "ConfigurationUpdate",
    ),
    "LearningLoopFeedback": (
        "product_value_system.outcomes.learning_loop",
        "LearningLoopFeedback",
    ),
    "LearningLoopSystem": (
        "product_value_system.outcomes.learning_loop",
        "LearningLoopSystem",
    ),
    "OutcomeCheckpoint": (
        "product_value_system.outcomes.outcome_tracker",
        "OutcomeCheckpoint",
    ),
    "OutcomeDefinition": (
        "product_value_system.outcomes.outcome_definitions",
        "OutcomeDefinition",
    ),
    "OutcomeDirection": (
        "product_value_system.outcomes.outcome_definitions",
        "OutcomeDirection",
    ),
    "OutcomeMeasurementRecord": (
        "product_value_system.outcomes.outcome_tracker",
        "OutcomeMeasurementRecord",
    ),
    "OutcomeTaxonomy": (
        "product_value_system.outcomes.outcome_definitions",
        "OutcomeTaxonomy",
    ),
    "OutcomeTrackerService": (
        "product_value_system.outcomes.outcome_tracker",
        "OutcomeTrackerService",
    ),
    "OutcomeType": (
        "product_value_system.outcomes.outcome_definitions",
        "OutcomeType",
    ),
    "ParameterProfile": (
        "product_value_system.outcomes.learning_loop",
        "ParameterProfile",
    ),
    "TrackedRecommendation": (
        "product_value_system.outcomes.outcome_tracker",
        "TrackedRecommendation",
    ),
    "UnifiedOutcomeHub": (
        "product_value_system.outcomes.unified",
        "UnifiedOutcomeHub",
    ),
    "get_outcome_definition": (
        "product_value_system.outcomes.outcome_definitions",
        "get_outcome_definition",
    ),
}

__all__ = [
    "OUTCOME_DEFINITIONS",
    "AttributionMethod",
    "AttributionResult",
    "CausalAttributionModel",
    "ConfigurationUpdate",
    "LearningLoopFeedback",
    "LearningLoopSystem",
    "OutcomeCheckpoint",
    "OutcomeDefinition",
    "OutcomeDirection",
    "OutcomeMeasurementRecord",
    "OutcomeTaxonomy",
    "OutcomeTrackerService",
    "OutcomeType",
    "ParameterProfile",
    "TrackedRecommendation",
    "UnifiedOutcomeHub",
    "get_outcome_definition",
]


def __getattr__(name: str) -> Any:
    """Resolve outcome exports lazily without loading optional scientific libraries."""
    return resolve_lazy_export(__name__, name, _LAZY_EXPORTS, globals())


def __dir__() -> list[str]:
    """Return sorted public attribute names for introspection."""
    return sorted(set(globals()) | set(__all__))
