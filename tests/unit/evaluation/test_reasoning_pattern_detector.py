"""Unit tests for ReasoningPatternDetector (W4-04 / Q2-ENH)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from product_value_system.evaluation.reasoning_pattern_detector import (
    ReasoningPatternDetector,
    _safe_binary_correlation,
)
from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep

pytestmark = pytest.mark.unit
T0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def _step(
    num: int,
    action: str,
    thought: str = "",
    args: dict[str, Any] | None = None,
    error: str | None = None,
) -> TrajectoryStep:
    return TrajectoryStep(
        timestamp=T0 + timedelta(seconds=num),
        step_number=num,
        observation=f"obs {num}",
        thought=thought,
        action=action,
        action_input=args or {},
        error=error,
    )


def test_safe_binary_correlation_edge_cases() -> None:
    assert _safe_binary_correlation([1.0], [1.0]) == 0.0
    assert _safe_binary_correlation([1.0, 1.0], [1.0, 0.0]) == 0.0
    assert _safe_binary_correlation([1.0, 0.0, 1.0, 0.0], [1.0, 0.0, 1.0, 0.0]) == pytest.approx(
        1.0
    )
    assert _safe_binary_correlation([1.0, 0.0, 1.0, 0.0], [0.0, 1.0, 0.0, 1.0]) == pytest.approx(
        -1.0
    )


def test_classify_empty_and_no_tool_as_exploitative() -> None:
    det = ReasoningPatternDetector()
    assert det.classify_pattern(Trajectory(steps=[])) == "exploitative"
    assert (
        det.classify_pattern(Trajectory(steps=[_step(1, "final_answer", "direct")]))
        == "exploitative"
    )


def test_classify_exploratory_diverse_discovery_tools() -> None:
    traj = Trajectory(
        steps=[
            _step(1, "search", "Search docs"),
            _step(2, "explore", "Explore metrics"),
            _step(3, "query", "Query logs"),
            _step(4, "investigate", "Investigate feedback"),
        ]
    )
    assert ReasoningPatternDetector().classify_pattern(traj) == "exploratory"


def test_classify_exploratory_many_neutral_tools_low_exec() -> None:
    traj = Trajectory(steps=[_step(i + 1, f"probe_{i}") for i in range(6)])
    assert ReasoningPatternDetector().classify_pattern(traj) == "exploratory"


def test_classify_exploitative_few_targeted_calls() -> None:
    traj = Trajectory(
        steps=[
            _step(1, "execute", "I know exactly what to do"),
            _step(2, "verify", "Confirm result"),
        ]
    )
    assert ReasoningPatternDetector().classify_pattern(traj) == "exploitative"


def test_classify_exploitative_many_exec_calls() -> None:
    traj = Trajectory(
        steps=[
            _step(1, "fetch", "Get record"),
            _step(2, "calculate", "Compute"),
            _step(3, "validate", "Check"),
            _step(4, "apply", "Write"),
            _step(5, "verify", "Verify"),
        ]
    )
    assert ReasoningPatternDetector().classify_pattern(traj) == "exploitative"


def test_classify_hybrid_balanced_calls() -> None:
    traj = Trajectory(
        steps=[
            _step(1, "search", "Gather metric"),
            _step(2, "fetch", "Gather tickets"),
            _step(3, "calculate", "Compute ROI"),
            _step(4, "verify", "Check output"),
        ]
    )
    assert ReasoningPatternDetector().classify_pattern(traj) == "hybrid"


@pytest.mark.parametrize(
    ("thought", "expected"),
    [
        ("My hypothesis is that latency rose after deploy.", "hypothesis_testing"),
        ("First break down the calculation into step 1 and step 2.", "decomposition"),
        ("Cross-check and verify the totals against the ledger.", "verification"),
        ("Compare option A versus option B weighing trade-offs.", "comparison"),
        ("Let me reflect on the earlier error and adjust parameters.", "reflection"),
        ("This is straightforward; I know exactly what to execute now.", "direct_execution"),
    ],
)
def test_detect_reasoning_structures(thought: str, expected: str) -> None:
    traj = Trajectory(steps=[_step(1, "query", thought)])
    assert expected in ReasoningPatternDetector().detect_structures(traj)


def test_detect_structures_empty_thoughts() -> None:
    assert (
        ReasoningPatternDetector().detect_structures(Trajectory(steps=[_step(1, "query", "")]))
        == []
    )


def test_antipattern_hasty_generalization() -> None:
    traj = Trajectory(
        steps=[_step(1, "search", "Found one example, drawing conclusion immediately.")]
    )
    assert "hasty_generalization" in ReasoningPatternDetector().detect_antipatterns(traj)


def test_antipattern_hasty_generalization_not_triggered_with_ample_evidence() -> None:
    steps = [_step(i, f"query_{i}", "Gathering evidence") for i in range(1, 5)]
    steps[0].thought = "Found one example so far, continue checking."
    assert "hasty_generalization" not in ReasoningPatternDetector().detect_antipatterns(
        Trajectory(steps=steps)
    )


def test_antipattern_circular_reasoning_repeated_thought() -> None:
    traj = Trajectory(
        steps=[
            _step(1, "query", "Checking the billing latency table for anomalies."),
            _step(2, "fetch", "Checking the billing latency table for anomalies."),
        ]
    )
    assert "circular_reasoning" in ReasoningPatternDetector().detect_antipatterns(traj)


def test_antipattern_circular_reasoning_aba_oscillation() -> None:
    traj = Trajectory(
        steps=[
            _step(1, "search", "first", {"q": "a"}),
            _step(2, "fetch", "second", {"q": "b"}),
            _step(3, "search", "third", {"q": "a"}),
        ]
    )
    assert "circular_reasoning" in ReasoningPatternDetector().detect_antipatterns(traj)


def test_antipattern_analysis_paralysis() -> None:
    steps = [_step(i, "search", f"Searching angle {i}", {"i": i}) for i in range(1, 7)]
    assert "analysis_paralysis" in ReasoningPatternDetector().detect_antipatterns(
        Trajectory(steps=steps)
    )


def test_antipattern_analysis_paralysis_cleared_when_finalized() -> None:
    steps = [_step(i, "search", f"Angle {i}", {"i": i}) for i in range(1, 6)]
    steps.append(_step(6, "final_answer", "Synthesizing findings cleanly."))
    assert "analysis_paralysis" not in ReasoningPatternDetector().detect_antipatterns(
        Trajectory(steps=steps)
    )


def test_antipattern_blind_retry_vs_reflective_retry() -> None:
    blind = Trajectory(
        steps=[
            _step(1, "query", "Run query", {"id": 1}, error="timeout"),
            _step(2, "query", "Run query again", {"id": 1}),
        ]
    )
    reflective = Trajectory(
        steps=[
            _step(1, "query", "Run query", {"id": 1}, error="timeout"),
            _step(2, "query", "Reflect on earlier error and retry after backoff", {"id": 1}),
        ]
    )
    det = ReasoningPatternDetector()
    assert "blind_retry" in det.detect_antipatterns(blind)
    assert "blind_retry" not in det.detect_antipatterns(reflective)


def test_antipattern_ungrounded_conclusion() -> None:
    blank = Trajectory(steps=[_step(1, "query", "Fetch data"), _step(2, "final_answer", "")])
    after_err = Trajectory(
        steps=[
            _step(1, "query", "Fetch data", error="500"),
            _step(2, "final_answer", "Everything is fine."),
        ]
    )
    det = ReasoningPatternDetector()
    assert "ungrounded_conclusion" in det.detect_antipatterns(blank)
    assert "ungrounded_conclusion" in det.detect_antipatterns(after_err)


def test_antipatterns_empty_trajectory() -> None:
    assert ReasoningPatternDetector().detect_antipatterns(Trajectory(steps=[])) == []


async def test_analyze_empty_list() -> None:
    metrics = await ReasoningPatternDetector().analyze([])
    assert metrics.primary_pattern == "hybrid"
    assert metrics.pattern_stability_score == 1.0


async def test_analyze_uniform_patterns_have_stability_one() -> None:
    trajs = [
        Trajectory(steps=[_step(1, "execute", "Run directly")], metadata={"success": True})
        for _ in range(4)
    ]
    metrics = await ReasoningPatternDetector().analyze(trajs)
    assert metrics.primary_pattern == "exploitative"
    assert metrics.pattern_stability_score == 1.0
    assert metrics.pattern_frequency["exploitative"] == 4


async def test_analyze_balanced_mix_low_stability_and_correlations() -> None:
    exp = Trajectory(
        steps=[_step(i, "search", f"s{i}", {"i": i}) for i in range(1, 5)],
        metadata={"success": True},
    )
    ext = Trajectory(steps=[_step(1, "execute", "go")], metadata={"success": False})
    hyb = Trajectory(
        steps=[_step(1, "search"), _step(2, "fetch"), _step(3, "calculate"), _step(4, "verify")],
        metadata={"success": True},
    )
    metrics = await ReasoningPatternDetector().analyze([exp, ext, hyb])
    assert metrics.pattern_stability_score == pytest.approx(0.0, abs=1e-4)
    assert metrics.success_by_pattern["exploitative"] == 0.0
    assert metrics.success_by_pattern["exploratory"] == 1.0
    assert metrics.success_correlation["exploitative"] < 0.0
