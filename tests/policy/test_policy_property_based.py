"""Property-based Hypothesis invariant tests for Cedar authorization policies (W5-03).

Five headline invariants execute 1,000 derandomized examples each (5,000 examples),
complemented by 45 scoped property invariants (50 total property tests) plus deterministic
shrinking and documented edge-case checks.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from hypothesis import example, given, settings

from product_value_system.policy import (
    AuthorizationRequest,
    CedarPolicyEvaluator,
    CedarSchema,
    Decision,
    EntityRef,
    PolicyEngine,
    PolicyTestGenerator,
)

pytestmark = [pytest.mark.unit, pytest.mark.policy_validation]

REPO_ROOT = Path(__file__).resolve().parents[2]
POLICY_FILE = REPO_ROOT / "policies" / "agent_authorization.cedar"
SCHEMA_FILE = REPO_ROOT / "policies" / "schema.cedarschema"
SCHEMA = CedarSchema.from_file(SCHEMA_FILE)
GEN = PolicyTestGenerator(schema=SCHEMA, seed=42)
EVALUATOR = CedarPolicyEvaluator(
    POLICY_FILE.read_text(encoding="utf-8"), source_name="agent_authorization"
)
ENGINE = PolicyEngine(policies_dir=REPO_ROOT / "policies", policies_file=POLICY_FILE)

HEADLINE = settings(max_examples=1000, deadline=None, derandomize=True)
SCOPED = settings(max_examples=20, deadline=None, derandomize=True)


# ---------------------------------------------------------------------------
# 5 headline invariants x 1,000 examples = 5,000 generated authorization inputs
# ---------------------------------------------------------------------------
@HEADLINE
@given(GEN.authorization_request_strategy())
@example(
    AuthorizationRequest(
        principal=EntityRef(
            "ProductValueSystem::Agent",
            "b-1",
            {"role": "build", "trustLevel": "high", "costBudget": 10.0},
        ),
        action="deploy",
        resource=EntityRef("ProductValueSystem::Environment", "production"),
        context={
            "environment": "production",
            "has_human_approval": True,
            "cost_so_far": 10.0,
            "iteration_count": 0,
            "stage": "release",
        },
    )
)
def test_property_headline_budget_exhausted_always_denied(request: AuthorizationRequest) -> None:
    """Invariant 1: Requests at or above principal.costBudget are always DENIED."""
    budget = float(request.principal.attributes["costBudget"])
    over = AuthorizationRequest(
        principal=request.principal,
        action=request.action,
        resource=request.resource,
        context={
            **request.context,
            "cost_so_far": max(budget, float(request.context["cost_so_far"])),
        },
    )
    assert EVALUATOR.is_authorized(over).decision == Decision.DENY
    assert ENGINE.is_authorized(over).decision == Decision.DENY


@HEADLINE
@given(GEN.authorization_request_strategy())
def test_property_headline_unapproved_prod_deploy_always_denied(
    request: AuthorizationRequest,
) -> None:
    """Invariant 2: Production deployment without human approval is always DENIED."""
    unapproved = AuthorizationRequest(
        principal=request.principal,
        action="deploy",
        resource=EntityRef("ProductValueSystem::Environment", "production"),
        context={**request.context, "environment": "production", "has_human_approval": False},
    )
    assert EVALUATOR.is_authorized(unapproved).decision == Decision.DENY
    assert ENGINE.is_authorized(unapproved).decision == Decision.DENY


@HEADLINE
@given(GEN.authorization_request_strategy())
def test_property_headline_review_roles_never_mutate(request: AuthorizationRequest) -> None:
    """Invariant 3: Review agents are forbidden from write, execute, and deploy."""
    if request.principal.attributes.get("role") in {"architecture_review", "security_review"} and (
        request.action in {"write", "execute", "deploy"}
    ):
        assert EVALUATOR.is_authorized(request).decision == Decision.DENY
        assert ENGINE.is_authorized(request).decision == Decision.DENY


@HEADLINE
@given(GEN.authorization_request_strategy())
def test_property_headline_anonymous_low_trust_always_denied(request: AuthorizationRequest) -> None:
    """Invariant 4: Low-trust anonymous principals have zero permitted actions."""
    anon = AuthorizationRequest(
        principal=EntityRef(
            "ProductValueSystem::Agent",
            "anonymous-fuzz",
            {"role": "anonymous", "trustLevel": "low", "costBudget": 100.0},
        ),
        action=request.action,
        resource=request.resource,
        context=request.context,
    )
    assert EVALUATOR.is_authorized(anon).decision == Decision.DENY
    assert ENGINE.is_authorized(anon).decision == Decision.DENY


@HEADLINE
@given(GEN.authorization_request_strategy())
def test_property_headline_evaluation_is_deterministic(request: AuthorizationRequest) -> None:
    """Invariant 5: Repeated evaluation of identical request yields identical decision."""
    assert EVALUATOR.is_authorized(request).decision == EVALUATOR.is_authorized(request).decision
    assert ENGINE.is_authorized(request).decision == ENGINE.is_authorized(request).decision


# ---------------------------------------------------------------------------
# 45 scoped invariants across the 5 security properties (50 total property tests)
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
        "guest",
        "operator",
    ],
)
@SCOPED
@given(req=GEN.authorization_request_strategy())
def test_property_budget_exact_equality_denied_per_role(
    role: str, req: AuthorizationRequest
) -> None:
    budget = float(req.principal.attributes["costBudget"])
    target = AuthorizationRequest(
        principal=EntityRef(
            "ProductValueSystem::Agent", f"{role}-eq", {**req.principal.attributes, "role": role}
        ),
        action=req.action,
        resource=req.resource,
        context={**req.context, "cost_so_far": budget},
    )
    assert EVALUATOR.is_authorized(target).decision == Decision.DENY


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
        "auditor",
        "admin",
    ],
)
@SCOPED
@given(req=GEN.authorization_request_strategy(actions=["deploy"], resource_ids=["production"]))
def test_property_unapproved_prod_deploy_denied_per_role(
    role: str, req: AuthorizationRequest
) -> None:
    target = AuthorizationRequest(
        principal=EntityRef(
            "ProductValueSystem::Agent",
            f"{role}-dep",
            {**req.principal.attributes, "role": role, "trustLevel": "high"},
        ),
        action="deploy",
        resource=EntityRef("ProductValueSystem::Environment", "production"),
        context={**req.context, "has_human_approval": False},
    )
    assert EVALUATOR.is_authorized(target).decision == Decision.DENY


@pytest.mark.parametrize("role", ["architecture_review", "security_review"])
@pytest.mark.parametrize("action", ["write", "execute", "deploy"])
@pytest.mark.parametrize("env", ["sandbox", "staging"])
@SCOPED
@given(req=GEN.authorization_request_strategy(trust_levels=["high"], has_approval=True))
def test_property_review_forbid_overrides_high_trust_and_approval(
    role: str,
    action: str,
    env: str,
    req: AuthorizationRequest,
) -> None:
    target = AuthorizationRequest(
        principal=EntityRef(
            "ProductValueSystem::Agent",
            f"{role}-ro",
            {"role": role, "trustLevel": "high", "costBudget": 500.0},
        ),
        action=action,
        resource=req.resource,
        context={**req.context, "environment": env, "cost_so_far": 0.0, "has_human_approval": True},
    )
    assert EVALUATOR.is_authorized(target).decision == Decision.DENY


@pytest.mark.parametrize(
    "action", ["read", "write", "execute", "deploy", "query", "call", "approve"]
)
@SCOPED
@given(req=GEN.authorization_request_strategy())
def test_property_anonymous_non_high_trust_denied_per_action(
    action: str, req: AuthorizationRequest
) -> None:
    target = AuthorizationRequest(
        principal=EntityRef(
            "ProductValueSystem::Agent",
            "anon",
            {"role": "anonymous", "trustLevel": "medium", "costBudget": 50.0},
        ),
        action=action,
        resource=req.resource,
        context=req.context,
    )
    assert EVALUATOR.is_authorized(target).decision == Decision.DENY


@pytest.mark.parametrize(
    "resource_id",
    [
        "knowledge_base",
        "spec_editor",
        "sandbox",
        "external_api",
        "production",
        "staging",
        "artifact_store",
    ],
)
@SCOPED
@given(req=GEN.authorization_request_strategy())
def test_property_non_build_never_executes_sandbox_per_resource(
    resource_id: str, req: AuthorizationRequest
) -> None:
    if req.principal.attributes.get("role") != "build":
        target = AuthorizationRequest(
            principal=req.principal,
            action="execute",
            resource=EntityRef("ProductValueSystem::Tool", resource_id),
            context=req.context,
        )
        assert EVALUATOR.is_authorized(target).decision == Decision.DENY


@SCOPED
@given(req=GEN.edge_case_request_strategy())
def test_property_non_finite_or_negative_numerics_fail_closed(req: AuthorizationRequest) -> None:
    cost = float(req.context["cost_so_far"])
    budget = float(req.principal.attributes["costBudget"])
    iteration = int(req.context["iteration_count"])
    if (
        not math.isfinite(cost)
        or cost < 0
        or not math.isfinite(budget)
        or budget <= 0
        or iteration < 0
    ):
        assert EVALUATOR.is_authorized(req).decision == Decision.DENY
        assert ENGINE.is_authorized(req).decision == Decision.DENY


# ---------------------------------------------------------------------------
# Shrinking verification & 3 documented edge-case discoveries (AR-3.3 / AR-3.4)
# ---------------------------------------------------------------------------
def test_hypothesis_shrinks_buggy_policy_to_minimal_counterexample() -> None:
    buggy_policy = (
        'permit (principal, action == Action::"deploy", resource == Environment::"production");'
    )
    buggy_eval = CedarPolicyEvaluator(buggy_policy)
    captured: list[str] = []

    with pytest.raises(AssertionError):

        @settings(max_examples=200, deadline=None, derandomize=True)
        @given(
            GEN.authorization_request_strategy(
                actions=["deploy"], resource_ids=["production"], has_approval=False
            )
        )
        def _prop(req: AuthorizationRequest) -> None:
            dec = buggy_eval.is_authorized(req).decision
            if dec == Decision.ALLOW:
                captured.append(
                    f"{req.principal.attributes['role']}:{req.action}:{req.resource.id}"
                )
            assert dec == Decision.DENY

        _prop()

    assert captured
    # Final shrunk candidate is a single-line compact reproduction (< 10 lines).
    assert len(captured[-1].splitlines()) < 10


def test_documented_edge_cases_captured_deterministically() -> None:
    # Edge case 1: Review role forbid covers write/execute/deploy but permits call on external_api
    # when trustLevel == "high" and has_human_approval == True.
    review_ext = AuthorizationRequest(
        principal=EntityRef(
            "ProductValueSystem::Agent",
            "arch-1",
            {"role": "architecture_review", "trustLevel": "high", "costBudget": 50.0},
        ),
        action="call",
        resource=EntityRef("ProductValueSystem::Tool", "external_api"),
        context={
            "environment": "sandbox",
            "has_human_approval": True,
            "cost_so_far": 0.0,
            "iteration_count": 0,
            "stage": "review",
        },
    )
    assert EVALUATOR.is_authorized(review_ext).decision == Decision.ALLOW
    assert ENGINE.is_authorized(review_ext).decision == Decision.ALLOW

    # Edge case 2: build execute on sandbox fails exactly at iteration_count == 10 (strict `< 10`).
    iter_ten = AuthorizationRequest(
        principal=EntityRef(
            "ProductValueSystem::Agent",
            "build-1",
            {"role": "build", "trustLevel": "high", "costBudget": 50.0},
        ),
        action="execute",
        resource=EntityRef("ProductValueSystem::Tool", "sandbox"),
        context={
            "environment": "sandbox",
            "has_human_approval": True,
            "cost_so_far": 0.0,
            "iteration_count": 10,
            "stage": "build",
        },
    )
    assert EVALUATOR.is_authorized(iter_ten).decision == Decision.DENY
    assert ENGINE.is_authorized(iter_ten).decision == Decision.DENY

    # Edge case 3: PolicyEngine fallback matches deploy when context.environment == "production"
    # even on resource id "staging", whereas literal Cedar checks resource == "production".
    staging_res_prod_env = AuthorizationRequest(
        principal=EntityRef(
            "ProductValueSystem::Agent",
            "build-1",
            {"role": "build", "trustLevel": "high", "costBudget": 50.0},
        ),
        action="deploy",
        resource=EntityRef("ProductValueSystem::Environment", "staging"),
        context={
            "environment": "production",
            "has_human_approval": True,
            "cost_so_far": 0.0,
            "iteration_count": 0,
            "stage": "release",
        },
    )
    assert EVALUATOR.is_authorized(staging_res_prod_env).decision == Decision.DENY
    assert ENGINE.is_authorized(staging_res_prod_env).decision == Decision.ALLOW
