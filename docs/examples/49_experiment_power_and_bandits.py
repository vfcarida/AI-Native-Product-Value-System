"""Example 49: Calculate A/B test sample size and run Thompson Sampling allocation."""

from __future__ import annotations

from product_value_system.experiment.bandit_allocator import BanditAllocator
from product_value_system.experiment.power_analysis import PowerAnalysis


def main() -> None:
    """Size a proportion experiment and update bandit arm rewards."""
    sample = PowerAnalysis().calculate_sample_size(
        effect_size=0.05,
        alpha=0.05,
        power=0.80,
        test_type="z_test_proportions",
        baseline_rate=0.20,
    )
    assert sample.sample_size_per_group > 100

    bandit = BanditAllocator(
        arm_ids=["control", "ai_variant"],
        algorithm="thompson_sampling",
        seed=49,
    )
    for _ in range(15):
        bandit.update("control", 0.0)
        bandit.update("ai_variant", 1.0)
    chosen = bandit.select_arm()
    assert chosen in {"control", "ai_variant"}
    print(f"Required n/group={sample.sample_size_per_group} | Bandit picked={chosen}")


if __name__ == "__main__":
    main()
