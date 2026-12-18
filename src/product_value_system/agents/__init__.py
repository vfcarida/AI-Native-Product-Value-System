"""
Agent protocol, base agent implementation, configuration loader, registry, and specialized agents.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from product_value_system._lazy import resolve_lazy_export

if TYPE_CHECKING:
    from product_value_system.agents.agent import Agent, AgentResult
    from product_value_system.agents.architecture_review_agent import ArchitectureReviewAgent
    from product_value_system.agents.base_agent import BaseAgent
    from product_value_system.agents.base_review_agent import BaseReviewAgent
    from product_value_system.agents.brownfield_agent import (
        BrownfieldAgent,
        FileComplexity,
        ModernizationPriority,
        ModernizationReport,
        StaticComplexityAnalyzer,
        merge_insights,
    )
    from product_value_system.agents.build_agent import BuildAgent
    from product_value_system.agents.config_loader import AgentConfig
    from product_value_system.agents.discovery_agent import DiscoveryAgent
    from product_value_system.agents.experiment_design_agent import ExperimentDesignAgent
    from product_value_system.agents.maintainability_review_agent import (
        MaintainabilityReviewAgent,
    )
    from product_value_system.agents.performance_review_agent import PerformanceReviewAgent
    from product_value_system.agents.registry import AgentRegistry
    from product_value_system.agents.security_review_agent import SecurityReviewAgent
    from product_value_system.agents.specification_agent import SpecificationAgent
    from product_value_system.agents.validation_agent import ValidationAgent

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "Agent": ("product_value_system.agents.agent", "Agent"),
    "AgentConfig": ("product_value_system.agents.config_loader", "AgentConfig"),
    "AgentRegistry": ("product_value_system.agents.registry", "AgentRegistry"),
    "AgentResult": ("product_value_system.agents.agent", "AgentResult"),
    "ArchitectureReviewAgent": (
        "product_value_system.agents.architecture_review_agent",
        "ArchitectureReviewAgent",
    ),
    "BaseAgent": ("product_value_system.agents.base_agent", "BaseAgent"),
    "BaseReviewAgent": ("product_value_system.agents.base_review_agent", "BaseReviewAgent"),
    "BrownfieldAgent": ("product_value_system.agents.brownfield_agent", "BrownfieldAgent"),
    "BuildAgent": ("product_value_system.agents.build_agent", "BuildAgent"),
    "DiscoveryAgent": ("product_value_system.agents.discovery_agent", "DiscoveryAgent"),
    "ExperimentDesignAgent": (
        "product_value_system.agents.experiment_design_agent",
        "ExperimentDesignAgent",
    ),
    "FileComplexity": ("product_value_system.agents.brownfield_agent", "FileComplexity"),
    "MaintainabilityReviewAgent": (
        "product_value_system.agents.maintainability_review_agent",
        "MaintainabilityReviewAgent",
    ),
    "ModernizationPriority": (
        "product_value_system.agents.brownfield_agent",
        "ModernizationPriority",
    ),
    "ModernizationReport": (
        "product_value_system.agents.brownfield_agent",
        "ModernizationReport",
    ),
    "PerformanceReviewAgent": (
        "product_value_system.agents.performance_review_agent",
        "PerformanceReviewAgent",
    ),
    "SecurityReviewAgent": (
        "product_value_system.agents.security_review_agent",
        "SecurityReviewAgent",
    ),
    "SpecificationAgent": (
        "product_value_system.agents.specification_agent",
        "SpecificationAgent",
    ),
    "StaticComplexityAnalyzer": (
        "product_value_system.agents.brownfield_agent",
        "StaticComplexityAnalyzer",
    ),
    "ValidationAgent": ("product_value_system.agents.validation_agent", "ValidationAgent"),
    "merge_insights": ("product_value_system.agents.brownfield_agent", "merge_insights"),
}

__all__ = [
    "Agent",
    "AgentConfig",
    "AgentRegistry",
    "AgentResult",
    "ArchitectureReviewAgent",
    "BaseAgent",
    "BaseReviewAgent",
    "BrownfieldAgent",
    "BuildAgent",
    "DiscoveryAgent",
    "ExperimentDesignAgent",
    "FileComplexity",
    "MaintainabilityReviewAgent",
    "ModernizationPriority",
    "ModernizationReport",
    "PerformanceReviewAgent",
    "SecurityReviewAgent",
    "SpecificationAgent",
    "StaticComplexityAnalyzer",
    "ValidationAgent",
    "merge_insights",
]


def __getattr__(name: str) -> Any:
    """Lazily resolve agent classes without eagerly pulling ``pandas``/``scipy``."""
    return resolve_lazy_export(__name__, name, _LAZY_EXPORTS, globals())


def __dir__() -> list[str]:
    """Return sorted public attribute names for introspection and tab completion."""
    return sorted(set(globals()) | set(__all__))
