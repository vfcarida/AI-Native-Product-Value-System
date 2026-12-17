"""Example 22: Save and restore agent execution state with CheckpointManager."""

from __future__ import annotations

import asyncio

from product_value_system.harness.checkpoint_manager import CheckpointManager
from product_value_system.harness.storage.memory_storage import InMemoryStorage


async def main() -> None:
    """Persist a workflow checkpoint and restore state faithfully."""
    mgr = CheckpointManager(storage=InMemoryStorage())
    ckpt_id = await mgr.save_checkpoint(
        state={"stage": "review", "score": 0.92},
        metadata={"execution_id": "exec-22", "step_number": 3},
    )
    restored = await mgr.load_checkpoint(ckpt_id)
    assert restored is not None
    assert restored["stage"] == "review"
    print(f"Checkpoint {ckpt_id} restored: {restored}")


if __name__ == "__main__":
    asyncio.run(main())
