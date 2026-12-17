"""Example 27: Analyze tool frequency, success rate, and redundancy across trajectories."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from product_value_system.evaluation.tool_usage_analyzer import ToolUsageAnalyzer
from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep


async def main() -> None:
    """Run ToolUsageAnalyzer over sample trajectories."""
    now = datetime.now(UTC)
    traj = Trajectory(
        steps=[
            TrajectoryStep(
                timestamp=now,
                step_number=1,
                observation="Error spike",
                thought="Inspect logs",
                action="search_logs",
                action_input={"service": "api"},
                result="200 OK",
                is_tool_call=True,
            )
        ],
        metadata={"trajectory_id": "traj-ex-27", "task": "Audit API errors", "success": True},
    )
    analyzer = ToolUsageAnalyzer()
    metrics = await analyzer.analyze([traj])
    assert metrics.total_calls >= 1
    print(f"ToolUsageAnalyzer total_calls={metrics.total_calls}")


if __name__ == "__main__":
    asyncio.run(main())
