"""Example 19: Inspect reusable PrototypeWorkflow and MVPWorkflow templates."""

from __future__ import annotations

from product_value_system.orchestrator.workflow_templates import (
    MVPWorkflow,
    PrototypeWorkflow,
)


def main() -> None:
    """Compare required stages across prototype and MVP templates."""
    proto = PrototypeWorkflow()
    mvp = MVPWorkflow()
    proto_stages = proto.required_stages()
    mvp_stages = mvp.required_stages()
    assert len(mvp_stages) >= len(proto_stages)
    print(f"Prototype stages={proto_stages} | MVP stages={mvp_stages}")


if __name__ == "__main__":
    main()
