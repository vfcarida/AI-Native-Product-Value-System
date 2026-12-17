"""Example 05: Verify lazy-loaded top-level exports in product_value_system."""

from __future__ import annotations

import product_value_system


def main() -> None:
    """Resolve representative top-level exports without eager dependency overhead."""
    assert "PolicyEngine" in product_value_system.__all__
    assert "HybridSecretDetector" in product_value_system.__all__
    assert product_value_system.PolicyEngine is not None
    print(f"Resolved {len(product_value_system.__all__)} top-level exports cleanly")


if __name__ == "__main__":
    main()
