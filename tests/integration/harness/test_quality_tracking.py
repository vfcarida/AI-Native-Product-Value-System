"""End-to-end offline quality tracking integration tests against 50 synthetic workflows (W4-03).

NOTE: ``tests/fixtures/harness/sample_quality_metrics/quality_test_workflows.jsonl`` carries
``label_source = "synthetic_rubric_reference"`` and validates monotonic score tracking,
degradation recall, and low-false-positive alerting offline (not live human expert ratings).
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from product_value_system.harness.enhanced_harness import EnhancedAgentLoop, StepOutcome
from product_value_system.harness.quality_tracker import (
    PVSMetricsTelemetryAdapter,
    QualityThresholds,
    QualityTracker,
)
from product_value_system.monitoring.metrics import PVSMetrics

pytestmark = pytest.mark.integration

QUALITY_FIXTURE = Path("tests/fixtures/harness/sample_quality_metrics/quality_test_workflows.jsonl")


def _load_workflows() -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in QUALITY_FIXTURE.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


async def test_quality_tracking_correlation_recall_and_fpr_on_50_synthetic_workflows() -> None:
    workflows = _load_workflows()
    assert len(workflows) == 50
    assert all(w["label_source"] == "synthetic_rubric_reference" for w in workflows)

    automated: list[float] = []
    reference: list[float] = []
    degrading_total = 0
    degrading_detected = 0
    high_total = 0
    high_false_positives = 0

    for wf in workflows:
        steps = wf["steps"]

        def _exec(
            _t: str,
            step: int,
            _s: dict[str, Any],
            _c: dict[str, Any],
            seq: list[dict[str, Any]] = steps,
        ) -> StepOutcome:
            item = seq[step - 1]
            return StepOutcome(
                thought=item["thought"],
                action=item["action"],
                result=item["result"],
                success=item["success"],
                done=(step >= len(seq)),
            )

        tracker = QualityTracker(thresholds=QualityThresholds(), window_size=5)
        loop = EnhancedAgentLoop(
            agent_type="evaluator",
            quality_tracker=tracker,
            step_executor=_exec,
            max_steps=len(steps),
        )
        result = await loop.run(wf["task"])
        automated.append(result.final_quality.overall_quality)
        reference.append(float(wf["reference_quality_score"]))

        flagged_deg = any(a.type == "degradation" for a in result.quality_alerts)
        if wf["expect_degradation"]:
            degrading_total += 1
            if flagged_deg:
                degrading_detected += 1
        if wf["pattern"] == "high":
            high_total += 1
            if result.quality_alerts:
                high_false_positives += 1

    corr = float(np.corrcoef(np.asarray(automated), np.asarray(reference))[0, 1])
    recall = degrading_detected / degrading_total
    fpr = high_false_positives / high_total

    assert corr > 0.80, f"Synthetic reference correlation {corr:.3f} did not exceed 0.80"
    assert recall == 1.0, f"Degradation recall {recall:.2%} below 100%"
    assert fpr < 0.10, f"High-quality FPR {fpr:.2%} reached/exceeded 10%"


async def test_quality_tracker_integrates_with_real_pvs_metrics() -> None:
    pvs = PVSMetrics(enable_prometheus=False, register_global_prometheus=False)
    bridge = PVSMetricsTelemetryAdapter(pvs_metrics=pvs)
    tracker = QualityTracker(telemetry_client=bridge, agent_type="discovery")
    loop = EnhancedAgentLoop(agent_type="discovery", quality_tracker=tracker, max_steps=5)
    res = await loop.run("Measure W3-01 telemetry hook")
    assert res.success is True
    assert len(bridge.metrics) == 10  # 2 metrics emitted per step


@pytest.mark.parametrize("pattern_filter", ["high", "medium", "low", "degrading"])
async def test_quality_report_matches_workflow_profile(pattern_filter: str) -> None:
    wf = next(w for w in _load_workflows() if w["pattern"] == pattern_filter)
    tracker = QualityTracker()
    for st in wf["steps"]:
        await tracker.track_step(
            st["step"], st["thought"], st["action"], st["result"], st["success"]
        )
    report = tracker.get_quality_report()
    assert report["steps_tracked"] == 12
    if pattern_filter == "high":
        assert report["mean_overall_quality"] >= 80.0
    elif pattern_filter == "low":
        assert report["mean_overall_quality"] <= 30.0
        assert report["early_stop_recommended"] is True
    elif pattern_filter == "degrading":
        assert report["max_overall_quality"] - report["min_overall_quality"] >= 40.0


async def test_early_stop_halts_low_quality_fixture_workflow() -> None:
    wf = next(w for w in _load_workflows() if w["pattern"] == "low")
    steps = wf["steps"]

    def _exec(_t: str, step: int, _s: dict[str, Any], _c: dict[str, Any]) -> StepOutcome:
        item = steps[step - 1]
        return StepOutcome(
            thought=item["thought"],
            action=item["action"],
            result=item["result"],
            success=item["success"],
        )

    tracker = QualityTracker(
        thresholds=QualityThresholds(early_stop_quality=35, early_stop_consecutive_steps=5)
    )
    loop = EnhancedAgentLoop(
        quality_tracker=tracker, step_executor=_exec, max_steps=12, stop_on_early_stop=True
    )
    res = await loop.run(wf["task"])
    assert res.stopped_early is True
    assert res.total_steps == 5


async def test_check_interval_steps_samples_every_second_step() -> None:
    tracker = QualityTracker()
    loop = EnhancedAgentLoop(quality_tracker=tracker, max_steps=8, check_interval_steps=2)
    await loop.run("Sampled checks")
    assert tracker.get_quality_report()["steps_tracked"] == 4


async def test_quality_tracker_average_latency_over_200_steps() -> None:
    tracker = QualityTracker()
    t0 = time.perf_counter()
    for i in range(1, 201):
        await tracker.track_step(
            i, "Because evidence aligns, verify KPI impact.", "check", {"ok": i}, True
        )
        await tracker.check_quality_alerts()
    avg_ms = ((time.perf_counter() - t0) * 1000.0) / 200.0
    assert avg_ms < 50.0


async def test_quality_tracker_without_explicit_scores_separates_good_vs_bad() -> None:
    good = QualityTracker()
    bad = QualityTracker()
    for i in range(1, 8):
        await good.track_step(
            i,
            f"Step {i}: Because Q4 evidence verified expansion, analyze margin impact carefully.",
            f"verify_{i}",
            {"verified": True},
            True,
        )
        await bad.track_step(i, "Poor guess stuck", "retry", {"error": "fail"}, False)
    assert (
        good.get_current_metrics().overall_quality
        > bad.get_current_metrics().overall_quality + 45.0
    )
