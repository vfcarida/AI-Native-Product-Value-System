"""Example 29: Measure how gracefully an agent recovers from tool failures."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from product_value_system.evaluation.error_recovery_evaluator import ErrorRecoveryEvaluator
from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep


async def main() -> None:
    """Evaluate a trajectory that adapts after an initial tool error."""
    now = datetime.now(UTC)
    traj = Trajectory(
        steps=[
            TrajectoryStep(
                timestamp=now,
                step_number=1,
                observation="Need metrics",
                thought="Query primary endpoint",
                action="query_primary",
                action_input={},
                result=None,
                error="503 timeout",
            ),
            TrajectoryStep(
                timestamp=now,
                step_number=2,
                observation="Primary timed out",
                thought="Switch to read replica fallback",
                action="query_replica",
                action_input={},
                result="Retention=51%",
            ),
        ],
        metadata={"trajectory_id": "traj-ex-29", "task": "Fetch metrics", "success": True},
    )
    evaluator = ErrorRecoveryEvaluator()
    metrics = await evaluator.analyze([traj])
    assert metrics is not None
    print(f"Resilience score={metrics.resilience_score:.2f}")


if __name__ == "__main__":
    asyncio.run(main())
