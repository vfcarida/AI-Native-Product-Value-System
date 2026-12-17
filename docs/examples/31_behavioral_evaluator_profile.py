"""Example 31: Generate a complete cross-trajectory BehavioralProfile."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from product_value_system.evaluation.behavioral_evaluator import BehavioralEvaluator
from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep


async def main() -> None:
    """Run BehavioralEvaluator across sample trajectories."""
    now = datetime.now(UTC)
    traj = Trajectory(
        steps=[
            TrajectoryStep(
                timestamp=now,
                step_number=1,
                observation="New feature ready",
                thought="Define adoption and retention metrics",
                action="define_kpis",
                action_input={"window": 30},
                result="KPIs set",
            )
        ],
        metadata={"trajectory_id": "traj-ex-31", "task": "Recommend launch KPIs", "success": True},
    )
    evaluator = BehavioralEvaluator()
    profile = await evaluator.analyze([traj], agent_type="product")
    assert profile is not None
    print(f"Behavioral profile computed for agent_type={profile.agent_type}")


if __name__ == "__main__":
    asyncio.run(main())
