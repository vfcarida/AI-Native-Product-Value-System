"""Example 16: Add dynamic stages at runtime and compute topological order."""

from __future__ import annotations

from product_value_system.orchestrator.dynamic_stage_manager import DynamicStageManager
from product_value_system.orchestrator.workflow_engine import Stage, WorkflowContext


def main() -> None:
    """Build a 4-stage DAG and inspect topological execution layers."""
    async def noop(ctx: WorkflowContext) -> dict[str, bool]:
        return {"ok": True}

    mgr = DynamicStageManager()
    mgr.add_stage(Stage(name="discovery", executor=noop))
    mgr.add_stage(Stage(name="market_scan", executor=noop, depends_on=["discovery"]))
    mgr.add_stage(Stage(name="tech_feasibility", executor=noop, depends_on=["discovery"]))
    mgr.add_stage(
        Stage(name="synthesis", executor=noop, depends_on=["market_scan", "tech_feasibility"])
    )
    layers = mgr.get_execution_layers()
    assert len(layers) == 3
    print(f"DAG topological layers: {[[s.name for s in layer] for layer in layers]}")


if __name__ == "__main__":
    main()
