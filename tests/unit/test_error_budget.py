"""Unit and regression tests for W3-01 ErrorBudgetTracker (ratio, inverted, tolerance, edges)."""

from __future__ import annotations

import math
from datetime import timedelta

import pytest

from product_value_system.monitoring.error_budget import ErrorBudgetTracker

pytestmark = [pytest.mark.unit]


def test_error_budget_calculation_availability() -> None:
    """Target 0.999 with 0.001 budget: 0.998 exhausts remaining budget to 0.0."""
    tracker = ErrorBudgetTracker(target=0.999, total_error_budget=0.001)
    assert tracker.is_compliant(0.9995) is True
    assert tracker.calculate_remaining(0.9995) == 1.0
    assert tracker.calculate_remaining(0.9985) == pytest.approx(0.5)
    assert tracker.calculate_remaining(0.998) == 0.0
    assert tracker.calculate_remaining(0.95) == 0.0
    assert tracker.instant_burn_rate(0.990) == pytest.approx(10.0)


def test_error_budget_inverted_hallucination_slo() -> None:
    """Inverted ratio SLO (hallucination <= 0.05) treats low values as compliant."""
    tracker = ErrorBudgetTracker(target=0.05, total_error_budget=0.05, comparison="lte")
    assert tracker.is_compliant(0.01) is True
    assert tracker.calculate_remaining(0.01) == 1.0
    assert tracker.is_compliant(0.08) is False
    assert tracker.calculate_remaining(0.075) == pytest.approx(0.5)
    assert tracker.calculate_remaining(0.10) == 0.0
    assert tracker.instant_burn_rate(0.10) == pytest.approx(2.0)


def test_error_budget_tolerance_latency_and_score() -> None:
    """Tolerance-based latency (lte) and judge score (gte) compute normalized budgets."""
    latency = ErrorBudgetTracker(target=5.0, tolerance=1.0, comparison="lte")
    assert latency.is_compliant(4.2) is True
    assert latency.calculate_remaining(5.5) == pytest.approx(0.5)
    assert latency.calculate_remaining(6.0) == 0.0
    assert latency.instant_burn_rate(6.0) == pytest.approx(1.0)

    relevance = ErrorBudgetTracker(target=0.90, tolerance=0.05, comparison="gte")
    assert relevance.is_compliant(0.92) is True
    assert relevance.calculate_remaining(0.875) == pytest.approx(0.5)
    assert relevance.calculate_remaining(0.85) == 0.0
    assert relevance.instant_burn_rate(0.85) == pytest.approx(1.0)


def test_error_budget_window_burn_rate_and_negative_recovery() -> None:
    """Consuming 0.001 in 1h out of a 30d 0.001 budget equals 720x; negative clamps to 0."""
    tracker = ErrorBudgetTracker(target=0.999, total_error_budget=0.001)
    burn = tracker.calculate_burn_rate(
        consumed_in_window=0.001,
        window_duration=timedelta(hours=1),
        total_window=timedelta(days=30),
    )
    assert burn == pytest.approx(720.0)
    assert (
        tracker.calculate_burn_rate(
            consumed_in_window=-0.0005,
            window_duration=timedelta(hours=1),
            total_window=timedelta(days=30),
        )
        == 0.0
    )


def test_error_budget_strict_zero_budget_slo() -> None:
    """A 100% SLO (zero budget) stays full at 1.0 and spikes immediately to inf on any drop."""
    strict = ErrorBudgetTracker(target=1.0, total_error_budget=0.0, comparison="gte")
    assert strict.calculate_remaining(1.0) == 1.0
    assert strict.instant_burn_rate(1.0) == 0.0
    assert strict.calculate_remaining(0.9999) == 0.0
    assert math.isinf(strict.instant_burn_rate(0.9999))


def test_error_budget_tiers_and_freeze_policy() -> None:
    """Tiers map warning at <=50%, critical/freeze at <=10%, and exhausted at 0%."""
    tracker = ErrorBudgetTracker(target=0.99, total_error_budget=0.01)
    assert tracker.classify_tier(0.80) == "ok"
    assert tracker.classify_tier(0.50) == "warning"
    assert tracker.classify_tier(0.10) == "critical"
    assert tracker.classify_tier(0.0) == "exhausted"
    assert tracker.should_freeze_deploys(0.15) is False
    assert tracker.should_freeze_deploys(0.09) is True
    snap = tracker.evaluate("slo-test", 0.985)
    assert snap.to_dict()["tier"] == "warning"
    assert snap.budget_remaining == pytest.approx(0.5)
