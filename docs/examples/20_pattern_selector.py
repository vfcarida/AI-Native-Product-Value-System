"""Example 20: Select ReAct, Reflexion, or Tree-of-Thoughts automatically."""

from __future__ import annotations

from product_value_system.agents.patterns.pattern_selector import PatternSelector


def main() -> None:
    """Recommend cognitive reasoning strategies based on task complexity."""
    selector = PatternSelector()
    rec = selector.select_sync(
        "Explore multiple pricing strategies, evaluate trade-offs, and pick the optimal tier."
    )
    assert rec.pattern_name
    print(f"Recommended pattern={rec.pattern_name} confidence={rec.confidence:.2f}")


if __name__ == "__main__":
    main()
