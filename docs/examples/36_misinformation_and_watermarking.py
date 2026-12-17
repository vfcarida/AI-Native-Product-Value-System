"""Example 36: Calibrate confidence (LLM09) and apply provenance watermarks (LLM10)."""

from __future__ import annotations

from product_value_system.security.misinformation import ConfidenceCalibrator
from product_value_system.security.model_theft import ModelWatermarker


def main() -> None:
    """Calibrate factual output confidence and verify invisible HMAC watermark."""
    cal = ConfidenceCalibrator().calibrate(
        "Revenue grew 18% YoY in Q3 based on audited billing records.",
        model_confidence=0.88,
    )
    wm = ModelWatermarker(secret_key="demo-example-signing-key")
    marked, _ = wm.embed_watermark("Authorized AI product recommendation.", model_id="pvs-v4")
    verified = wm.verify_watermark(marked, model_id="pvs-v4")
    assert 0.0 <= cal.calibrated_confidence <= 1.0
    assert verified.detected is True and verified.authentic is True
    print(f"Confidence={cal.calibrated_confidence:.2f} | Watermark authentic={verified.authentic}")


if __name__ == "__main__":
    main()
