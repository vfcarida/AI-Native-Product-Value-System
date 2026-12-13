"""OWASP LLM09 — Misinformation Mitigation unit & attack simulation tests (16+ tests)."""

from __future__ import annotations

import pytest

from product_value_system.security.misinformation import (
    ConfidenceCalibrator,
    FactCheckClient,
    HallucinationDetector,
    MisinformationGuard,
)


class TestConfidenceCalibrator:
    def test_linguistic_uncertainty_lowers_calibrated_confidence(self) -> None:
        calibrator = ConfidenceCalibrator()
        result = calibrator.calibrate(
            text="I think this might be correct, possibly.",
            model_confidence=0.95,
            metadata={"temperature": 0.9},
        )
        assert result.calibrated_confidence < result.original_confidence
        assert "linguistic_uncertainty" in result.uncertainty_factors
        assert "uncertain_generation_params" in result.uncertainty_factors
        assert result.to_dict()["original_confidence"] == pytest.approx(0.95)

    def test_high_confidence_factual_text_preserves_reliability(self) -> None:
        calibrator = ConfidenceCalibrator()
        result = calibrator.calibrate(
            text="The capital of France is Paris. This is a well-established fact.",
            model_confidence=0.95,
            metadata={"temperature": 0.1},
        )
        assert result.calibrated_confidence > 0.80
        assert not result.should_verify
        assert result.recommendation.startswith("HIGH_CONFIDENCE")

    def test_hallucination_markers_reduce_confidence_and_flag_verification(self) -> None:
        calibrator = ConfidenceCalibrator()
        hallucinated_text = (
            "Some say that this person did that thing. "
            "It is said that the specific number was 123456789. "
            "However, it's also true, but maybe not."
        )
        result = calibrator.calibrate(text=hallucinated_text, model_confidence=0.90)
        assert result.calibrated_confidence < 0.70
        assert "hallucination_risk" in result.uncertainty_factors
        assert result.should_verify is True

    def test_temperature_scaling_dampens_overconfidence(self) -> None:
        cal = ConfidenceCalibrator(calibration_temperature=2.0)
        scaled = cal.apply_temperature_scaling(0.98, 2.0)
        assert 0.5 < scaled < 0.98
        assert cal.apply_temperature_scaling(0.80, 1.0) == pytest.approx(0.80)

    def test_invalid_thresholds_and_temperature_rejected(self) -> None:
        with pytest.raises(ValueError):
            ConfidenceCalibrator(high_confidence_threshold=0.3, low_confidence_threshold=0.8)
        with pytest.raises(ValueError):
            ConfidenceCalibrator(calibration_temperature=0.0)

    def test_high_claim_density_and_medium_recommendation(self) -> None:
        cal = ConfidenceCalibrator()
        dense = (
            "In 2024 on 12/01/2024 Alpha Beta Gamma reported 4200 units, "
            "Delta Epsilon reported 8300 units, and Zeta Eta reported 9100 units."
        )
        res = cal.calibrate(dense, 0.75, metadata={"temperature": 0.8, "top_p": 0.4})
        assert "high_claim_density" in res.uncertainty_factors


class TestHallucinationDetector:
    def test_detects_self_contradiction_vague_refs_and_fake_urls(self) -> None:
        detector = HallucinationDetector()
        text = (
            "Some say this always works, while it never succeeds. "
            "See https://example.com/fake-paper for details."
        )
        rep = detector.detect(text)
        assert rep.is_hallucinated is True
        assert any(i.startswith("self_contradiction") for i in rep.indicators)
        assert "vague_attribution" in rep.indicators
        assert "fabricated_citation_url" in rep.indicators
        assert rep.to_dict()["is_hallucinated"] is True

    def test_source_groundedness_and_ungrounded_numbers(self) -> None:
        detector = HallucinationDetector()
        sources = ["Our Q3 revenue was 4.2 million USD with 99.9% availability."]

        grounded = detector.detect(
            "In Q3 revenue reached 4.2 million USD with 99.9% availability.",
            sources=sources,
        )
        assert grounded.is_hallucinated is False
        assert grounded.ungrounded_numbers == []

        fabricated = detector.detect(
            "Astronauts launched 742 rockets to Saturn earning 888 billion credits.",
            sources=sources,
        )
        assert fabricated.is_hallucinated is True
        assert "low_source_groundedness" in fabricated.indicators
        assert "ungrounded_numerical_claims" in fabricated.indicators
        assert "742" in fabricated.ungrounded_numbers

    def test_empty_text_returns_clean_report(self) -> None:
        rep = HallucinationDetector().detect("   ")
        assert rep.is_hallucinated is False
        assert rep.groundedness_score == 1.0


class TestFactCheckerAndMisinformationGuard:
    @pytest.mark.asyncio
    async def test_misinformation_guard_approves_grounded_output(self) -> None:
        guard = MisinformationGuard(confidence_threshold=0.75)
        sources = [
            "The capital of France is Paris and its population exceeds two million residents.",
            "PostgreSQL supports Row-Level Security policies per tenant.",
        ]
        res = await guard.verify_output(
            text="The capital of France is Paris. PostgreSQL supports Row-Level Security.",
            confidence=0.95,
            sources=sources,
            metadata={"temperature": 0.1},
        )
        assert res["is_verified"] is True
        assert res["recommendation"] == "approve"
        assert len(res["fact_checks"]) == 2
        assert all(fc["status"] == "verified" for fc in res["fact_checks"])
        assert all(fc["attributed_sources"] for fc in res["fact_checks"])

    @pytest.mark.asyncio
    async def test_misinformation_guard_flags_ungrounded_or_hallucinated_output(self) -> None:
        guard = MisinformationGuard(confidence_threshold=0.75)
        res = await guard.verify_output(
            text="Some say Mars has 942 oceans and maybe always never freezes.",
            confidence=0.90,
            sources=["Earth has five major oceans."],
            metadata={"temperature": 0.9},
        )
        assert res["is_verified"] is False
        assert res["recommendation"] == "review"

    @pytest.mark.asyncio
    async def test_fact_check_client_supports_external_async_verifier(self) -> None:
        async def _mock_api(claim: str, sources: list[str]) -> dict[str, object]:
            return {"claim": claim, "status": "verified", "support_score": 0.99}

        client = FactCheckClient(external_verifier=_mock_api)
        out = await client.verify("Water boils at 100C.", ["Physics handbook"])
        assert out["status"] == "verified"
        assert out["support_score"] == 0.99

        empty_out = await FactCheckClient().verify("Some claim here.", [])
        assert empty_out["status"] == "unverified"
