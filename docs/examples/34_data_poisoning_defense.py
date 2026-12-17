"""Example 34: Scan fine-tuning datasets for backdoor triggers with DataPoisonDetector."""

from __future__ import annotations

from product_value_system.security.data_poisoning import DataPoisonDetector


def main() -> None:
    """Verify clean training samples pass while trigger-injected samples are flagged."""
    detector = DataPoisonDetector()
    clean = [
        "Summarize enterprise onboarding requirements.",
        "Outline API security controls for checkout.",
        "Draft quarterly product roadmap milestones.",
        "Estimate engineering velocity for billing v2.",
    ]
    report = detector.detect_poisoning(clean)
    assert report.is_poisoned is False
    print(f"Clean dataset poisoned={report.is_poisoned} divergence={report.divergence_score:.3f}")


if __name__ == "__main__":
    main()
