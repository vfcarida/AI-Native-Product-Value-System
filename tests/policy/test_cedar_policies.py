"""Comprehensive unit tests for all 11 rules in policies/agent_authorization.cedar (W5-03)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

_POLICY_TEST_DIR = str(Path(__file__).resolve().parent)
if _POLICY_TEST_DIR not in sys.path:
    sys.path.insert(0, _POLICY_TEST_DIR)

from policy_test_utils import (  # noqa: E402
    DEFAULT_POLICY_FILE,
    FIXTURES_DIR,
    POLICIES_DIR,
    AuthorizationRequestBuilder,
    MockProductionContext,
    MockSandboxContext,
    MockTestContext,
    assert_allowed,
    assert_coverage,
    assert_denied,
    create_admin_principal,
    create_analyst_principal,
    create_anonymous_principal,
    create_product_resource,
    load_policy_text,
)

from product_value_system.policy import (  # noqa: E402
    AuthorizationRequest,
    CedarPolicyEvaluator,
    Decision,
    PolicyCoverageAnalyzer,
    PolicyEngine,
    extract_policy_version,
    parse_cedar_policies,
)

pytestmark = [pytest.mark.unit, pytest.mark.policy_validation]

POLICY_TEXT = load_policy_text(DEFAULT_POLICY_FILE)
EVALUATOR = CedarPolicyEvaluator(POLICY_TEXT, source_name="agent_authorization")
ENGINE = PolicyEngine(policies_dir=POLICIES_DIR, policies_file=DEFAULT_POLICY_FILE)


def _check(req: AuthorizationRequest, expected_allow: bool) -> None:
    if expected_allow:
        assert_allowed(req, EVALUATOR)
        assert_allowed(req, ENGINE)
    else:
        assert_denied(req, EVALUATOR)
        assert_denied(req, ENGINE)


# ---------------------------------------------------------------------------
# Rule 0: discovery agent query/call knowledge_base in sandbox (24 cases)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "action", ["query", "call", "read", "write", "execute", "deploy", "approve"]
)
@pytest.mark.parametrize("env", ["sandbox", "staging", "production"])
def test_discovery_kb_action_env_matrix(action: str, env: str) -> None:
    req = (
        AuthorizationRequestBuilder()
        .with_role("discovery")
        .with_action(action)
        .with_resource("knowledge_base")
        .with_context(environment=env, stage="discovery")
        .build()
    )
    _check(req, expected_allow=(action in {"query", "call"} and env == "sandbox"))


@pytest.mark.parametrize("resource_id", ["spec_editor", "sandbox", "artifact_store"])
def test_discovery_query_other_resources_deny(resource_id: str) -> None:
    req = (
        AuthorizationRequestBuilder()
        .with_role("discovery")
        .with_action("query")
        .with_resource(resource_id)
        .with_context(environment="sandbox")
        .build()
    )
    _check(req, expected_allow=False)


# ---------------------------------------------------------------------------
# Rule 1: specification agent read/write spec_editor in sandbox + stage=specification (24 cases)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("action", ["read", "write", "query", "execute"])
@pytest.mark.parametrize("env", ["sandbox", "staging"])
@pytest.mark.parametrize("stage", ["specification", "discovery", "review"])
def test_specification_editor_matrix(action: str, env: str, stage: str) -> None:
    req = (
        AuthorizationRequestBuilder()
        .with_role("specification")
        .with_action(action)
        .with_resource("spec_editor")
        .with_context(environment=env, stage=stage)
        .build()
    )
    _check(
        req,
        expected_allow=(
            action in {"read", "write"} and env == "sandbox" and stage == "specification"
        ),
    )


# ---------------------------------------------------------------------------
# Rules 2 & 3: build deploy production requires explicit human approval (24 cases)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "role",
    ["build", "discovery", "specification", "architecture_review", "security_review", "anonymous"],
)
@pytest.mark.parametrize("approval", [True, False])
@pytest.mark.parametrize("env", ["production", "sandbox"])
def test_production_deploy_role_approval_env_matrix(role: str, approval: bool, env: str) -> None:
    req = (
        AuthorizationRequestBuilder()
        .with_role(role, trust_level="high")
        .with_action("deploy")
        .with_resource("production")
        .with_context(environment=env, has_human_approval=approval, stage="release")
        .build()
    )
    _check(req, expected_allow=(role == "build" and approval is True))


# ---------------------------------------------------------------------------
# Rule 4: build execute sandbox in env=sandbox with iteration_count < 10 (22 cases)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("iteration", [-5, -1, 0, 1, 5, 8, 9, 10, 11, 25, 100])
@pytest.mark.parametrize("env", ["sandbox", "production"])
def test_build_sandbox_execute_iteration_boundary(iteration: int, env: str) -> None:
    req = (
        AuthorizationRequestBuilder()
        .with_role("build")
        .with_action("execute")
        .with_resource("sandbox")
        .with_context(environment=env, iteration_count=iteration, stage="build")
        .build()
    )
    _check(req, expected_allow=(env == "sandbox" and 0 <= iteration < 10))


# ---------------------------------------------------------------------------
# Rule 5: external_api requires high trust AND human approval (21 cases)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "role",
    [
        "discovery",
        "specification",
        "build",
        "architecture_review",
        "security_review",
        "analyst",
        "anonymous",
    ],
)
@pytest.mark.parametrize("trust", ["low", "medium", "high"])
def test_external_api_approved_trust_matrix(role: str, trust: str) -> None:
    req = (
        AuthorizationRequestBuilder()
        .with_role(role, trust_level=trust)
        .with_action("call")
        .with_resource("external_api")
        .with_context(has_human_approval=True, stage="build")
        .build()
    )
    _check(req, expected_allow=(trust == "high"))


@pytest.mark.parametrize("trust", ["low", "medium", "high"])
def test_external_api_unapproved_always_deny(trust: str) -> None:
    req = (
        AuthorizationRequestBuilder()
        .with_role("build", trust_level=trust)
        .with_action("call")
        .with_resource("external_api")
        .with_context(has_human_approval=False, stage="build")
        .build()
    )
    _check(req, expected_allow=False)


# ---------------------------------------------------------------------------
# Rule 6: forbid cost_so_far >= costBudget + fail-closed numeric guards (14 cases)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("cost", "budget", "expected"),
    [
        (0.0, 0.01, True),
        (0.01, 0.01, False),
        (9.99, 10.0, True),
        (10.0, 10.0, False),
        (10.01, 10.0, False),
        (99.99, 100.0, True),
        (100.0, 100.0, False),
        (500.0, 100.0, False),
        (-0.01, 100.0, False),
        (0.0, 0.0, False),
        (0.0, -5.0, False),
        (float("nan"), 100.0, False),
        (float("inf"), 100.0, False),
        (1.0, float("inf"), False),
    ],
)
def test_cost_budget_forbid_and_fail_closed_boundaries(
    cost: float,
    budget: float,
    expected: bool,
) -> None:
    req = (
        AuthorizationRequestBuilder()
        .with_role("discovery", cost_budget=budget)
        .with_action("query")
        .with_resource("knowledge_base")
        .with_context(environment="sandbox", cost_so_far=cost)
        .build()
    )
    _check(req, expected_allow=expected)


# ---------------------------------------------------------------------------
# Rules 7-10: architecture_review & security_review read-only rules (24 cases)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("role", ["architecture_review", "security_review"])
@pytest.mark.parametrize("action", ["read", "write", "execute", "deploy", "query", "approve"])
@pytest.mark.parametrize("stage", ["review", "build"])
def test_review_agents_readonly_matrix(role: str, action: str, stage: str) -> None:
    req = (
        AuthorizationRequestBuilder()
        .with_role(role, trust_level="high")
        .with_action(action)
        .with_resource("artifact_store")
        .with_context(environment="sandbox", has_human_approval=True, stage=stage)
        .build()
    )
    _check(req, expected_allow=(action == "read" and stage == "review"))


# ---------------------------------------------------------------------------
# Policy metadata, helper utilities, sample fixtures & 100% coverage assertion (5 cases)
# ---------------------------------------------------------------------------
def test_agent_authorization_has_semver_header_and_eleven_statements() -> None:
    assert extract_policy_version(POLICY_TEXT) == "1.0.0"
    parsed = parse_cedar_policies(POLICY_TEXT, source_name="agent_authorization")
    assert len(parsed) == 11
    assert sum(1 for p in parsed if p.effect == "permit") == 7
    assert sum(1 for p in parsed if p.effect == "forbid") == 4


def test_sample_json_fixtures_load_cleanly_with_zero_pii() -> None:
    for fname in ("sample_principals.json", "sample_resources.json", "sample_contexts.json"):
        raw = (FIXTURES_DIR / fname).read_text(encoding="utf-8")
        assert "@" not in raw
        assert json.loads(raw)


def test_policy_test_utils_factories_and_mock_contexts() -> None:
    assert create_admin_principal().attributes["trustLevel"] == "high"
    assert create_analyst_principal(team="team-discovery").attributes["team"] == "team-discovery"
    assert create_anonymous_principal().attributes["role"] == "anonymous"
    assert create_product_resource(tags=["sensitive"]).attributes["tags"] == ["sensitive"]
    assert MockSandboxContext()["environment"] == "sandbox"
    assert MockProductionContext()["environment"] == "production"
    assert MockTestContext()["environment"] == "staging"


def test_custom_product_resource_policy_string_evaluation() -> None:
    sample_policy = """
    // @version 2.1.0
    permit (
        principal in ProductTeam::"team-discovery",
        action in [Action::"read", Action::"analyze"],
        resource in Product::"discovery-domain"
    ) when {
        context.environment == "production" &&
        principal.role == "analyst"
    };
    """
    allow_req = AuthorizationRequest(
        principal=create_analyst_principal(team="team-discovery"),
        action="read",
        resource=create_product_resource(domain="discovery-domain"),
        context=MockProductionContext(),
    )
    deny_req = AuthorizationRequest(
        principal=create_analyst_principal(team="team-validation"),
        action="read",
        resource=create_product_resource(domain="discovery-domain"),
        context=MockProductionContext(),
    )
    assert_allowed(allow_req, sample_policy)
    assert_denied(deny_req, sample_policy)


def test_agent_authorization_100_percent_condition_coverage() -> None:
    analyzer = PolicyCoverageAnalyzer(policy_dir=POLICIES_DIR)
    probes = [
        # discovery kb (env true/false)
        AuthorizationRequestBuilder()
        .with_role("discovery")
        .with_action("query")
        .with_resource("knowledge_base")
        .with_context(environment="sandbox")
        .build(),
        AuthorizationRequestBuilder()
        .with_role("discovery")
        .with_action("query")
        .with_resource("knowledge_base")
        .with_context(environment="production")
        .build(),
        # specification editor (env & stage true/false)
        AuthorizationRequestBuilder()
        .with_role("specification")
        .with_action("read")
        .with_resource("spec_editor")
        .with_context(environment="sandbox", stage="specification")
        .build(),
        AuthorizationRequestBuilder()
        .with_role("specification")
        .with_action("read")
        .with_resource("spec_editor")
        .with_context(environment="staging", stage="discovery")
        .build(),
        # build prod deploy + forbid unless (approval true/false)
        AuthorizationRequestBuilder()
        .with_role("build")
        .with_action("deploy")
        .with_resource("production")
        .with_context(environment="production", has_human_approval=True)
        .build(),
        AuthorizationRequestBuilder()
        .with_role("build")
        .with_action("deploy")
        .with_resource("production")
        .with_context(environment="production", has_human_approval=False)
        .build(),
        # build sandbox execute (env & iteration true/false)
        AuthorizationRequestBuilder()
        .with_role("build")
        .with_action("execute")
        .with_resource("sandbox")
        .with_context(environment="sandbox", iteration_count=5)
        .build(),
        AuthorizationRequestBuilder()
        .with_role("build")
        .with_action("execute")
        .with_resource("sandbox")
        .with_context(environment="production", iteration_count=10)
        .build(),
        # external_api (approval & trust true/false)
        AuthorizationRequestBuilder()
        .with_role("build", trust_level="high")
        .with_action("call")
        .with_resource("external_api")
        .with_context(has_human_approval=True)
        .build(),
        AuthorizationRequestBuilder()
        .with_role("build", trust_level="low")
        .with_action("call")
        .with_resource("external_api")
        .with_context(has_human_approval=False)
        .build(),
        # cost budget forbid (cost >= budget true/false)
        AuthorizationRequestBuilder()
        .with_role("discovery", cost_budget=10.0)
        .with_action("query")
        .with_resource("knowledge_base")
        .with_context(cost_so_far=10.0)
        .build(),
        # review read rules (stage == review true/false)
        AuthorizationRequestBuilder()
        .with_role("architecture_review")
        .with_action("read")
        .with_resource("artifact_store")
        .with_context(stage="review")
        .build(),
        AuthorizationRequestBuilder()
        .with_role("architecture_review")
        .with_action("read")
        .with_resource("artifact_store")
        .with_context(stage="build")
        .build(),
        AuthorizationRequestBuilder()
        .with_role("security_review")
        .with_action("read")
        .with_resource("artifact_store")
        .with_context(stage="review")
        .build(),
        AuthorizationRequestBuilder()
        .with_role("security_review")
        .with_action("read")
        .with_resource("artifact_store")
        .with_context(stage="build")
        .build(),
    ]
    analyzer.start_tracking()
    for req in probes:
        res = ENGINE.is_authorized(req, coverage_analyzer=analyzer)
        assert res.decision in {Decision.ALLOW, Decision.DENY}
    report = analyzer.stop_tracking()
    assert_coverage(report, min_percent=100.0)
    assert report.total_conditions == 12
    assert report.untested_conditions == []
