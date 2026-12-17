"""Example 12: Classify incoming prompts into SIMPLE, MEDIUM, or COMPLEX tiers."""

from __future__ import annotations

from product_value_system.routing.complexity_analyzer import TaskComplexityAnalyzer


def main() -> None:
    """Analyze simple vs. multi-step architectural prompts."""
    analyzer = TaskComplexityAnalyzer()
    simple = analyzer.analyze("Define ARR in one sentence.")
    hard = analyzer.analyze(
        "Design a multi-region active-active Saga architecture with causal "
        "attribution, PostgreSQL RLS, and zero-trust gVisor isolation."
    )
    assert simple.score <= hard.score
    print(
        f"Simple={simple.tier.value} ({simple.score:.1f}) | "
        f"Complex={hard.tier.value} ({hard.score:.1f})"
    )


if __name__ == "__main__":
    main()
