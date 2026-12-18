"""
Brownfield codebase temporal analysis & Strangler Fig modernization package (EVO-030, EVO-031):
git history extraction, hotspot detection, temporal coupling, code age, ownership,
module boundary analysis, Anti-Corruption Layer generation, traffic routing, and planning.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from product_value_system._lazy import resolve_lazy_export

if TYPE_CHECKING:
    from product_value_system.brownfield.acl_generator import ACLGenerator, APIFunctionSpec
    from product_value_system.brownfield.age_analyzer import AgeAnalyzer, FileAge
    from product_value_system.brownfield.boundary_analyzer import (
        BoundaryAnalyzer,
        Module,
        normalize_priority_weights,
    )
    from product_value_system.brownfield.coupling_analyzer import Coupling, CouplingAnalyzer
    from product_value_system.brownfield.git_analyzer import (
        GitAnalyzer,
        GitInsights,
        load_brownfield_config,
    )
    from product_value_system.brownfield.hotspot_detector import Hotspot, HotspotDetector
    from product_value_system.brownfield.models import CommitChange, anonymize_author
    from product_value_system.brownfield.ownership_analyzer import Ownership, OwnershipAnalyzer
    from product_value_system.brownfield.routing_strategy import (
        RolloutStage,
        RoutingStrategyPlanner,
        RoutingStrategyType,
        TrafficRoutingPlan,
        should_route_to_modern,
    )
    from product_value_system.brownfield.strangler_planner import (
        ReplacementStep,
        StranglerPlan,
        StranglerPlanner,
        load_strangler_config,
    )

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "ACLGenerator": ("product_value_system.brownfield.acl_generator", "ACLGenerator"),
    "APIFunctionSpec": ("product_value_system.brownfield.acl_generator", "APIFunctionSpec"),
    "AgeAnalyzer": ("product_value_system.brownfield.age_analyzer", "AgeAnalyzer"),
    "BoundaryAnalyzer": ("product_value_system.brownfield.boundary_analyzer", "BoundaryAnalyzer"),
    "CommitChange": ("product_value_system.brownfield.models", "CommitChange"),
    "Coupling": ("product_value_system.brownfield.coupling_analyzer", "Coupling"),
    "CouplingAnalyzer": ("product_value_system.brownfield.coupling_analyzer", "CouplingAnalyzer"),
    "FileAge": ("product_value_system.brownfield.age_analyzer", "FileAge"),
    "GitAnalyzer": ("product_value_system.brownfield.git_analyzer", "GitAnalyzer"),
    "GitInsights": ("product_value_system.brownfield.git_analyzer", "GitInsights"),
    "Hotspot": ("product_value_system.brownfield.hotspot_detector", "Hotspot"),
    "HotspotDetector": ("product_value_system.brownfield.hotspot_detector", "HotspotDetector"),
    "Module": ("product_value_system.brownfield.boundary_analyzer", "Module"),
    "Ownership": ("product_value_system.brownfield.ownership_analyzer", "Ownership"),
    "OwnershipAnalyzer": (
        "product_value_system.brownfield.ownership_analyzer",
        "OwnershipAnalyzer",
    ),
    "ReplacementStep": ("product_value_system.brownfield.strangler_planner", "ReplacementStep"),
    "RolloutStage": ("product_value_system.brownfield.routing_strategy", "RolloutStage"),
    "RoutingStrategyPlanner": (
        "product_value_system.brownfield.routing_strategy",
        "RoutingStrategyPlanner",
    ),
    "RoutingStrategyType": (
        "product_value_system.brownfield.routing_strategy",
        "RoutingStrategyType",
    ),
    "StranglerPlan": ("product_value_system.brownfield.strangler_planner", "StranglerPlan"),
    "StranglerPlanner": (
        "product_value_system.brownfield.strangler_planner",
        "StranglerPlanner",
    ),
    "TrafficRoutingPlan": (
        "product_value_system.brownfield.routing_strategy",
        "TrafficRoutingPlan",
    ),
    "anonymize_author": ("product_value_system.brownfield.models", "anonymize_author"),
    "load_brownfield_config": (
        "product_value_system.brownfield.git_analyzer",
        "load_brownfield_config",
    ),
    "load_strangler_config": (
        "product_value_system.brownfield.strangler_planner",
        "load_strangler_config",
    ),
    "normalize_priority_weights": (
        "product_value_system.brownfield.boundary_analyzer",
        "normalize_priority_weights",
    ),
    "should_route_to_modern": (
        "product_value_system.brownfield.routing_strategy",
        "should_route_to_modern",
    ),
}

__all__ = [
    "ACLGenerator",
    "APIFunctionSpec",
    "AgeAnalyzer",
    "BoundaryAnalyzer",
    "CommitChange",
    "Coupling",
    "CouplingAnalyzer",
    "FileAge",
    "GitAnalyzer",
    "GitInsights",
    "Hotspot",
    "HotspotDetector",
    "Module",
    "Ownership",
    "OwnershipAnalyzer",
    "ReplacementStep",
    "RolloutStage",
    "RoutingStrategyPlanner",
    "RoutingStrategyType",
    "StranglerPlan",
    "StranglerPlanner",
    "TrafficRoutingPlan",
    "anonymize_author",
    "load_brownfield_config",
    "load_strangler_config",
    "normalize_priority_weights",
    "should_route_to_modern",
]


def __getattr__(name: str) -> Any:
    """Lazily resolve brownfield exports without importing optional ``jinja2``/``git``."""
    return resolve_lazy_export(__name__, name, _LAZY_EXPORTS, globals())


def __dir__() -> list[str]:
    """Return sorted public attribute names for introspection and tab completion."""
    return sorted(set(globals()) | set(__all__))
