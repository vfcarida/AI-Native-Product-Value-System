"""Example 15: Execute conditional branches in the Enhanced WorkflowEngine."""

from __future__ import annotations

import asyncio

from product_value_system.orchestrator.conditional_workflow import Condition
from product_value_system.orchestrator.workflow_engine import (
    BranchStage,
    Stage,
    WorkflowContext,
    WorkflowEngine,
)


async def main() -> None:
    """Branch between fast-track prototype and full security review."""
    async def fast_track(ctx: WorkflowContext) -> dict[str, str]:
        return {"path": "prototype_fast_track"}

    async def full_review(ctx: WorkflowContext) -> dict[str, str]:
        return {"path": "production_security_review"}

    branch = BranchStage(
        name="risk_gate",
        condition=Condition(
            lambda ctx: ctx.inputs.get("risk_level") == "high",
            description="risk_level == high",
        ),
        then_stages=[Stage(name="full_review", executor=full_review)],
        else_stages=[Stage(name="fast_track", executor=fast_track)],
    )
    engine = WorkflowEngine()
    ctx = WorkflowContext(inputs={"risk_level": "high"})
    result = await engine.execute_workflow([branch], ctx)
    assert result.succeeded is True
    assert "full_review" in result.stage_results
    print(f"Conditional workflow completed: stages={list(result.stage_results.keys())}")


if __name__ == "__main__":
    asyncio.run(main())
