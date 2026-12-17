"""Example 13: Route prompts across candidate models using AdvancedRouter."""

from __future__ import annotations

import asyncio

from product_value_system.routing.advanced_router import AdvancedRouter


async def main() -> None:
    """Select an optimal model balancing quality, cost, and latency."""
    router = AdvancedRouter()
    decision = await router.route("Summarize customer interview notes into 3 themes.")
    assert decision.selected_model
    print(
        f"Routed to {decision.selected_model} "
        f"(strategy={decision.strategy}, cost=${decision.cost_estimate.estimated_cost:.6f})"
    )


if __name__ == "__main__":
    asyncio.run(main())
