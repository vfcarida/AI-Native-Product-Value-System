"""Example 51: Run PreHumanPRTriageEngine on a sample pull request diff."""

from __future__ import annotations

from product_value_system.integrations.github_pr_triage import (
    PreHumanPRTriageEngine,
    PRFileChange,
)


def main() -> None:
    """Triage a sample pull request diff for security and maintainability signals."""
    engine = PreHumanPRTriageEngine()
    report = engine.triage_pr(
        repo="org/product-value-system",
        pr_number=101,
        pr_title="Add causal attribution documentation",
        files=[
            PRFileChange(
                filename="src/product_value_system/outcomes/outcome_definitions.py",
                additions=20,
                deletions=2,
                patch="+def helper() -> int:\n+    return 42\n",
            )
        ],
    )
    assert report.risk_score >= 0
    print(f"PR triage action={report.recommended_action} risk_score={report.risk_score}")


if __name__ == "__main__":
    main()
