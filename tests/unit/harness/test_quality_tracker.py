"""Unit tests for QualityTracker and PVSMetricsTelemetryAdapter (W4-03)."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from product_value_system.harness.quality_tracker import (
    PVSMetricsTelemetryAdapter,
    QualityMetrics,
    QualityThresholds,
    QualityTracker,
    _score_reasoning,
)

pytestmark = pytest.mark.unit


class _StubPVSMetrics:
    def __init__(self) -> None:
        self.recorded: list[tuple[float, str]] = []

    def record_quality_score(self, score: float, agent: str = "agent") -> None:
        self.recorded.append((score, agent))


class _BrokenTelemetry:
    def record_metric(self, name: str, value: float, labels: dict[str, Any]) -> None:
        raise RuntimeError("metric sink offline")

    def record_event(self, name: str, payload: dict[str, Any]) -> None:
        raise RuntimeError("event sink offline")


def test_quality_tracker_validates_init_args() -> None:
    with pytest.raises(ValueError, match="window_size"):
        QualityTracker(window_size=0)
    with pytest.raises(ValueError, match="time_window_seconds"):
        QualityTracker(time_window_seconds=0)


@pytest.mark.parametrize(
    ("thought", "success", "repeated", "low", "high"),
    [
        ("", True, False, 10.0, 20.0),
        ("", False, False, 0.0, 10.0),
        ("ok now", True, False, 15.0, 30.0),
        ("Check the ledger next.", True, False, 50.0, 75.0),
        (
            "Because verified revenue exceeds baseline, analyze ROI and validate assumptions.",
            True,
            False,
            85.0,
            100.0,
        ),
        ("Poor guess, stuck after failed attempt.", False, True, 0.0, 15.0),
        (" ".join(["word"] * 70), True, False, 55.0, 75.0),
    ],
)
def test_score_reasoning_spectrum(
    thought: str, success: bool, repeated: bool, low: float, high: float
) -> None:
    val = _score_reasoning(thought, success=success, repeated_thought=repeated)
    assert low <= val <= high


async def test_quality_tracking_single_step_bounds() -> None:
    tracker = QualityTracker(thresholds=QualityThresholds())
    metrics = await tracker.track_step(
        step_number=1,
        thought="Because market signals shifted, I need to analyze the requirements.",
        action="search_requirements",
        result={"findings": ["req1", "req2"]},
        success=True,
    )
    assert 0.0 <= metrics.task_progress <= 100.0
    assert 0.0 <= metrics.reasoning_quality <= 100.0
    assert metrics.action_success_rate == 1.0
    assert 0.0 <= metrics.token_efficiency <= 1.0
    assert metrics.step_number == 1
    assert metrics.window_time_count == 1


async def test_quality_tracking_explicit_progress_and_tokens() -> None:
    tracker = QualityTracker()
    m1 = await tracker.track_step(
        step_number=1,
        thought="Analyze KPI bridge and verify totals.",
        action="calc",
        result={"progress": 45.0},
        success=True,
        tokens_used=200,
        useful_tokens=160,
    )
    assert m1.task_progress == 45.0
    assert m1.token_efficiency == pytest.approx(0.8)

    m2 = await tracker.track_step(
        step_number=2,
        thought="Analyze KPI bridge and verify totals.",
        action="calc",
        result={},
        success=True,
        tokens_used=100,
    )
    assert m2.token_efficiency == pytest.approx(0.25)


async def test_quality_tracking_token_efficiency_without_counts() -> None:
    tracker = QualityTracker()
    m_ok = await tracker.track_step(1, "Step one verify data.", "a", {}, True)
    m_rep = await tracker.track_step(2, "Step one verify data.", "a", {"x": 1}, True)
    m_fail = await tracker.track_step(3, "New failed approach.", "b", None, False)
    m_fail_rep = await tracker.track_step(4, "New failed approach.", "b", None, False)
    assert m_ok.token_efficiency == pytest.approx(0.78)
    assert m_rep.token_efficiency == pytest.approx(0.50)
    assert m_fail.token_efficiency == pytest.approx(0.20)
    assert m_fail_rep.token_efficiency == pytest.approx(0.10)


async def test_quality_degradation_detection() -> None:
    tracker = QualityTracker(
        thresholds=QualityThresholds(degradation_drop_percent=20, degradation_window=3),
        window_size=5,
    )
    for i in range(10):
        score = max(10, 95 - i * 10)
        await tracker.track_step(
            step_number=i + 1,
            thought=f"Thought {i}",
            action="test_action",
            result={"score": score},
            success=score > 50,
        )
    alerts = await tracker.check_quality_alerts()
    assert any(a.type == "degradation" for a in alerts)
    assert alerts[0].to_dict()["step_number"] == 10


async def test_quality_high_steady_workflow_emits_no_alerts() -> None:
    tracker = QualityTracker()
    for i in range(1, 13):
        await tracker.track_step(
            step_number=i,
            thought=f"Step {i}: Because telemetry confirms gain, validate metric delta.",
            action=f"verify_{i}",
            result={"score": 90},
            success=True,
        )
    assert await tracker.check_quality_alerts() == []
    assert tracker.should_stop_early() is False


async def test_quality_early_stop_recommendation_after_ten_low_steps() -> None:
    tracker = QualityTracker(
        thresholds=QualityThresholds(early_stop_quality=30, early_stop_consecutive_steps=10),
        window_size=5,
    )
    for i in range(1, 10):
        await tracker.track_step(i, "Poor reasoning", "bad", {"error": "failed"}, False)
    assert tracker.should_stop_early() is False
    await tracker.track_step(10, "Poor reasoning", "bad", {"error": "failed"}, False)
    assert tracker.should_stop_early() is True
    alerts = await tracker.check_quality_alerts()
    assert any(a.type == "early_stop_recommended" and a.severity == "critical" for a in alerts)


async def test_quality_low_streak_resets_on_recovery() -> None:
    tracker = QualityTracker(
        thresholds=QualityThresholds(early_stop_quality=30, early_stop_consecutive_steps=5)
    )
    for i in range(4):
        await tracker.track_step(i + 1, "Poor", "bad", {"score": 10}, False)
    await tracker.track_step(5, "Recovered analysis", "good", {"score": 95}, True)
    assert tracker.should_stop_early() is False


async def test_quality_low_progress_alert_at_step_ten() -> None:
    tracker = QualityTracker(
        thresholds=QualityThresholds(acceptable_task_progress=25.0),
        expected_total_steps=100,
    )
    for i in range(1, 11):
        await tracker.track_step(
            i, f"Step {i}: analyze context and verify carefully.", "a", {"progress": 5.0}, True
        )
    alerts = await tracker.check_quality_alerts()
    assert any(a.type == "low_progress" for a in alerts)


async def test_quality_sliding_time_window_counts_recent_steps_only() -> None:
    t0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    tracker = QualityTracker(time_window_seconds=60.0)
    await tracker.track_step(1, "Step one verify.", "a", {"score": 85}, True, timestamp=t0)
    m2 = await tracker.track_step(
        2, "Step two verify.", "a", {"score": 85}, True, timestamp=t0 + timedelta(seconds=120)
    )
    assert m2.window_time_count == 1


async def test_quality_naive_timestamp_normalized_to_utc() -> None:
    tracker = QualityTracker()
    m = await tracker.track_step(
        1, "Verify naive ts.", "a", {"score": 80}, True, timestamp=datetime(2026, 12, 10, 12, 0)
    )
    assert m.timestamp.tzinfo is UTC


async def test_quality_empty_state_current_metrics_alerts_and_report() -> None:
    tracker = QualityTracker()
    assert await tracker.check_quality_alerts() == []
    assert tracker.get_current_metrics().step_number == 0
    report = tracker.get_quality_report()
    assert report["steps_tracked"] == 0
    assert report["mean_overall_quality"] == 0.0


async def test_quality_report_populated_summary() -> None:
    tracker = QualityTracker()
    await tracker.track_step(1, "Step one", "a", {"score": 60}, True)
    await tracker.track_step(2, "Step two", "b", {"score": 80}, True)
    report = tracker.get_quality_report()
    assert report["steps_tracked"] == 2
    assert report["min_overall_quality"] <= report["max_overall_quality"]
    assert report["final_action_success_rate"] == 1.0


async def test_quality_disables_after_three_consecutive_internal_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    telemetry = PVSMetricsTelemetryAdapter()
    tracker = QualityTracker(telemetry_client=telemetry, max_consecutive_failures=3)
    await tracker.track_step(1, "Good step", "a", {"score": 88}, True)

    def explode(**_kwargs: Any) -> QualityMetrics:
        raise RuntimeError("metric computation crash")

    monkeypatch.setattr(tracker, "_compute_step_metrics", explode)
    for step in (2, 3, 4):
        partial = await tracker.track_step(step, "t", "a", {}, True)
        assert partial.step_number == 1  # preserves last valid metric
    assert tracker.disabled is True
    assert len(telemetry.events) == 3
    # Subsequent call short-circuits cleanly when disabled
    assert (await tracker.track_step(5, "t", "a", {}, True)).step_number == 1


async def test_pvs_metrics_telemetry_adapter_forwards_normalized_quality() -> None:
    pvs = _StubPVSMetrics()
    adapter = PVSMetricsTelemetryAdapter(pvs_metrics=pvs)
    tracker = QualityTracker(telemetry_client=adapter, agent_type="discovery")
    await tracker.track_step(1, "Verify.", "a", {"score": 80}, True)
    assert len(pvs.recorded) == 1
    assert pvs.recorded[0][1] == "discovery"
    assert 0.0 <= pvs.recorded[0][0] <= 1.0
    adapter.record_event("harness.test", {"ok": True})
    assert len(adapter.events) == 1


async def test_quality_tracker_swallows_broken_telemetry_errors() -> None:
    tracker = QualityTracker(telemetry_client=_BrokenTelemetry())
    m = await tracker.track_step(1, "Verify.", "a", {"score": 90}, True)
    assert m.step_number == 1


async def test_quality_tracker_state_roundtrip() -> None:
    tracker = QualityTracker(window_size=4)
    await tracker.track_step(1, "Step one verify.", "a", {"score": 85}, True)
    await tracker.track_step(2, "Step two verify.", "b", {"score": 70}, False)
    state = tracker.to_state()
    state["history"][0]["timestamp"] = "2026-12-10T12:00:00"  # exercise naive restore branch

    restored = QualityTracker(window_size=4)
    restored.load_state(state)
    assert restored.get_quality_report()["steps_tracked"] == 2
    assert restored.get_current_metrics().step_number == 2


async def test_quality_tracking_latency_under_50ms() -> None:
    tracker = QualityTracker()
    t0 = time.perf_counter()
    await tracker.track_step(1, "Analyze market shift and verify KPI impact.", "lookup", {}, True)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 50.0
