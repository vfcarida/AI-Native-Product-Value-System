"""
Complexity-aware LLM Model Routing module (EVO-026 + W6-04 Advanced Model Routing).

Preserves all EVO-026 routing exports (``ModelRouter``, ``RoutingDecision``,
``ComplexityClassifier``, ``ContextualBanditRouter``, ``FallbackHandler``) while
exposing the W6-04 Advanced Model Routing Framework:
- ``TaskComplexityAnalyzer`` & ``ComplexityTier``
- ``QualityPredictor`` & ``QualityPrediction``
- ``CostOptimizer`` & ``ParetoModel``
- ``ThompsonSamplingRouter``, ``BanditContext``, ``BanditState``
- ``ModelRegistry`` & ``ModelMetadata``
- ``AdvancedRouter``, ``AdvancedRoutingDecision``, ``RoutingStrategy``, ``RoutingOutcome``
"""

from product_value_system.routing.advanced_router import AdvancedRouter
from product_value_system.routing.bandit_router import (
    ArmStats,
    BanditSelection,
    ContextualBanditRouter,
    ThompsonSamplingRouter,
)
from product_value_system.routing.complexity_analyzer import TaskComplexityAnalyzer
from product_value_system.routing.complexity_classifier import (
    ComplexityClassifier,
    ComplexityLevel,
    ComplexityScore,
)
from product_value_system.routing.config_loader import (
    is_advanced_routing_enabled,
    load_routing_bundle,
)
from product_value_system.routing.cost_optimizer import CostOptimizer
from product_value_system.routing.fallback_handler import (
    AdapterFactory,
    FallbackHandler,
    QualityCheckFailedError,
)
from product_value_system.routing.model_registry import ModelRegistry, default_model_catalog
from product_value_system.routing.model_router import (
    ModelRouter,
    RoutingDecision,
)
from product_value_system.routing.quality_predictor import QualityPredictor
from product_value_system.routing.quality_validator import (
    QualityValidationResult,
    QualityValidator,
)
from product_value_system.routing.routing_policy import (
    DEFAULT_ROUTING_CONFIG,
    ModelSpec,
    RoutingPolicy,
)
from product_value_system.routing.types import (
    AdvancedRoutingDecision,
    BanditContext,
    BanditState,
    ComplexityAnalysis,
    ComplexityTier,
    CostEstimate,
    ModelMetadata,
    NoEligibleModelError,
    ParetoModel,
    QualityPrediction,
    RoutingConfigError,
    RoutingOutcome,
    RoutingStrategy,
)

__all__ = [
    # EVO-026 exports (backward compatible)
    "AdapterFactory",
    "ArmStats",
    "BanditSelection",
    "ComplexityClassifier",
    "ComplexityLevel",
    "ComplexityScore",
    "ContextualBanditRouter",
    "DEFAULT_ROUTING_CONFIG",
    "FallbackHandler",
    "ModelRouter",
    "ModelSpec",
    "QualityCheckFailedError",
    "QualityValidationResult",
    "QualityValidator",
    "RoutingDecision",
    "RoutingPolicy",
    # W6-04 Advanced Model Routing exports
    "AdvancedRouter",
    "AdvancedRoutingDecision",
    "BanditContext",
    "BanditState",
    "ComplexityAnalysis",
    "ComplexityTier",
    "CostEstimate",
    "CostOptimizer",
    "ModelMetadata",
    "ModelRegistry",
    "NoEligibleModelError",
    "ParetoModel",
    "QualityPrediction",
    "QualityPredictor",
    "RoutingConfigError",
    "RoutingOutcome",
    "RoutingStrategy",
    "TaskComplexityAnalyzer",
    "ThompsonSamplingRouter",
    "default_model_catalog",
    "is_advanced_routing_enabled",
    "load_routing_bundle",
]
