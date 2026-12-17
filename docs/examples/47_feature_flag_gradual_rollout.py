"""Example 47: Evaluate percentage rollout feature flags using FlagEvaluator."""

from __future__ import annotations

from product_value_system.feature_flags.evaluator import FlagContext, FlagEvaluator


def main() -> None:
    """Deterministically evaluate a 50% gradual rollout flag across 40 users."""
    flag = {
        "key": "claude_extended_caching",
        "enabled": True,
        "flag_type": "boolean",
        "rollout_percentage": 50.0,
        "default_value": False,
        "targeting_rules": [],
    }
    evaluator = FlagEvaluator()
    results = [
        evaluator.evaluate(flag, FlagContext(user_id=f"user-{i}")).enabled
        for i in range(40)
    ]
    assert any(results) and not all(results)
    print(f"50% rollout enabled for {sum(bool(r) for r in results)}/40 sample users")


if __name__ == "__main__":
    main()
