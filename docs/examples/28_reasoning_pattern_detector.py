"""Example 28: Detect exploratory vs. exploitative reasoning patterns."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from product_value_system.evaluation.reasoning_pattern_detector import ReasoningPatternDetector
from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep


async def main() -> None:
    """Classify reasoning structures across a sample trajectory."""
    now = datetime.now(UTC)
    traj = Trajectory(
        steps=[
            TrajectoryStep(
                timestamp=now,
                step_number=1,
                observation="Latency is 2.1s",
                thought="First compare L1 memory and L4 semantic cache trade-offs",
                action="benchmark_cache",
                action_input={"tiers": ["L1", "L4"]},
                result="L1=2ms, L4=45ms",
            )
        ],
        metadata={"trajectory_id": "traj-ex-28", "task": "Evaluate caching tiers", "success": True},
    )
    detector = ReasoningPatternDetector()
    report = await detector.analyze([traj])
    assert report is not None
    print(f"Primary reasoning style: {report.primary_pattern}")


if __name__ == "__main__":
    asyncio.run(main())
