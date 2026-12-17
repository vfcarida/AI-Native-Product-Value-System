"""Core types, enums, and dataclasses for W6-04 Advanced Model Routing Framework."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Any


class RoutingConfigError(ValueError):
    """Raised when routing YAML configuration fails schema or constraint validation."""


class NoEligibleModelError(RuntimeError):
    """Raised when no enabled model satisfies quality, cost, or latency constraints."""


class ComplexityTier(Enum):
    """Task complexity tier mapped to 0-100 complexity scores."""

    SIMPLE = "simple"  # 0-33
    MEDIUM = "medium"  # 34-66
    COMPLEX = "complex"  # 67-100


class RoutingStrategy(Enum):
    """Supported model routing optimization strategies."""

    COMPLEXITY_BASED = "complexity"
    COST_OPTIMIZED = "cost_optimized"
    BANDIT = "bandit"
    CASCADE = "cascade"
    PARETO_OPTIMAL = "pareto"


@dataclass
class ComplexityAnalysis:
    """Result of heuristic or LLM-assisted task complexity analysis."""

    score: float  # 0-100
    tier: ComplexityTier
    features: dict[str, float]
    domain: str
    confidence: float  # 0-1

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``ComplexityAnalysis`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "score": round(self.score, 3),
            "tier": self.tier.value,
            "features": {k: round(v, 4) for k, v in self.features.items()},
            "domain": self.domain,
            "confidence": round(self.confidence, 4),
        }


@dataclass
class QualityPrediction:
    """Predicted output quality and confidence interval for a model/task pair."""

    model: str
    predicted_quality: float  # 0-1
    confidence_interval: tuple[float, float]
    sample_size: int
    meets_threshold: bool

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``QualityPrediction`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "model": self.model,
            "predicted_quality": round(self.predicted_quality, 4),
            "confidence_interval": [
                round(self.confidence_interval[0], 4),
                round(self.confidence_interval[1], 4),
            ],
            "sample_size": self.sample_size,
            "meets_threshold": self.meets_threshold,
        }


@dataclass
class CostEstimate:
    """Estimated USD cost and token usage for executing a prompt on a model."""

    model: str
    estimated_cost: float
    estimated_tokens: int
    cost_per_1k_tokens: float

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``CostEstimate`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "model": self.model,
            "estimated_cost": round(self.estimated_cost, 6),
            "estimated_tokens": self.estimated_tokens,
            "cost_per_1k_tokens": round(self.cost_per_1k_tokens, 6),
        }


@dataclass
class ParetoModel:
    """Candidate model evaluated across quality, cost, and latency objectives."""

    model: str
    quality: float
    cost: float
    latency: float
    is_dominated: bool

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``ParetoModel`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "model": self.model,
            "quality": round(self.quality, 4),
            "cost": round(self.cost, 6),
            "latency": round(self.latency, 2),
            "is_dominated": self.is_dominated,
        }


@dataclass(frozen=True)
class BanditContext:
    """Contextual feature tuple partitioning Thompson Sampling bandit posteriors."""

    complexity_tier: ComplexityTier
    domain: str
    hour_of_day: int  # 0-23

    def __post_init__(self) -> None:
        if not (0 <= self.hour_of_day <= 23):
            raise ValueError(f"hour_of_day must be in [0, 23], got {self.hour_of_day}")

    def bucket_key(self, *, include_hour: bool = False) -> str:
        """Execute bucket key for ``BanditContext``.

        Args:
            include_hour: Input value for include hour.

        Returns:
            str: Computed result of ``bucket_key``.
        """
        norm_domain = (self.domain or "general").strip().lower() or "general"
        if include_hour:
            return f"{self.complexity_tier.value}:{norm_domain}:h{self.hour_of_day:02d}"
        return f"{self.complexity_tier.value}:{norm_domain}"


@dataclass
class BanditState:
    """Beta-Bernoulli conjugate posterior state for a model within a context."""

    model: str
    alpha: float
    beta: float
    sample_count: int
    success_rate: float

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``BanditState`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "model": self.model,
            "alpha": round(self.alpha, 4),
            "beta": round(self.beta, 4),
            "sample_count": self.sample_count,
            "success_rate": round(self.success_rate, 4),
        }


@dataclass
class ModelMetadata:
    """Metadata and operational capabilities for a routable LLM model."""

    name: str
    provider: str
    complexity_tier: ComplexityTier
    cost_per_1k_tokens: float
    latency_p95_ms: float
    quality_benchmarks: dict[str, float]
    enabled: bool = True
    max_tokens: int = 128_000
    supports_streaming: bool = True
    version: str = "latest"
    disabled_reason: str | None = None

    def quality_for_domain(self, domain: str) -> float:
        """Execute quality for domain for ``ModelMetadata``.

        Args:
            domain: Input value for domain.

        Returns:
            float: Computed result of ``quality_for_domain``.
        """
        key = (domain or "general").strip().lower()
        if key in self.quality_benchmarks:
            return float(self.quality_benchmarks[key])
        if self.quality_benchmarks:
            return float(sum(self.quality_benchmarks.values()) / len(self.quality_benchmarks))
        return 0.80

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``ModelMetadata`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "name": self.name,
            "provider": self.provider,
            "complexity_tier": self.complexity_tier.value,
            "cost_per_1k_tokens": self.cost_per_1k_tokens,
            "latency_p95_ms": self.latency_p95_ms,
            "quality_benchmarks": dict(self.quality_benchmarks),
            "enabled": self.enabled,
            "max_tokens": self.max_tokens,
            "supports_streaming": self.supports_streaming,
            "version": self.version,
            "disabled_reason": self.disabled_reason,
        }


@dataclass
class AdvancedRoutingDecision:
    """Complete decision record produced by ``AdvancedRouter.route()``."""

    selected_model: str
    strategy: RoutingStrategy
    complexity: ComplexityAnalysis
    quality_prediction: QualityPrediction
    cost_estimate: CostEstimate
    alternatives: list[str]
    rationale: str
    routing_latency_ms: float
    fallback_used: bool = False
    ab_variant: str = "control"
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``AdvancedRoutingDecision`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "selected_model": self.selected_model,
            "strategy": self.strategy.value,
            "complexity": self.complexity.to_dict(),
            "quality_prediction": self.quality_prediction.to_dict(),
            "cost_estimate": self.cost_estimate.to_dict(),
            "alternatives": list(self.alternatives),
            "rationale": self.rationale,
            "routing_latency_ms": round(self.routing_latency_ms, 4),
            "fallback_used": self.fallback_used,
            "ab_variant": self.ab_variant,
            "timestamp": self.timestamp.isoformat(),
        }


# Spec-aligned alias inside W6-04 modules (routing/__init__.py retains EVO-026 RoutingDecision)
RoutingDecision = AdvancedRoutingDecision


@dataclass
class RoutingOutcome:
    """Observed production outcome fed back into online learning and metrics."""

    decision: AdvancedRoutingDecision
    actual_cost: float
    actual_latency_ms: float
    success: bool
    quality_score: float | None = None
    fallback_used: bool = False
    error_type: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``RoutingOutcome`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "selected_model": self.decision.selected_model,
            "strategy": self.decision.strategy.value,
            "actual_cost": round(self.actual_cost, 6),
            "actual_latency_ms": round(self.actual_latency_ms, 2),
            "success": self.success,
            "quality_score": (
                round(self.quality_score, 4) if self.quality_score is not None else None
            ),
            "fallback_used": self.fallback_used,
            "error_type": self.error_type,
        }


__all__ = [
    "AdvancedRoutingDecision",
    "BanditContext",
    "BanditState",
    "ComplexityAnalysis",
    "ComplexityTier",
    "CostEstimate",
    "ModelMetadata",
    "NoEligibleModelError",
    "ParetoModel",
    "QualityPrediction",
    "RoutingConfigError",
    "RoutingDecision",
    "RoutingOutcome",
    "RoutingStrategy",
]
