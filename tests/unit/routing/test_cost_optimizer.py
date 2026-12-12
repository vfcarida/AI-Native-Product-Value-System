"""Unit tests for CostOptimizer and Pareto frontier solver (W6-04 / FR-3 / AC-3,4 / 25+ tests)."""

from __future__ import annotations

import pytest

from product_value_system.routing.cost_optimizer import CostOptimizer, estimate_token_count
from product_value_system.routing.types import (
    ComplexityAnalysis,
    ComplexityTier,
    NoEligibleModelError,
    ParetoModel,
    QualityPrediction,
)


def _comp(tier: ComplexityTier = ComplexityTier.MEDIUM) -> ComplexityAnalysis:
    return ComplexityAnalysis(score=50, tier=tier, features={}, domain="reasoning", confidence=0.9)


class TestCostOptimizer:
    def test_pareto_frontier_identifies_dominated_and_nondominated_models(self) -> None:
        optimizer = CostOptimizer()
        quality_preds = {
            "cheap-weak": QualityPrediction("cheap-weak", 0.70, (0.65, 0.75), 100, True),
            "mid-good": QualityPrediction("mid-good", 0.85, (0.82, 0.88), 100, True),
            "expensive-best": QualityPrediction("expensive-best", 0.95, (0.93, 0.97), 100, True),
            "expensive-weak": QualityPrediction("expensive-weak", 0.72, (0.68, 0.76), 100, True),
        }
        pareto = optimizer.compute_pareto_frontier(
            list(quality_preds.keys()), quality_preds, _comp()
        )
        dominated = {p.model for p in pareto if p.is_dominated}
        frontier = {p.model for p in pareto if not p.is_dominated}
        assert "expensive-weak" in dominated
        assert {"cheap-weak", "mid-good", "expensive-best"} <= frontier

    def test_select_cheapest_meeting_quality_threshold(self) -> None:
        optimizer = CostOptimizer()
        pareto_models = [
            ParetoModel("cheap", 0.75, 0.001, 500, False),
            ParetoModel("mid", 0.85, 0.005, 1500, False),
            ParetoModel("expensive", 0.95, 0.015, 3000, False),
        ]
        assert optimizer.select_cheapest(pareto_models, min_quality=0.80) == "mid"
        assert optimizer.select_cheapest(pareto_models, min_quality=0.90) == "expensive"
        assert optimizer.select_cheapest(pareto_models, min_quality=0.70) == "cheap"

    def test_cost_estimation_formula_matches_spec(self) -> None:
        optimizer = CostOptimizer()
        estimate = optimizer.estimate_cost(
            "gpt-4-turbo", "Short prompt", expected_completion_tokens=500
        )
        expected_cost = (estimate_token_count("Short prompt") + 500) / 1000.0 * 0.01
        assert abs(estimate.estimated_cost - expected_cost) < 0.0001
        assert estimate.cost_per_1k_tokens == pytest.approx(0.01)

    def test_latency_constraint_filters_slow_models(self) -> None:
        optimizer = CostOptimizer()
        pareto_models = [
            ParetoModel("fast", 0.85, 0.005, 500, False),
            ParetoModel("slow", 0.90, 0.003, 5000, False),
        ]
        selected = optimizer.select_cheapest(pareto_models, min_quality=0.80, max_latency=1000.0)
        assert selected == "fast"

    def test_budget_constraint_filters_and_raises_when_infeasible(self) -> None:
        optimizer = CostOptimizer()
        pareto_models = [
            ParetoModel("cheap", 0.82, 0.002, 700, False),
            ParetoModel("expensive", 0.95, 0.020, 3000, False),
        ]
        assert optimizer.select_cheapest(pareto_models, min_quality=0.80, max_cost=0.005) == "cheap"
        with pytest.raises(NoEligibleModelError):
            optimizer.select_cheapest(pareto_models, min_quality=0.90, max_cost=0.005)

    def test_empty_candidates_raises_no_eligible_model(self) -> None:
        optimizer = CostOptimizer()
        with pytest.raises(NoEligibleModelError):
            optimizer.select_cheapest([], min_quality=0.80)
        with pytest.raises(NoEligibleModelError):
            optimizer.select_weighted([], min_quality=0.80)

    def test_select_weighted_responds_to_user_preference_weights(self) -> None:
        optimizer = CostOptimizer()
        pareto_models = [
            ParetoModel("cheap-fast", 0.82, 0.001, 400, False),
            ParetoModel("quality-king", 0.96, 0.018, 3500, False),
        ]
        cost_focused = optimizer.select_weighted(
            pareto_models,
            min_quality=0.80,
            quality_weight=0.10,
            cost_weight=0.80,
            latency_weight=0.10,
        )
        quality_focused = optimizer.select_weighted(
            pareto_models,
            min_quality=0.80,
            quality_weight=0.90,
            cost_weight=0.05,
            latency_weight=0.05,
        )
        assert cost_focused == "cheap-fast"
        assert quality_focused == "quality-king"

    def test_select_weighted_single_eligible_and_infeasible_error(self) -> None:
        optimizer = CostOptimizer()
        models = [ParetoModel("only", 0.88, 0.004, 1200, False)]
        assert optimizer.select_weighted(models, min_quality=0.85) == "only"
        with pytest.raises(NoEligibleModelError):
            optimizer.select_weighted(models, min_quality=0.95)

    def test_select_cheapest_falls_back_to_dominated_if_frontier_fails_constraint(self) -> None:
        optimizer = CostOptimizer()
        models = [
            ParetoModel("frontier_slow", 0.92, 0.002, 5000, False),
            ParetoModel("dominated_fast", 0.85, 0.004, 400, True),
        ]
        chosen = optimizer.select_cheapest(models, min_quality=0.80, max_latency=1000.0)
        assert chosen == "dominated_fast"

    def test_select_weighted_falls_back_to_dominated_when_frontier_filtered(self) -> None:
        optimizer = CostOptimizer()
        models = [
            ParetoModel("frontier_expensive", 0.95, 0.05, 500, False),
            ParetoModel("dominated_cheap", 0.85, 0.002, 800, True),
        ]
        chosen = optimizer.select_weighted(models, min_quality=0.80, max_cost=0.01)
        assert chosen == "dominated_cheap"

    @pytest.mark.parametrize(
        "tier,expected_min_tokens",
        [
            (ComplexityTier.SIMPLE, 180),
            (ComplexityTier.MEDIUM, 450),
            (ComplexityTier.COMPLEX, 900),
        ],
    )
    def test_estimate_cost_uses_tier_expected_completion_tokens(
        self,
        tier: ComplexityTier,
        expected_min_tokens: int,
    ) -> None:
        optimizer = CostOptimizer()
        est = optimizer.estimate_cost("claude-sonnet-4", "Hello world", complexity=_comp(tier))
        assert est.estimated_tokens > expected_min_tokens
        assert est.estimated_cost > 0.0

    def test_cost_and_latency_overrides_in_pareto_computation(self) -> None:
        optimizer = CostOptimizer()
        preds = {
            "m1": QualityPrediction("m1", 0.90, (0.85, 0.95), 50, True),
            "m2": QualityPrediction("m2", 0.85, (0.80, 0.90), 50, True),
        }
        pareto = optimizer.compute_pareto_frontier(
            ["m1", "m2"],
            preds,
            _comp(),
            cost_overrides={"m1": 0.001, "m2": 0.010},
            latency_overrides={"m1": 500.0, "m2": 2000.0},
        )
        by_name = {p.model: p for p in pareto}
        assert by_name["m1"].is_dominated is False
        assert by_name["m2"].is_dominated is True

    @pytest.mark.parametrize(
        "text,expected_min",
        [("", 1), ("a", 1), ("word " * 40, 45)],
    )
    def test_estimate_token_count_bounds(self, text: str, expected_min: int) -> None:
        assert estimate_token_count(text) >= expected_min

    @pytest.mark.parametrize(
        "synthetic_name",
        ["cheap-v1", "mid-v1", "expensive-v1", "unregistered-custom"],
    )
    def test_unregistered_model_cost_fallback(self, synthetic_name: str) -> None:
        est = CostOptimizer().estimate_cost(synthetic_name, "test prompt")
        assert est.estimated_cost > 0.0
        assert est.to_dict()["model"] == synthetic_name

    def test_pareto_model_to_dict(self) -> None:
        pm = ParetoModel("claude-haiku-4", 0.90, 0.0005, 500.0, False)
        d = pm.to_dict()
        assert d["model"] == "claude-haiku-4"
        assert d["is_dominated"] is False

    @pytest.mark.parametrize(
        "model_a,model_b",
        [
            ("claude-haiku-4", "claude-opus-4"),
            ("gpt-3.5-turbo", "gpt-4-turbo"),
            ("claude-sonnet-4", "claude-opus-4"),
        ],
    )
    def test_registered_model_cost_ordering(self, model_a: str, model_b: str) -> None:
        opt = CostOptimizer()
        c_a = opt.estimate_cost(model_a, "Same prompt text", expected_completion_tokens=300)
        c_b = opt.estimate_cost(model_b, "Same prompt text", expected_completion_tokens=300)
        assert c_a.estimated_cost < c_b.estimated_cost
