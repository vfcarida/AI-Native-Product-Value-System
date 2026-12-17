"""Example 39: Track error budget remaining and burn rate with ErrorBudgetTracker."""

from __future__ import annotations

from product_value_system.monitoring.error_budget import ErrorBudgetTracker


def main() -> None:
    """Compute error budget state for a 99.9% availability SLO."""
    tracker = ErrorBudgetTracker(target=0.999)
    snap = tracker.evaluate(slo_id="api_availability", current_value=0.9995)
    assert snap.budget_remaining > 0.0
    print(
        f"SLO={snap.slo_id} remaining={snap.budget_remaining:.1%} "
        f"burn_rate={snap.burn_rate:.2f}x"
    )


if __name__ == "__main__":
    main()
