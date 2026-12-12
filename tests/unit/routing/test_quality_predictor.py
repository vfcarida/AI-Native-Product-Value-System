"""Unit tests for QualityPredictor (W6-04 / FR-2 / AC-2 / 25+ tests)."""

from __future__ import annotations

import pytest

from product_value_system.routing.model_registry import ModelRegistry
from product_value_system.routing.quality_predictor import QualityPredictor
from product_value_system.routing.types import ComplexityAnalysis, ComplexityTier


def _comp(
    score: float,
    tier: ComplexityTier,
    domain: str = "reasoning",
) -> ComplexityAnalysis:
    return ComplexityAnalysis(
        score=score, tier=tier, features={}, domain=domain, confidence=0.9
    )


class TestQualityPredictor:
    def test_quality_prediction_simple_task(self) -> None:
        predictor = QualityPredictor()
        complexity = _comp(20, ComplexityTier.SIMPLE, "extraction")
        gpt35_pred = predictor.predict("gpt-3.5-turbo", complexity, min_quality=0.80)
        assert gpt35_pred.predicted_quality >= 0.80
        assert gpt35_pred.meets_threshold is True

    def test_quality_prediction_complex_task_filters_weak_models(self) -> None:
        predictor = QualityPredictor()
        complexity = _comp(85, ComplexityTier.COMPLEX, "reasoning")

        gpt35_pred = predictor.predict("gpt-3.5-turbo", complexity, min_quality=0.85)
        assert gpt35_pred.meets_threshold is False

        haiku_pred = predictor.predict("claude-haiku-4", complexity, min_quality=0.85)
        assert haiku_pred.meets_threshold is False

        gpt4_pred = predictor.predict("gpt-4-turbo", complexity, min_quality=0.85)
        assert gpt4_pred.meets_threshold is True

        opus_pred = predictor.predict("claude-opus-4", complexity, min_quality=0.85)
        assert opus_pred.meets_threshold is True

    def test_quality_history_update_adapts_predictions(self) -> None:
        predictor = QualityPredictor()
        for _ in range(15):
            predictor.update_history("gpt-3.5-turbo", ComplexityTier.SIMPLE, "coding", 0.75)

        pred = predictor.predict("gpt-3.5-turbo", _comp(20, ComplexityTier.SIMPLE, "coding"))
        assert abs(pred.predicted_quality - 0.75) < 0.05
        assert pred.sample_size >= 15

    def test_confidence_intervals_wider_for_cold_start_models(self) -> None:
        predictor = QualityPredictor()
        complexity = _comp(50, ComplexityTier.MEDIUM, "reasoning")

        pred_cold = predictor.predict("brand-new-model", complexity)
        ci_cold = pred_cold.confidence_interval[1] - pred_cold.confidence_interval[0]

        pred_est = predictor.predict("gpt-4-turbo", complexity)
        ci_est = pred_est.confidence_interval[1] - pred_est.confidence_interval[0]

        assert pred_cold.sample_size == 0
        assert pred_est.sample_size > 0
        assert ci_cold > ci_est

    def test_confidence_interval_narrows_with_more_observations(self) -> None:
        predictor = QualityPredictor()
        comp = _comp(50, ComplexityTier.MEDIUM, "coding")
        before = predictor.predict("unknown-m", comp)
        width_before = before.confidence_interval[1] - before.confidence_interval[0]

        for _ in range(40):
            predictor.update_history("unknown-m", ComplexityTier.MEDIUM, "coding", 0.86)

        after = predictor.predict("unknown-m", comp)
        width_after = after.confidence_interval[1] - after.confidence_interval[0]
        assert width_after < width_before
        assert abs(after.predicted_quality - 0.86) < 0.05

    @pytest.mark.parametrize(
        "domain",
        ["coding", "math", "reasoning", "creative", "extraction", "general"],
    )
    def test_frontier_models_meet_quality_across_all_domains(self, domain: str) -> None:
        predictor = QualityPredictor()
        comp = _comp(80, ComplexityTier.COMPLEX, domain)
        pred = predictor.predict("claude-opus-4", comp, min_quality=0.85)
        assert pred.meets_threshold is True
        assert 0.85 <= pred.predicted_quality <= 1.0

    @pytest.mark.parametrize(
        "tier,domain,expected_min",
        [
            (ComplexityTier.SIMPLE, "creative", 0.75),
            (ComplexityTier.SIMPLE, "math", 0.90),
            (ComplexityTier.MEDIUM, "coding", 0.85),
            (ComplexityTier.COMPLEX, "reasoning", 0.85),
            (ComplexityTier.MEDIUM, "general", 0.80),
        ],
    )
    def test_resolve_min_quality_policy_precedence(
        self,
        tier: ComplexityTier,
        domain: str,
        expected_min: float,
    ) -> None:
        predictor = QualityPredictor()
        comp = _comp(50, tier, domain)
        assert predictor.resolve_min_quality(comp) == pytest.approx(expected_min)
        assert predictor.resolve_min_quality(comp, explicit_min_quality=0.93) == pytest.approx(0.93)

    def test_predict_batch_returns_all_candidates(self) -> None:
        registry = ModelRegistry()
        predictor = QualityPredictor(model_registry=registry)
        models = [m.name for m in registry.get_all_enabled_models()]
        batch = predictor.predict_batch(
            models, _comp(20, ComplexityTier.SIMPLE, "extraction"), min_quality=0.80
        )
        assert set(batch.keys()) == set(models)
        assert all(p.predicted_quality >= 0.80 for p in batch.values())

    def test_medium_tier_gap_and_hard_domain_penalty(self) -> None:
        predictor = QualityPredictor()
        simple_math = predictor.predict(
            "claude-haiku-4", _comp(20, ComplexityTier.SIMPLE, "math")
        )
        complex_math = predictor.predict(
            "claude-haiku-4", _comp(90, ComplexityTier.COMPLEX, "math")
        )
        assert complex_math.predicted_quality < simple_math.predicted_quality - 0.15

    def test_quality_clamping_and_history_summary_export(self) -> None:
        predictor = QualityPredictor()
        predictor.update_history("gpt-4-turbo", ComplexityTier.COMPLEX, "coding", 1.5)
        predictor.update_history("gpt-4-turbo", ComplexityTier.COMPLEX, "coding", -0.5)
        summary = predictor.get_history_summary()
        assert "gpt-4-turbo:complex:coding" in summary
        assert summary["gpt-4-turbo:complex:coding"]["samples"] == 2
        assert summary["gpt-4-turbo:complex:coding"]["mean_quality"] == pytest.approx(0.5)

    def test_prediction_to_dict_and_bounds(self) -> None:
        pred = QualityPredictor().predict(
            "claude-sonnet-4", _comp(50, ComplexityTier.MEDIUM, "coding")
        )
        data = pred.to_dict()
        assert 0.0 <= data["confidence_interval"][0] <= data["predicted_quality"]
        assert data["predicted_quality"] <= data["confidence_interval"][1] <= 1.0

    @pytest.mark.parametrize("model_name", ["claude-haiku-4", "gpt-3.5-turbo", "claude-sonnet-4"])
    def test_simple_extraction_meets_085_threshold_for_fast_models(self, model_name: str) -> None:
        pred = QualityPredictor().predict(
            model_name, _comp(15, ComplexityTier.SIMPLE, "extraction"), min_quality=0.85
        )
        assert pred.meets_threshold is True

    def test_resolve_min_quality_fallbacks_without_domain_or_tier_rules(self) -> None:
        predictor = QualityPredictor(
            domain_requirements={},
            complexity_requirements={},
            default_min_quality=0.77,
        )
        assert predictor.resolve_min_quality(_comp(50, ComplexityTier.MEDIUM, "unknown")) == 0.77

        dom_only = QualityPredictor(
            domain_requirements={"legal": 0.92},
            complexity_requirements={},
        )
        assert dom_only.resolve_min_quality(_comp(50, ComplexityTier.MEDIUM, "legal")) == 0.92
