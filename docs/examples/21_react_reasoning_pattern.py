"""Example 21: Configure ReActPattern with MockModelAdapter and iteration limits."""

from __future__ import annotations

from product_value_system.adapters.mock_adapter import MockModelAdapter
from product_value_system.agents.patterns.base_pattern import PatternConfig
from product_value_system.agents.patterns.react_pattern import ReActPattern


def main() -> None:
    """Instantiate ReActPattern with bounded max_iterations."""
    config = PatternConfig(max_iterations=5, timeout_seconds=30.0)
    pattern = ReActPattern(llm_adapter=MockModelAdapter(), config=config)
    assert pattern.config.max_iterations == 5
    print(f"ReActPattern initialized (max_iterations={pattern.config.max_iterations})")


if __name__ == "__main__":
    main()
