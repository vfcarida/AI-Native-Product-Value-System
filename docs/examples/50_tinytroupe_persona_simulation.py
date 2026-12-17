"""Example 50: Load the 50 diverse zero-PII synthetic customer personas."""

from __future__ import annotations

import asyncio

from product_value_system.simulation.persona_manager import PersonaManager


async def main() -> None:
    """Verify persona catalog diversity and segment listing."""
    mgr = PersonaManager()
    personas = await mgr.list_personas()
    assert len(personas) >= 50
    metrics = mgr.compute_diversity_metrics(personas)
    print(f"Loaded {len(personas)} synthetic personas | entropy={metrics['entropy']:.2f}")


if __name__ == "__main__":
    asyncio.run(main())
