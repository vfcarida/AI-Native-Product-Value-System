"""Example 40: Compute aggregate SPACE engineering health metrics."""

from __future__ import annotations

from product_value_system.metrics.devx_tracker import DevXTracker
from product_value_system.metrics.space_calculator import SPACECalculator


def main() -> None:
    """Record anonymized team DevX signals and compute aggregate SPACE scores."""
    tracker = DevXTracker()
    tracker.record_satisfaction(dimension="tooling", score=4.5)
    tracker.record_ai_usage(agent="discovery", accepted=True)
    calc = SPACECalculator(tracker=tracker)
    scores = calc.compute_space_scores()
    assert scores is not None
    print(f"SPACE scores computed cleanly: {scores}")


if __name__ == "__main__":
    main()
