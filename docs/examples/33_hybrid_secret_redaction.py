"""Example 33: Detect and redact accidental credentials using HybridSecretDetector."""

from __future__ import annotations

from product_value_system.security.hybrid_detector import HybridSecretDetector


def main() -> None:
    """Redact synthetic key patterns without logging raw secrets."""
    detector = HybridSecretDetector(use_ml=False)
    synthetic = "Config token: " + "ghp_" + "A1B2C3D4E5F6G7H8I9J0K1L2M3"
    redacted = detector.redact(synthetic)
    assert "[REDACTED]:" in redacted
    print(f"Redacted text: {redacted}")


if __name__ == "__main__":
    main()
