"""Example 04: Inspect all 8 canonical post-launch AI outcome definitions and polarity."""

from __future__ import annotations

from product_value_system.outcomes import OUTCOME_DEFINITIONS, get_outcome_definition


def main() -> None:
    """Verify higher-is-better and lower-is-better outcome valuation math."""
    assert len(OUTCOME_DEFINITIONS) == 8
    launch = get_outcome_definition("value_chain_strategy")
    defects = get_outcome_definition("testing_strategy")
    assert launch.is_improvement(0.10) is True
    assert defects.is_improvement(-0.80) is True
    val = launch.estimate_business_value_usd(0.10, sample_size=5)
    print(f"Loaded {len(OUTCOME_DEFINITIONS)} use cases | Launch lift value=${val:,.0f}")


if __name__ == "__main__":
    main()
