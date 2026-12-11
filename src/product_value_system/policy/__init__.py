"""
Cedar policy engine integration and entity definitions.
"""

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
