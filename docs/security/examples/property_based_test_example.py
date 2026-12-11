"""Minimal standalone example of Hypothesis property-based Cedar policy testing (W5-03)."""

from pathlib import Path

from product_value_system.policy import (
    AuthorizationRequest,
    CedarPolicyEvaluator,
    CedarSchema,
    Decision,
    PolicyTestGenerator,
)

SCHEMA = CedarSchema.from_file("policies/schema.cedarschema")
EVALUATOR = CedarPolicyEvaluator(
    Path("policies/agent_authorization.cedar").read_text(encoding="utf-8")
)


@PolicyTestGenerator.invariant(
    "Exhausted cost budget is always denied", max_examples=200, schema=SCHEMA
)
def check_budget_ceiling(request: AuthorizationRequest) -> None:
    budget = float(request.principal.attributes["costBudget"])
    over_budget = AuthorizationRequest(
        principal=request.principal,
        action=request.action,
        resource=request.resource,
        context={**request.context, "cost_so_far": budget},
    )
    assert EVALUATOR.is_authorized(over_budget).decision == Decision.DENY


if __name__ == "__main__":
    check_budget_ceiling()
    print("Property invariant passed.")
