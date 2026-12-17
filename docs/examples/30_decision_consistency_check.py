"""Example 30: Verify decision consistency across similar task states."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from product_value_system.evaluation.decision_consistency_checker import (
    DecisionConsistencyChecker,
)
from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep


async def main() -> None:
    """Confirm identical decisions yield high consistency score."""
    now = datetime.now(UTC)
    trajs = [
        Trajectory(
            steps=[
                TrajectoryStep(
                    timestamp=now,
                    step_number=1,
                    observation="All tests passed",
                    thought="Proceed with canary rollout",
                    action="start_canary",
                    action_input={"weight": 5},
                    result="Canary started",
                )
            ],
            metadata={
                "trajectory_id": f"traj-ex-30-{i}",
                "task": "Approve tier-2 release",
                "success": True,
            },
        )
        for i in range(2)
    ]
    checker = DecisionConsistencyChecker()
    result = await checker.analyze(trajs)
    assert result.decision_consistency_score >= 0.8
    print(f"Decision consistency score={result.decision_consistency_score:.2f}")


if __name__ == "__main__":
    asyncio.run(main())
