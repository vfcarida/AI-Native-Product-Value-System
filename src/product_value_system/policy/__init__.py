"""
Cedar policy engine integration and entity definitions.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from product_value_system._lazy import resolve_lazy_export

if TYPE_CHECKING:
    from product_value_system.policy.cedar_parser import (
        AuthorizationRequest,
        CedarPolicyEvaluator,
        EntityRef,
        ParsedCondition,
        ParsedPolicy,
        extract_policy_version,
        parse_cedar_policies,
    )
    from product_value_system.policy.engine import (
        AuthorizationDecision,
        Decision,
        PolicyEngine,
    )
    from product_value_system.policy.entities import (
        Agent,
        AgentRole,
        AuthorizationContext,
        Classification,
        RiskLevel,
        Tool,
        TrustLevel,
    )
    from product_value_system.policy.policy_coverage_analyzer import (
        ConditionCoverage,
        CoverageReport,
        PolicyCoverageAnalyzer,
    )
    from product_value_system.policy.policy_test_generator import (
        CedarSchema,
        PolicyTestGenerator,
        append_edge_cases_to_golden,
    )
    from product_value_system.policy.policy_version_manager import (
        PolicyChangeReport,
        PolicyVersionManager,
        VersionChange,
        compute_next_version,
        observed_bump,
        parse_semver,
    )

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "Agent": ("product_value_system.policy.entities", "Agent"),
    "AgentRole": ("product_value_system.policy.entities", "AgentRole"),
    "AuthorizationContext": ("product_value_system.policy.entities", "AuthorizationContext"),
    "AuthorizationDecision": ("product_value_system.policy.engine", "AuthorizationDecision"),
    "AuthorizationRequest": ("product_value_system.policy.cedar_parser", "AuthorizationRequest"),
    "CedarPolicyEvaluator": ("product_value_system.policy.cedar_parser", "CedarPolicyEvaluator"),
    "CedarSchema": ("product_value_system.policy.policy_test_generator", "CedarSchema"),
    "Classification": ("product_value_system.policy.entities", "Classification"),
    "ConditionCoverage": (
        "product_value_system.policy.policy_coverage_analyzer",
        "ConditionCoverage",
    ),
    "CoverageReport": ("product_value_system.policy.policy_coverage_analyzer", "CoverageReport"),
    "Decision": ("product_value_system.policy.engine", "Decision"),
    "EntityRef": ("product_value_system.policy.cedar_parser", "EntityRef"),
    "ParsedCondition": ("product_value_system.policy.cedar_parser", "ParsedCondition"),
    "ParsedPolicy": ("product_value_system.policy.cedar_parser", "ParsedPolicy"),
    "PolicyChangeReport": (
        "product_value_system.policy.policy_version_manager",
        "PolicyChangeReport",
    ),
    "PolicyCoverageAnalyzer": (
        "product_value_system.policy.policy_coverage_analyzer",
        "PolicyCoverageAnalyzer",
    ),
    "PolicyEngine": ("product_value_system.policy.engine", "PolicyEngine"),
    "PolicyTestGenerator": (
        "product_value_system.policy.policy_test_generator",
        "PolicyTestGenerator",
    ),
    "PolicyVersionManager": (
        "product_value_system.policy.policy_version_manager",
        "PolicyVersionManager",
    ),
    "RiskLevel": ("product_value_system.policy.entities", "RiskLevel"),
    "Tool": ("product_value_system.policy.entities", "Tool"),
    "TrustLevel": ("product_value_system.policy.entities", "TrustLevel"),
    "VersionChange": ("product_value_system.policy.policy_version_manager", "VersionChange"),
    "append_edge_cases_to_golden": (
        "product_value_system.policy.policy_test_generator",
        "append_edge_cases_to_golden",
    ),
    "compute_next_version": (
        "product_value_system.policy.policy_version_manager",
        "compute_next_version",
    ),
    "extract_policy_version": (
        "product_value_system.policy.cedar_parser",
        "extract_policy_version",
    ),
    "observed_bump": ("product_value_system.policy.policy_version_manager", "observed_bump"),
    "parse_cedar_policies": (
        "product_value_system.policy.cedar_parser",
        "parse_cedar_policies",
    ),
    "parse_semver": ("product_value_system.policy.policy_version_manager", "parse_semver"),
}

__all__ = [
    "Agent",
    "AgentRole",
    "AuthorizationContext",
    "AuthorizationDecision",
    "AuthorizationRequest",
    "CedarPolicyEvaluator",
    "CedarSchema",
    "Classification",
    "ConditionCoverage",
    "CoverageReport",
    "Decision",
    "EntityRef",
    "ParsedCondition",
    "ParsedPolicy",
    "PolicyChangeReport",
    "PolicyCoverageAnalyzer",
    "PolicyEngine",
    "PolicyTestGenerator",
    "PolicyVersionManager",
    "RiskLevel",
    "Tool",
    "TrustLevel",
    "VersionChange",
    "append_edge_cases_to_golden",
    "compute_next_version",
    "extract_policy_version",
    "observed_bump",
    "parse_cedar_policies",
    "parse_semver",
]


def __getattr__(name: str) -> Any:
    """Lazily resolve policy exports without importing dev-only ``hypothesis``."""
    return resolve_lazy_export(__name__, name, _LAZY_EXPORTS, globals())


def __dir__() -> list[str]:
    """Return sorted public attribute names for introspection and tab completion."""
    return sorted(set(globals()) | set(__all__))
