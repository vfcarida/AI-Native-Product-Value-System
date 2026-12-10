"""Unit tests for W4-01 Trajectory and TrajectoryStep data models."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep
from product_value_system.evaluation.trajectory_capture import (
    AgentTrajectory,
)
from product_value_system.evaluation.trajectory_capture import (
    TrajectoryStep as LegacyStep,
)

pytestmark = [pytest.mark.unit]

BASE = datetime(2026, 12, 10, 12, 0, 0, tzinfo=UTC)


def _step(num: int = 1, action: str = "search_docs", **kwargs: object) -> TrajectoryStep:
    defaults: dict[str, object] = {
        "timestamp": BASE + timedelta(seconds=num),
        "step_number": num,
        "observation": f"Observation {num}",
        "thought": f"Analyzing step {num} evidence carefully.",
        "action": action,
        "action_input": {"query": f"item-{num}"},
        "result": {"ok": True},
        "duration_ms": 100.0,
    }
    defaults.update(kwargs)
    return TrajectoryStep(**defaults)  # type: ignore[arg-type]


def test_trajectory_step_creation_defaults() -> None:
    step = _step(1, action="search_requirements")
    assert step.step_number == 1
    assert step.error is None
    assert step.uses_tool is True
    assert step.timestamp.tzinfo is not None


def test_trajectory_step_naive_datetime_normalized_to_utc() -> None:
    step = TrajectoryStep(
        timestamp=datetime(2026, 12, 10, 9, 30, 0),
        step_number=1,
        observation="obs",
        thought="thought",
        action="final_answer",
    )
    assert step.timestamp.tzinfo == UTC
    assert step.uses_tool is False


@pytest.mark.parametrize("action", ["", "final_answer", "finish", "respond", "complete", "none"])
def test_non_tool_action_inference(action: str) -> None:
    assert _step(1, action=action).uses_tool is False


def test_trajectory_step_validation_bounds() -> None:
    with pytest.raises(ValueError, match="step_number"):
        _step(0)
    with pytest.raises(ValueError, match="duration_ms"):
        _step(1, duration_ms=-5.0)


def test_action_signature_is_key_order_independent() -> None:
    s1 = _step(1, action="Query_API", action_input={"b": 2, "a": 1})
    s2 = _step(2, action="query_api", action_input={"a": 1, "b": 2})
    assert s1.action_signature() == s2.action_signature()


def test_trajectory_json_roundtrip() -> None:
    traj = Trajectory(
        steps=[_step(1), _step(2, action="final_answer", action_input={})],
        metadata={
            "trajectory_id": "t-001",
            "task": "Evaluate roadmap",
            "agent_type": "discovery",
            "start_time": BASE,
            "end_time": BASE + timedelta(seconds=5),
            "success": True,
        },
        capture_errors=["minor warning"],
    )
    raw = traj.to_json()
    restored = Trajectory.from_json(raw)
    assert restored == traj
    assert restored.trajectory_id == "t-001"
    assert restored.start_time == BASE
    assert restored.end_time == BASE + timedelta(seconds=5)


def test_trajectory_json_rejects_non_object() -> None:
    with pytest.raises(ValueError, match="object"):
        Trajectory.from_json("[1, 2, 3]")


def test_trajectory_pretty_json_and_jsonl_file_roundtrip(tmp_path: Path) -> None:
    t1 = Trajectory(steps=[_step(1)], metadata={"trajectory_id": "a", "task": "Task A"})
    t2 = Trajectory(steps=[_step(1), _step(2)], metadata={"trajectory_id": "b", "task": "Task B"})
    assert "\n" in t1.to_json(compact=False)
    assert "\n" not in t1.to_jsonl()
    out = tmp_path / "nested" / "traces.jsonl"
    Trajectory.save_jsonl([t1, t2], out)
    loaded = Trajectory.load_jsonl(out)
    assert [t.trajectory_id for t in loaded] == ["a", "b"]


def test_trajectory_summary_statistics() -> None:
    steps = [
        _step(1, action="fetch_metrics", action_input={"id": 1}, error="TimeoutError"),
        _step(2, action="fetch_metrics", action_input={"id": 1}),
        _step(3, action="final_answer", action_input={}, duration_ms=50.0),
    ]
    traj = Trajectory(
        steps=steps,
        metadata={"task": "Check latency", "agent_type": "discovery", "success": True},
    )
    assert traj.total_steps == 3
    assert traj.tool_calls == 2
    assert traj.successful_tool_calls == 1
    assert traj.failed_steps == 1
    assert traj.retries == 1
    assert traj.total_duration == 250.0
    assert traj.success_rate == pytest.approx(2 / 3, abs=1e-3)
    assert traj.summary_stats()["total_steps"] == 3


def test_empty_trajectory_success_rate() -> None:
    assert Trajectory(steps=[], metadata={"success": True}).success_rate == 1.0
    assert (
        Trajectory(steps=[], metadata={"success": False, "error_message": "boom"}).success_rate
        == 0.0
    )
    assert Trajectory(steps=[], metadata={"error_message": "boom"}).error_message == "boom"


def test_from_dict_top_level_metadata_shorthand_and_evo012_auto_detect() -> None:
    traj = Trajectory.from_dict(
        {
            "trajectory_id": "short-1",
            "task": "Short form",
            "agent_type": "review",
            "expected_min_steps": 2,
            "steps": [_step(1).to_dict()],
        }
    )
    assert traj.task == "Short form"
    assert traj.expected_min_steps == 2


def test_evo012_agent_trajectory_bidirectional_bridge() -> None:
    legacy = AgentTrajectory(
        trajectory_id="evo-1",
        agent_name="discovery",
        input_artifact={"problem": {"statement": "Reduce payment latency"}},
        output_artifact={"summary": "Done"},
        sample_id="discovery-001",
    )
    legacy.add_step(
        LegacyStep(
            step_index=1,
            timestamp=BASE,
            thought="Gathering latency baselines from monitoring.",
            action={"tool": "query_metrics", "parameters": {"service": "payments"}},
            observation="p95=450ms",
            latency_ms=42.5,
        )
    )
    legacy.add_step(
        LegacyStep(
            step_index=2,
            timestamp=BASE + timedelta(seconds=1),
            thought="Attempting restricted query.",
            action={"tool": "admin_dump", "parameters": {}},
            observation="denied",
            policy_checked=True,
            policy_decision="DENY",
        )
    )
    converted = Trajectory.from_agent_trajectory(legacy)
    assert converted.task == "Reduce payment latency"
    assert converted.agent_type == "discovery"
    assert converted.steps[0].action == "query_metrics"
    assert converted.steps[1].error == "Policy decision: DENY"
    assert converted.steps[1].observation == "p95=450ms"

    back = converted.to_agent_trajectory()
    assert back.trajectory_id == "evo-1"
    assert back.total_steps == 2
    assert back.sample_id == "discovery-001"
