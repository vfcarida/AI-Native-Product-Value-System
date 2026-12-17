"""Example 23: Manage bounded working memory with MemoryManager."""

from __future__ import annotations

from product_value_system.harness.memory_manager import MemoryBudget, MemoryManager


def main() -> None:
    """Add working memory messages and verify token-budget tracking."""
    budget = MemoryBudget(total_max_tokens=4000, max_working_tokens=2000)
    memory = MemoryManager(budget=budget)
    memory.add_message("user", "Enterprise onboarding currently takes 14 days.")
    memory.add_message("assistant", "Target KPI: reduce onboarding to under 3 days.")
    stats = memory.get_stats()
    assert stats is not None
    print(f"MemoryManager stats: {stats}")


if __name__ == "__main__":
    main()
