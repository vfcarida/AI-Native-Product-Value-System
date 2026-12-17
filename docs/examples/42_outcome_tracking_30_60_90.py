"""Example 42: Schedule and record 30/60/90-day outcomes with OutcomeTrackerService."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from product_value_system.outcomes import OutcomeTrackerService


def main() -> None:
    """Register an AI recommendation and record its 30/60/90-day outcomes."""
    tracker = OutcomeTrackerService()
    launch = datetime(2026, 1, 1, tzinfo=UTC)
    rec = tracker.register_recommendation(
        "rec-ex-42",
        "value_chain_strategy",
        "prod-checkout",
        launched_at=launch,
    )
    for days, val in ((30, 0.70), (60, 0.74), (90, 0.79)):
        tracker.record_measurement(
            rec.recommendation_id,
            val,
            window_days=days,
            measured_at=launch + timedelta(days=days),
        )
    cov = tracker.get_tracking_coverage()
    assert cov["tracking_coverage_rate"] == 1.0
    print(f"Tracking coverage={cov['tracking_coverage_rate']:.0%} status={rec.status}")


if __name__ == "__main__":
    main()
