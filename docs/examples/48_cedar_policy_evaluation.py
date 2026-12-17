"""Example 48: Evaluate agent authorization requests against Cedar policies."""

from __future__ import annotations

from pathlib import Path

from product_value_system.policy.cedar_parser import (
    AuthorizationRequest,
    CedarPolicyEvaluator,
)


def main() -> None:
    """Load agent_authorization.cedar and evaluate a read action."""
    policy_src = Path("policies/agent_authorization.cedar").read_text(encoding="utf-8")
    evaluator = CedarPolicyEvaluator(policy_src)
    req = AuthorizationRequest.from_entities(
        principal="Agent::discovery_agent",
        action="Action::read_artifact",
        resource="Artifact::problem_brief",
        context={"environment": "production"},
    )
    decision = evaluator.is_authorized(req)
    verdict = str(decision.decision).upper()
    assert "ALLOW" in verdict or "DENY" in verdict
    print(f"Cedar policy decision={verdict}")


if __name__ == "__main__":
    main()
