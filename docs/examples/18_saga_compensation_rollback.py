"""Example 18: Execute a Saga workflow and verify automatic LIFO rollback on failure."""

from __future__ import annotations

import asyncio

from product_value_system.orchestrator.saga_coordinator import SagaCoordinator
from product_value_system.orchestrator.saga_exceptions import SagaFailedError
from product_value_system.orchestrator.saga_state_machine import SagaStep


async def main() -> None:
    """Simulate step 2 failing and verify step 1 compensation executes."""
    rolled_back: list[str] = []

    async def reserve_budget() -> dict[str, str]:
        return {"reservation_id": "res-42"}

    async def release_budget(result: object) -> None:
        rolled_back.append("budget_released")

    async def deploy_fail() -> dict[str, str]:
        raise RuntimeError("Simulated downstream deploy timeout")

    coordinator = SagaCoordinator(default_retry_attempts=1)
    steps = [
        SagaStep(
            step_id="reserve_budget",
            forward_action=reserve_budget,
            compensation_action=release_budget,
        ),
        SagaStep(step_id="deploy_service", forward_action=deploy_fail),
    ]
    try:
        await coordinator.execute_saga("saga-example-18", steps)
    except SagaFailedError:
        pass
    assert rolled_back == ["budget_released"]
    print(f"Saga compensated cleanly after step failure: rollbacks={rolled_back}")


if __name__ == "__main__":
    asyncio.run(main())
