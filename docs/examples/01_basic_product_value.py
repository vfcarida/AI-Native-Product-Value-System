"""Example 01: Run zero-cost system diagnostics and inspect platform version."""

from __future__ import annotations

import product_value_system
from product_value_system.observability.structured_logging import run_system_diagnostics


def main() -> None:
    """Run local diagnostics and print health summary."""
    report = run_system_diagnostics()
    assert isinstance(report, dict)
    print(
        f"Product Value System v{product_value_system.__version__} "
        f"diagnostics keys: {len(report)}"
    )


if __name__ == "__main__":
    main()
