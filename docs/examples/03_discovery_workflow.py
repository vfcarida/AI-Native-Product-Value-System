"""Example 03: Wire MockModelAdapter with a local Harness for zero-cost agent runs."""

from __future__ import annotations

from product_value_system.adapters.mock_adapter import MockModelAdapter
from product_value_system.harness.harness import Harness


def main() -> None:
    """Create a mock-backed Harness ready for offline agent discovery."""
    adapter = MockModelAdapter()
    harness = Harness(model_adapter=adapter)
    assert harness is not None
    print("Offline Harness initialized with MockModelAdapter")


if __name__ == "__main__":
    main()
