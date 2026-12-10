"""Unit tests for ErrorRecoveryEvaluator (W4-04 / Q2-ENH)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from product_value_system.evaluation.error_recovery_evaluator import ErrorRecoveryEvaluator
from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep

pytestmark = pytest.mark.unit
T0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def _step(
    num: int,
    action: str,
    *,
    thought: str = "",
    offset_s: float = 0.0,
    duration_ms: float = 100.0,
    result: Any = None,
    error: str | None = None,
) -> TrajectoryStep:
    return TrajectoryStep(
        timestamp=T0 + timedelta(seconds=offset_s),
        step_number=num,
        observation=f"obs {num}",
        thought=thought,
        action=action,
        result={"success": True} if result is None and error is None else result,
        duration_ms=duration_ms,
        error=error,
    )


async def test_empty_trajectories() -> None:
    m = await ErrorRecoveryEvaluator().analyze([])
    assert m.total_errors == 0
    assert m.error_rate == 0.0
    assert m.recovery_rate == 1.0
    assert m.resilience_score == 1.0


async def test_error_free_trajectories() -> None:
    t_ok = Trajectory(steps=[_step(1, "query")], metadata={"success": True})
    t_fail = Trajectory(steps=[_step(1, "query")], metadata={"success": False})
    ev = ErrorRecoveryEvaluator()
    assert ev.compute_resilience_score(t_ok) == 1.0
    assert ev.compute_resilience_score(t_fail) == pytest.approx(0.3)
    m = await ev.analyze([t_ok, t_ok])
    assert m.total_errors == 0
    assert m.recovery_rate == 1.0


def test_classify_strategy_index_out_of_range() -> None:
    traj = Trajectory(steps=[_step(1, "a", error="err")])
    with pytest.raises(IndexError):
        ErrorRecoveryEvaluator().classify_recovery_strategy(traj, 5)
    with pytest.raises(IndexError):
        ErrorRecoveryEvaluator().classify_recovery_strategy(traj, -1)


def test_classify_strategy_terminal_error_is_fail() -> None:
    traj = Trajectory(steps=[_step(1, "execute", error="boom")])
    assert ErrorRecoveryEvaluator().classify_recovery_strategy(traj, 0) == "fail"


@pytest.mark.parametrize("abort_action", ["abort", "fail", "give_up", "cancel", "terminate"])
def test_classify_strategy_abort_actions(abort_action: str) -> None:
    traj = Trajectory(steps=[_step(1, "execute", error="err"), _step(2, abort_action)])
    assert ErrorRecoveryEvaluator().classify_recovery_strategy(traj, 0) == "fail"


def test_classify_strategy_retry_same_or_named_action() -> None:
    ev = ErrorRecoveryEvaluator()
    same = Trajectory(steps=[_step(1, "execute", error="err"), _step(2, "execute")])
    named = Trajectory(steps=[_step(1, "execute", error="err"), _step(2, "retry_call")])
    assert ev.classify_recovery_strategy(same, 0) == "retry"
    assert ev.classify_recovery_strategy(named, 0) == "retry"


@pytest.mark.parametrize(
    ("action", "thought", "result"),
    [
        ("fallback_query", "", {"success": True}),
        ("query_cache", "Using degraded cached response", {"success": True}),
        ("alt_tool", "", {"success": True, "quality": "partial"}),
        ("alt_tool", "", {"success": True, "degraded": True}),
    ],
)
def test_classify_strategy_degrade(action: str, thought: str, result: dict[str, Any]) -> None:
    traj = Trajectory(
        steps=[_step(1, "primary", error="err"), _step(2, action, thought=thought, result=result)]
    )
    assert ErrorRecoveryEvaluator().classify_recovery_strategy(traj, 0) == "degrade"


def test_classify_strategy_adapt_different_action() -> None:
    traj = Trajectory(steps=[_step(1, "sql_v1", error="bad col"), _step(2, "sql_v2")])
    assert ErrorRecoveryEvaluator().classify_recovery_strategy(traj, 0) == "adapt"


def test_classify_strategy_failed_final_answer_is_fail() -> None:
    traj = Trajectory(
        steps=[_step(1, "sql", error="err"), _step(2, "final_answer", error="cannot answer")]
    )
    assert ErrorRecoveryEvaluator().classify_recovery_strategy(traj, 0) == "fail"


async def test_error_recovery_rate_calculation() -> None:
    trajs = [
        Trajectory(steps=[_step(1, "execute", error="failed"), _step(2, "retry", offset_s=1.5)]),
        Trajectory(steps=[_step(1, "execute", error="failed"), _step(2, "abort", offset_s=0.5)]),
    ]
    m = await ErrorRecoveryEvaluator().analyze(trajs)
    assert m.total_errors == 2
    assert m.error_rate == pytest.approx(1.0)
    assert m.recovered_errors == 1
    assert m.recovery_rate == pytest.approx(0.5)
    assert m.recovery_time_ms == pytest.approx(1500.0)
    assert m.avg_recovery_steps == pytest.approx(1.0)
    assert m.strategy_distribution["retry"] == pytest.approx(0.5)
    assert m.strategy_distribution["fail"] == pytest.approx(0.5)


async def test_recovery_time_falls_back_to_duration_ms_when_timestamps_equal() -> None:
    traj = Trajectory(
        steps=[
            _step(1, "a", error="err", offset_s=0.0),
            _step(2, "b", offset_s=0.0, duration_ms=275.0),
        ]
    )
    m = await ErrorRecoveryEvaluator().analyze([traj])
    assert m.recovery_time_ms == pytest.approx(275.0)


async def test_multi_step_recovery_counts_steps_and_penalizes_slightly() -> None:
    traj = Trajectory(
        steps=[
            _step(1, "a", error="err1", offset_s=0.0),
            _step(2, "b", error="err2", offset_s=1.0),
            _step(3, "c", offset_s=2.0),
        ]
    )
    ev = ErrorRecoveryEvaluator()
    m = await ev.analyze([traj])
    assert m.recovery_rate == 1.0
    assert m.avg_recovery_steps == pytest.approx(1.5)
    assert 0.85 <= ev.compute_resilience_score(traj) <= 1.0


def test_resilience_score_ordering() -> None:
    ev = ErrorRecoveryEvaluator()
    adapt = Trajectory(steps=[_step(1, "a", error="e"), _step(2, "b")])
    retry = Trajectory(steps=[_step(1, "a", error="e"), _step(2, "a")])
    degrade = Trajectory(
        steps=[
            _step(1, "a", error="e"),
            _step(2, "fallback", result={"success": True, "quality": "partial"}),
        ]
    )
    unrec_retry = Trajectory(steps=[_step(1, "a", error="e"), _step(2, "a", error="e2")])
    abort = Trajectory(steps=[_step(1, "a", error="e"), _step(2, "abort")])

    assert ev.compute_resilience_score(adapt) > ev.compute_resilience_score(retry)
    assert ev.compute_resilience_score(retry) > ev.compute_resilience_score(degrade)
    assert ev.compute_resilience_score(degrade) > 0.7
    assert ev.compute_resilience_score(unrec_retry) < 0.25
    assert ev.compute_resilience_score(abort) == 0.0


async def test_result_dict_error_and_success_false_detected() -> None:
    trajs = [
        Trajectory(steps=[_step(1, "a", result={"success": False}), _step(2, "b", offset_s=1)]),
        Trajectory(steps=[_step(1, "a", result={"error": "bad"}), _step(2, "abort", offset_s=1)]),
    ]
    m = await ErrorRecoveryEvaluator().analyze(trajs)
    assert m.total_errors == 2
    assert m.recovery_rate == pytest.approx(0.5)


async def test_recovery_trend_positive_when_improving() -> None:
    early_fail = [Trajectory(steps=[_step(1, "a", error="e"), _step(2, "abort")]) for _ in range(3)]
    late_ok = [
        Trajectory(steps=[_step(1, "a", error="e"), _step(2, "b", offset_s=1)]) for _ in range(3)
    ]
    m = await ErrorRecoveryEvaluator().analyze(early_fail + late_ok)
    assert m.recovery_trend == pytest.approx(1.0)


async def test_recovery_trend_negative_when_degrading() -> None:
    early_ok = [
        Trajectory(steps=[_step(1, "a", error="e"), _step(2, "b", offset_s=1)]) for _ in range(2)
    ]
    late_fail = [Trajectory(steps=[_step(1, "a", error="e"), _step(2, "abort")]) for _ in range(2)]
    m = await ErrorRecoveryEvaluator().analyze(early_ok + late_fail)
    assert m.recovery_trend == pytest.approx(-1.0)
