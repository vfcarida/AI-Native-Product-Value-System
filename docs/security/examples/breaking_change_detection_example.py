"""Minimal standalone example of Cedar semantic breaking-change detection (W5-03)."""

from pathlib import Path

from product_value_system.policy import PolicyVersionManager


def main() -> None:
    policy_path = Path("policies/agent_authorization.cedar")
    golden_path = Path("tests/policy/fixtures/golden_authorization_decisions.jsonl")
    old_policy = policy_path.read_text(encoding="utf-8")
    new_policy = old_policy.replace("context.iteration_count < 10", "context.iteration_count < 5")

    manager = PolicyVersionManager(policy_path=policy_path, golden_dataset_path=golden_path)
    report = manager.detect_breaking_changes(old_policy, new_policy)
    print(report.changelog)


if __name__ == "__main__":
    main()
