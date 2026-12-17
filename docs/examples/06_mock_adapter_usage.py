"""Example 06: Invoke MockModelAdapter asynchronously at zero external cost."""

from __future__ import annotations

import asyncio

from product_value_system.adapters.mock_adapter import MockModelAdapter
from product_value_system.adapters.model_adapter import Message, Role


async def main() -> None:
    """Send a prompt to MockModelAdapter and inspect response metadata."""
    adapter = MockModelAdapter(default_response="Acceptance criteria generated.")
    response = await adapter.invoke(
        [Message(role=Role.USER, content="Generate acceptance criteria for self-serve checkout.")]
    )
    assert response.content == "Acceptance criteria generated."
    print(f"MockModelAdapter response chars={len(response.content)} model={response.model}")


if __name__ == "__main__":
    asyncio.run(main())
