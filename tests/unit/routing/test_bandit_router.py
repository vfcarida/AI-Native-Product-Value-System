"""Unit tests for ThompsonSamplingRouter & EVO-P3-11 bandit coexistence (W6-04 / 30+ tests)."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from product_value_system.routing.bandit_router import (
    ContextualBanditRouter,
    ThompsonSamplingRouter,
)
from product_value_system.routing.types import BanditContext, ComplexityTier


class TestThompsonSamplingRouter:
    def test_initialization_uses_uniform_beta_priors(self) -> None:
        router = ThompsonSamplingRouter(seed=7)
        ctx = BanditContext(ComplexityTier.SIMPLE, "coding", 10)
        state = router.get_state(ctx)
        assert len(state) >= 5
        for model_state in state.values():
            assert model_state.alpha == 1.0
            assert model_state.beta == 1.0
            assert model_state.sample_count == 0
            assert model_state.success_rate == pytest.approx(0.5)

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"alpha_prior": 0.0},
            {"beta_prior": -1.0},
            {"quality_threshold": 1.5},
            {"min_samples_per_model": -1},
            {"epsilon_greedy_fallback": 1.2},
        ],
    )
    def test_invalid_hyperparameters_raise_value_error(self, kwargs: dict[str, object]) -> None:
        with pytest.raises(ValueError):
            ThompsonSamplingRouter(**kwargs)  # type: ignore[arg-type]

    def test_invalid_bandit_context_hour_rejected(self) -> None:
        with pytest.raises(ValueError, match="hour_of_day"):
            BanditContext(ComplexityTier.SIMPLE, "coding", 24)
        with pytest.raises(ValueError, match="hour_of_day"):
            BanditContext(ComplexityTier.SIMPLE, "coding", -1)

    def test_empty_models_rejected(self) -> None:
        router = ThompsonSamplingRouter(seed=1)
        ctx = BanditContext(ComplexityTier.SIMPLE, "coding", 10)
        with pytest.raises(ValueError, match="must not be empty"):
            router.select_model([], ctx)

    def test_cold_start_exploration_enforces_min_samples_per_model(self) -> None:
        router = ThompsonSamplingRouter(
            min_samples_per_model=10, epsilon_greedy_fallback=0.0, seed=42
        )
        ctx = BanditContext(ComplexityTier.MEDIUM, "reasoning", 14)
        models = ["model-a", "model-b", "model-c"]

        selections = []
        for _ in range(30):
            chosen = router.select_model(models, ctx)
            selections.append(chosen)
            router.update(chosen, ctx, success=True)

        counts = Counter(selections)
        assert all(counts[m] >= 10 for m in models)

    def test_exploitation_selects_best_model_over_80_percent_after_learning(self) -> None:
        router = ThompsonSamplingRouter(
            min_samples_per_model=0, epsilon_greedy_fallback=0.02, seed=42
        )
        ctx = BanditContext(ComplexityTier.SIMPLE, "extraction", 9)
        models = ["good-model", "bad-model"]

        for _ in range(100):
            router.update("good-model", ctx, success=True)
        for _ in range(10):
            router.update("good-model", ctx, success=False)
        for _ in range(30):
            router.update("bad-model", ctx, success=True)
        for _ in range(70):
            router.update("bad-model", ctx, success=False)

        selections = [router.select_model(models, ctx) for _ in range(200)]
        assert selections.count("good-model") / 200 > 0.90

    def test_contextual_bandit_learns_distinct_winners_per_context(self) -> None:
        router = ThompsonSamplingRouter(epsilon_greedy_fallback=0.0, seed=123)
        ctx_a = BanditContext(ComplexityTier.SIMPLE, "coding", 10)
        ctx_b = BanditContext(ComplexityTier.COMPLEX, "math", 15)

        for _ in range(60):
            router.update("model-x", ctx_a, success=True)
            router.update("model-y", ctx_a, success=False)
            router.update("model-y", ctx_b, success=True)
            router.update("model-x", ctx_b, success=False)

        models = ["model-x", "model-y"]
        sel_a = [router.select_model(models, ctx_a) for _ in range(60)]
        sel_b = [router.select_model(models, ctx_b) for _ in range(60)]

        assert sel_a.count("model-x") > sel_a.count("model-y")
        assert sel_b.count("model-y") > sel_b.count("model-x")

    def test_hour_of_day_context_partitioning(self) -> None:
        router = ThompsonSamplingRouter(
            include_hour_in_context=True, epsilon_greedy_fallback=0.0, seed=9
        )
        morning = BanditContext(ComplexityTier.MEDIUM, "reasoning", 9)
        night = BanditContext(ComplexityTier.MEDIUM, "reasoning", 22)

        for _ in range(40):
            router.update("fast-m", morning, success=True)
            router.update("slow-m", morning, success=False)
            router.update("slow-m", night, success=True)
            router.update("fast-m", night, success=False)

        assert morning.bucket_key(include_hour=True) != night.bucket_key(include_hour=True)
        assert router.get_state(morning)["fast-m"].success_rate > 0.9
        assert router.get_state(night)["slow-m"].success_rate > 0.9

    def test_quality_score_below_threshold_counts_as_failure(self) -> None:
        router = ThompsonSamplingRouter(quality_threshold=0.80, seed=1)
        ctx = BanditContext(ComplexityTier.MEDIUM, "coding", 12)
        st1 = router.update("m1", ctx, success=True, quality_score=0.65)
        assert st1.alpha == 1.0
        assert st1.beta == 2.0
        st2 = router.update("m1", ctx, success=True, quality_score=0.92)
        assert st2.alpha == 2.0
        assert st2.beta == 2.0

    def test_state_persistence_save_load_and_corrupt_recovery(self, tmp_path: Path) -> None:
        state_path = tmp_path / "bandit_state.json"
        ctx = BanditContext(ComplexityTier.MEDIUM, "reasoning", 12)

        r1 = ThompsonSamplingRouter(state_file=state_path, seed=42)
        for _ in range(25):
            r1.update("claude-sonnet-4", ctx, success=True, quality_score=0.9)
        for _ in range(5):
            r1.update("claude-sonnet-4", ctx, success=False, quality_score=0.4)
        saved = r1.save_state()
        assert saved.is_file()

        # Reload into fresh router instance
        r2 = ThompsonSamplingRouter(state_file=state_path, seed=42)
        st = r2.get_state(ctx)["claude-sonnet-4"]
        assert st.alpha == 26.0
        assert st.beta == 6.0
        assert st.sample_count == 30

        # Corrupt JSON recovers safely to uniform priors (EH-1.4)
        state_path.write_text("{broken json", encoding="utf-8")
        assert r2.load_state(state_path) is False
        st_reset = r2.get_state(ctx)["claude-sonnet-4"]
        assert st_reset.alpha == 1.0 and st_reset.beta == 1.0

    def test_save_state_without_path_raises_and_load_missing_returns_false(
        self, tmp_path: Path
    ) -> None:
        router = ThompsonSamplingRouter()
        with pytest.raises(ValueError, match="No state_file"):
            router.save_state()
        assert router.load_state(tmp_path / "missing.json") is False

    def test_load_state_rejects_non_positive_beta_values(self, tmp_path: Path) -> None:
        bad = tmp_path / "bad_beta.json"
        bad.write_text(
            '{"posteriors": {"simple:coding": {"m1": {"alpha": -5, "beta": 1}}}}',
            encoding="utf-8",
        )
        router = ThompsonSamplingRouter()
        assert router.load_state(bad) is False

    def test_reset_single_context_and_global(self) -> None:
        router = ThompsonSamplingRouter(seed=1)
        ctx1 = BanditContext(ComplexityTier.SIMPLE, "coding", 10)
        ctx2 = BanditContext(ComplexityTier.COMPLEX, "math", 11)
        router.update("m1", ctx1, success=True)
        router.update("m1", ctx2, success=True)

        router.reset(ctx1)
        assert router.get_state(ctx1, ["m1"])["m1"].sample_count == 0
        assert router.get_state(ctx2, ["m1"])["m1"].sample_count == 1

        router.reset()
        assert router.get_state(ctx2, ["m1"])["m1"].sample_count == 0

    def test_epsilon_greedy_fallback_forces_exploration(self) -> None:
        router = ThompsonSamplingRouter(epsilon_greedy_fallback=1.0, seed=42)
        ctx = BanditContext(ComplexityTier.SIMPLE, "extraction", 8)
        for _ in range(50):
            router.update("winner", ctx, success=True)
            router.update("loser", ctx, success=False)
        picks = [router.select_model(["winner", "loser"], ctx) for _ in range(60)]
        assert "loser" in picks
        assert router.get_metrics()["exploration_rate"] == pytest.approx(1.0)

    def test_convergence_within_1000_requests_exceeds_80_percent_optimal(self) -> None:
        """AR-3.5 / AC-15: Thompson Sampling converges to >80% optimal within 1,000 requests."""
        import numpy as np

        rng = np.random.default_rng(2026)
        router = ThompsonSamplingRouter(
            min_samples_per_model=15, epsilon_greedy_fallback=0.02, seed=2026
        )
        ctx = BanditContext(ComplexityTier.MEDIUM, "coding", 10)
        true_probs = {"claude-haiku-4": 0.55, "claude-sonnet-4": 0.92, "gpt-3.5-turbo": 0.65}
        models = list(true_probs.keys())

        last_200: list[str] = []
        for step in range(1000):
            chosen = router.select_model(models, ctx)
            success = bool(rng.random() < true_probs[chosen])
            router.update(
                chosen,
                ctx,
                success=success,
                oracle_reward=max(true_probs.values()),
            )
            if step >= 800:
                last_200.append(chosen)

        optimal_rate = last_200.count("claude-sonnet-4") / len(last_200)
        assert optimal_rate > 0.85
        metrics = router.get_metrics()
        assert metrics["total_selections"] == 1000
        assert metrics["mean_regret"] < 0.25

    @pytest.mark.parametrize("n_updates", [1, 5, 10, 25, 50])
    def test_posterior_mean_tracks_true_bernoulli_rate(self, n_updates: int) -> None:
        router = ThompsonSamplingRouter(seed=1)
        ctx = BanditContext(ComplexityTier.SIMPLE, "extraction", 12)
        for i in range(n_updates):
            router.update("m", ctx, success=(i % 2 == 0))
        st = router.get_state(ctx, ["m"])["m"]
        assert st.sample_count == n_updates
        assert 0.3 <= st.success_rate <= 0.7
        assert st.to_dict()["sample_count"] == n_updates

    @pytest.mark.parametrize(
        "tier",
        [ComplexityTier.SIMPLE, ComplexityTier.MEDIUM, ComplexityTier.COMPLEX],
    )
    def test_evo_p3_11_contextual_bandit_router_remains_compatible(
        self, tier: ComplexityTier
    ) -> None:
        ucb = ContextualBanditRouter()
        key = ucb.make_context_key(tier.value, "coding")
        sel = ucb.select_model(key, ["m1", "m2"])
        assert sel.selected_model == "m1"
        ucb.record_outcome(key, "m1", quality_score=0.9, cost_usd=0.002)
        assert key in ucb.get_stats()
