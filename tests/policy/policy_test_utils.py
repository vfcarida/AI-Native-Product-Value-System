"""Fluent builders, mock contexts, factories, and assertions for Cedar policy tests (W5-03)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from product_value_system.policy import (
    AuthorizationRequest,
    CedarPolicyEvaluator,
    CoverageReport,
    Decision,
    EntityRef,
    PolicyCoverageAnalyzer,
    PolicyEngine,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
POLICIES_DIR = REPO_ROOT / "policies"
DEFAULT_POLICY_FILE = POLICIES_DIR / "agent_authorization.cedar"
DEFAULT_SCHEMA_FILE = POLICIES_DIR / "schema.cedarschema"
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
GOLDEN_DATASET_PATH = FIXTURES_DIR / "golden_authorization_decisions.jsonl"


def create_agent_principal(
    role: str,
    *,
    principal_id: str | None = None,
    trust_level: str = "medium",
    cost_budget: float = 100.0,
    extra_attributes: dict[str, Any] | None = None,
) -> EntityRef:
    """Create a synthetic ``ProductValueSystem::Agent`` principal entity."""
    attrs: dict[str, Any] = {
        "role": role,
        "trustLevel": trust_level,
        "costBudget": cost_budget,
        **dict(extra_attributes or {}),
    }
    return EntityRef(
        type="ProductValueSystem::Agent",
        id=principal_id or f"{role}-agent-01",
        attributes=attrs,
        parents=(role,),
    )


def create_admin_principal(
    *,
    principal_id: str = "admin-agent-01",
    cost_budget: float = 1000.0,
) -> EntityRef:
    """Create a high-trust administrative test principal."""
    return create_agent_principal(
        "admin",
        principal_id=principal_id,
        trust_level="high",
        cost_budget=cost_budget,
        extra_attributes={"privilege_level": 100},
    )


def create_analyst_principal(
    *,
    team: str = "team-discovery",
    principal_id: str = "analyst-agent-01",
    trust_level: str = "medium",
    cost_budget: float = 100.0,
) -> EntityRef:
    """Create a synthetic analyst principal scoped to ``team``."""
    return EntityRef(
        type="ProductValueSystem::Agent",
        id=principal_id,
        attributes={
            "role": "analyst",
            "team": team,
            "trustLevel": trust_level,
            "costBudget": cost_budget,
            "privilege_level": 20,
        },
        parents=(team,),
    )


def create_anonymous_principal(principal_id: str = "anonymous-00") -> EntityRef:
    """Create an unprivileged anonymous principal for negative security testing."""
    return create_agent_principal(
        "anonymous",
        principal_id=principal_id,
        trust_level="low",
        cost_budget=1.0,
        extra_attributes={"privilege_level": 0},
    )


def create_product_resource(
    resource_id: str = "discovery-001",
    *,
    domain: str = "discovery-domain",
    resource_type: str = "ProductValueSystem::Tool",
    tags: list[str] | None = None,
    required_privilege: int = 10,
) -> EntityRef:
    """Create a synthetic tool or product resource entity."""
    return EntityRef(
        type=resource_type,
        id=resource_id,
        attributes={
            "domain": domain,
            "tags": list(tags or ()),
            "required_privilege": required_privilege,
        },
        parents=(domain,),
    )


def MockSandboxContext(**overrides: Any) -> dict[str, Any]:  # noqa: N802
    """Build a baseline low-cost sandbox authorization context."""
    base: dict[str, Any] = {
        "environment": "sandbox",
        "has_human_approval": False,
        "cost_so_far": 1.0,
        "iteration_count": 0,
        "stage": "discovery",
    }
    base.update(overrides)
    return base


def MockProductionContext(**overrides: Any) -> dict[str, Any]:  # noqa: N802
    """Build a baseline production authorization context."""
    base: dict[str, Any] = {
        "environment": "production",
        "has_human_approval": False,
        "cost_so_far": 1.0,
        "iteration_count": 0,
        "stage": "release",
    }
    base.update(overrides)
    return base


def MockTestContext(**overrides: Any) -> dict[str, Any]:  # noqa: N802
    """Build a deterministic staging/test authorization context."""
    base: dict[str, Any] = {
        "environment": "staging",
        "has_human_approval": False,
        "cost_so_far": 0.5,
        "iteration_count": 1,
        "stage": "review",
    }
    base.update(overrides)
    return base


class AuthorizationRequestBuilder:
    """Fluent builder producing immutable :class:`AuthorizationRequest` objects."""

    def __init__(self) -> None:
        self._principal = create_agent_principal("discovery")
        self._action = "read"
        self._resource = EntityRef(type="ProductValueSystem::Tool", id="knowledge_base")
        self._context = MockSandboxContext()

    def with_principal(self, principal: EntityRef) -> AuthorizationRequestBuilder:
        self._principal = principal
        return self

    def with_role(
        self,
        role: str,
        *,
        trust_level: str = "medium",
        cost_budget: float = 100.0,
    ) -> AuthorizationRequestBuilder:
        self._principal = create_agent_principal(
            role, trust_level=trust_level, cost_budget=cost_budget
        )
        return self

    def with_action(self, action: str) -> AuthorizationRequestBuilder:
        self._action = action
        return self

    def with_resource(
        self,
        resource_id: str,
        *,
        resource_type: str | None = None,
        attributes: dict[str, Any] | None = None,
    ) -> AuthorizationRequestBuilder:
        inferred = (
            "ProductValueSystem::Environment"
            if resource_id in {"production", "staging"}
            else "ProductValueSystem::Tool"
        )
        self._resource = EntityRef(
            type=resource_type or inferred,
            id=resource_id,
            attributes=dict(attributes or {}),
        )
        return self

    def with_context(self, **kwargs: Any) -> AuthorizationRequestBuilder:
        self._context = {**self._context, **kwargs}
        return self

    def build(self) -> AuthorizationRequest:
        return AuthorizationRequest(
            principal=self._principal,
            action=self._action,
            resource=self._resource,
            context=dict(self._context),
        )


def load_policy_text(path: Path | str = DEFAULT_POLICY_FILE) -> str:
    """Read raw Cedar policy source text from ``path``."""
    return Path(path).read_text(encoding="utf-8")


def load_golden_dataset(path: Path | str = GOLDEN_DATASET_PATH) -> list[dict[str, Any]]:
    """Load all JSONL entries from the golden authorization dataset."""
    return [
        json.loads(line)
        for line in Path(path).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _resolve_decision(
    request: AuthorizationRequest,
    policy: CedarPolicyEvaluator | PolicyEngine | str,
) -> Decision:
    if isinstance(policy, str):
        return CedarPolicyEvaluator(policy).is_authorized(request).decision
    return policy.is_authorized(request).decision


def assert_allowed(
    request: AuthorizationRequest,
    policy: CedarPolicyEvaluator | PolicyEngine | str,
) -> None:
    """Assert that ``request`` evaluates to ``Decision.ALLOW``."""
    actual = _resolve_decision(request, policy)
    assert actual == Decision.ALLOW, f"Expected ALLOW for {request.to_dict()}, got {actual.value}"


def assert_denied(
    request: AuthorizationRequest,
    policy: CedarPolicyEvaluator | PolicyEngine | str,
) -> None:
    """Assert that ``request`` evaluates to ``Decision.DENY``."""
    actual = _resolve_decision(request, policy)
    assert actual == Decision.DENY, f"Expected DENY for {request.to_dict()}, got {actual.value}"


def assert_coverage(
    target: PolicyCoverageAnalyzer | CoverageReport,
    min_percent: float = 100.0,
) -> None:
    """Assert that dual-outcome Cedar condition coverage meets ``min_percent``."""
    report = target if isinstance(target, CoverageReport) else target.build_report()
    assert report.coverage_percent >= min_percent, (
        f"Policy coverage {report.coverage_percent:.2f}% < {min_percent:.2f}%. "
        f"Untested: {report.untested_conditions}"
    )
