"""Minimal standalone example of unit testing Cedar policies (W5-03)."""

from pathlib import Path

from product_value_system.policy import (
    AuthorizationRequest,
    CedarPolicyEvaluator,
    Decision,
    EntityRef,
)


def main() -> None:
    policy_text = Path("policies/agent_authorization.cedar").read_text(encoding="utf-8")
    evaluator = CedarPolicyEvaluator(policy_text, source_name="agent_authorization")

    req = AuthorizationRequest(
        principal=EntityRef(
            type="ProductValueSystem::Agent",
            id="discovery-agent-01",
            attributes={"role": "discovery", "trustLevel": "low", "costBudget": 50.0},
        ),
        action="query",
        resource=EntityRef(type="ProductValueSystem::Tool", id="knowledge_base"),
        context={
            "environment": "sandbox",
            "has_human_approval": False,
            "cost_so_far": 2.0,
            "iteration_count": 0,
            "stage": "discovery",
        },
    )
    decision = evaluator.is_authorized(req)
    assert decision.decision == Decision.ALLOW
    print(f"Decision: {decision.decision.value} ({decision.reason})")


if __name__ == "__main__":
    main()
