"""Example 17: Execute independent workflow stages concurrently with ParallelExecutor."""

from __future__ import annotations

import asyncio

from product_value_system.orchestrator.parallel_executor import (
    ParallelExecutionConfig,
    ParallelExecutor,
)
from product_value_system.orchestrator.workflow_engine import Stage, WorkflowContext


async def main() -> None:
    """Run two independent research stages in parallel."""
    async def market_task(ctx: WorkflowContext) -> dict[str, str]:
        return {"signal": "high_demand"}

    async def competitor_task(ctx: WorkflowContext) -> dict[str, str]:
        return {"gap": "missing_causal_attribution"}

    executor = ParallelExecutor(config=ParallelExecutionConfig(max_concurrency=2))
    stages = [
        Stage(name="market_research", executor=market_task),
        Stage(name="competitor_analysis", executor=competitor_task),
    ]
    results = await executor.execute_parallel(stages, WorkflowContext())
    assert len(results) == 2
    print(f"Parallel stages completed: count={len(results)}")


if __name__ == "__main__":
    asyncio.run(main())
