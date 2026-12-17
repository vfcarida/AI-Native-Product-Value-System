"""Example 25: Construct and round-trip serialize a ReAct agent Trajectory."""

from __future__ import annotations

from datetime import UTC, datetime

from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep


def main() -> None:
    """Build a 2-step trajectory and verify JSON round-trip."""
    now = datetime.now(UTC)
    traj = Trajectory(
        steps=[
            TrajectoryStep(
                timestamp=now,
                step_number=1,
                observation="Signup completion is 42%",
                thought="Check step 2 form abandonment",
                action="query_analytics",
                action_input={"funnel": "signup"},
                result="Step 2 drops 38% on phone verification",
            ),
            TrajectoryStep(
                timestamp=now,
                step_number=2,
                observation="Root cause identified",
                thought="Recommend optional SMS fallback",
                action="finalize_recommendation",
                action_input={"proposal": "Make phone optional"},
                result="Recommendation recorded",
            ),
        ],
        metadata={
            "trajectory_id": "traj-ex-25",
            "task": "Analyze onboarding funnel drop-off",
            "agent_type": "discovery",
            "success": True,
        },
    )
    payload = traj.to_json()
    restored = Trajectory.from_json(payload)
    assert restored.trajectory_id == "traj-ex-25"
    print(f"Trajectory serialized ({len(payload)} bytes, {len(restored.steps)} steps)")


if __name__ == "__main__":
    main()
