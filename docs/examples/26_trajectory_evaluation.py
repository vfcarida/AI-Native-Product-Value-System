"""Example 26: Evaluate an agent trajectory across reasoning and efficiency rubrics."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep
from product_value_system.evaluation.trajectory_evaluator import TrajectoryEvaluator


async def main() -> None:
    """Score a clean trajectory with TrajectoryEvaluator."""
    now = datetime.now(UTC)
    traj = Trajectory(
        steps=[
            TrajectoryStep(
                timestamp=now,
                step_number=1,
                observation="5 candidate epics available",
                thought="Rank epics by RICE impact and effort",
                action="score_rice",
                action_input={"epics": 5},
                result="Top epic: Self-serve billing (score 88)",
            )
        ],
        metadata={
            "trajectory_id": "traj-ex-26",
            "task": "Prioritize Q2 roadmap",
            "agent_type": "strategy",
            "success": True,
        },
    )
    evaluator = TrajectoryEvaluator()
    result = await evaluator.evaluate(traj)
    assert result.overall_score >= 0.0
    print(f"Trajectory score={result.overall_score:.3f} anti_patterns={result.anti_patterns}")


if __name__ == "__main__":
    asyncio.run(main())
