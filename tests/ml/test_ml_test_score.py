"""Google ML Test Score invariant suite for PVS ML/statistical components (OPP-10 / v7.2.0).

Implements structured ML production readiness tests inspired by Breck et al.
("The ML Test Score: A Rubric for ML Production Readiness and Technical Debt
Reduction", IEEE BigData 2017) across:
- Online RL model routing (:class:`ThompsonSamplingRouter`, :class:`ContextualBanditRouter`)
- Semantic pain-point clustering (:class:`ThemeClusterer`)
- Quasi-experimental causal outcome attribution (:class:`CausalAttributionModel`)

Covers five ML Test Score pillars:
1. Feature & Data Invariants (empty, extreme, permutation, and schema boundaries)
2. Model Learning & Convergence (regret reduction, superior arm dominance, causal recovery)
3. Determinism & Reproducibility (identical decisions under fixed RNG seeds)
4. Numerical Stability & Monotonicity (bounded probabilities, non-NaN outputs, monotonic reward)
5. ML Infrastructure & Serving SLA (atomic save/load fidelity, corrupt-state recovery, p95 latency)
"""

from __future__ import annotations

import math
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from product_value_system.discovery.insight_extractor import PainPoint, PainPointSeverity
from product_value_system.discovery.theme_clusterer import ThemeClusterer
from product_value_system.outcomes.attribution_model import (
    AttributionMethod,
    CausalAttributionModel,
)
from product_value_system.routing.bandit_router import (
    ContextualBanditRouter,
    ThompsonSamplingRouter,
)
from product_value_system.routing.types import BanditContext, ComplexityTier


def _make_pain_point(idx: int, description: str, interview_id: str) -> PainPoint:
    return PainPoint(
        description=description,
        severity=PainPointSeverity.HIGH if idx % 2 == 0 else PainPointSeverity.MEDIUM,
        frequency=1,
        quotes=[description],
        confidence=0.85,
        interview_id=interview_id,
    )


class TestBanditRouterMLTestScore:
    """ML Test Score invariants for Thompson Sampling & UCB1 contextual bandits."""

    def test_thompson_sampling_determinism_under_fixed_seed(self) -> None:
        """Identical seed + update sequence MUST produce identical routing trajectories."""
        ctx = BanditContext(complexity_tier=ComplexityTier.MEDIUM, domain="backend", hour_of_day=14)
        models = ["model-fast", "model-balanced", "model-frontier"]

        def _run_trajectory() -> list[str]:
            router = ThompsonSamplingRouter(seed=1337, epsilon_greedy_fallback=0.05)
            picks: list[str] = []
            for step in range(40):
                chosen = router.select_model(models, ctx)
                picks.append(chosen)
                reward_ok = chosen == "model-balanced" or (step % 5 == 0)
                router.update(
                    chosen,
                    ctx,
                    success=reward_ok,
                    quality_score=0.92 if reward_ok else 0.3,
                )
            return picks

        assert _run_trajectory() == _run_trajectory()

    def test_thompson_sampling_converges_to_optimal_arm_with_low_regret(self) -> None:
        """Superior arm (92% success) MUST dominate inferior arm (18% success) after warm-up."""
        rng = np.random.default_rng(2026)
        ctx = BanditContext(
            complexity_tier=ComplexityTier.COMPLEX,
            domain="security",
            hour_of_day=10,
        )
        models = ["arm-weak", "arm-medium", "arm-strong"]
        true_probs = {"arm-weak": 0.18, "arm-medium": 0.55, "arm-strong": 0.92}

        router = ThompsonSamplingRouter(
            seed=2026,
            min_samples_per_model=5,
            epsilon_greedy_fallback=0.02,
            quality_threshold=0.75,
        )

        # Warm-up + online learning loop
        late_selections: list[str] = []
        for step in range(250):
            chosen = router.select_model(models, ctx)
            if step >= 150:
                late_selections.append(chosen)
            succeeded = bool(rng.random() < true_probs[chosen])
            router.update(
                chosen,
                ctx,
                success=succeeded,
                quality_score=0.92 if succeeded else 0.25,
                oracle_reward=0.92,
            )

        strong_share = sum(1 for m in late_selections if m == "arm-strong") / len(late_selections)
        assert strong_share >= 0.75, f"Expected optimal arm share >= 75%, got {strong_share:.2%}"

        state = router.get_state(ctx, models)
        assert state["arm-strong"].success_rate > state["arm-weak"].success_rate + 0.4
        metrics = router.get_metrics()
        assert 0.0 <= metrics["mean_regret"] <= 0.45

    def test_thompson_sampling_state_persistence_and_corrupt_recovery(
        self, tmp_path: Path
    ) -> None:
        """Atomic save/load preserves posteriors exactly; corrupt JSON recovers safely."""
        ctx = BanditContext(complexity_tier=ComplexityTier.SIMPLE, domain="docs", hour_of_day=9)
        state_file = tmp_path / "bandit_state.json"
        r1 = ThompsonSamplingRouter(seed=7, state_file=state_file)
        for _ in range(12):
            r1.update("claude-haiku-4", ctx, success=True, quality_score=0.95)
        for _ in range(8):
            r1.update("gpt-3.5-turbo", ctx, success=False, quality_score=0.30)
        saved = r1.save_state()
        assert saved == state_file

        r2 = ThompsonSamplingRouter(seed=7, state_file=state_file)
        s1 = r1.get_state(ctx, ["claude-haiku-4", "gpt-3.5-turbo"])
        s2 = r2.get_state(ctx, ["claude-haiku-4", "gpt-3.5-turbo"])
        for model in ("claude-haiku-4", "gpt-3.5-turbo"):
            assert s2[model].alpha == pytest.approx(s1[model].alpha)
            assert s2[model].beta == pytest.approx(s1[model].beta)
            assert s2[model].sample_count == s1[model].sample_count

        # Corrupt state file triggers safe fallback to uniform Beta(1, 1) priors
        state_file.write_text("{corrupt-json", encoding="utf-8")
        assert r2.load_state(state_file) is False
        recovered = r2.get_state(ctx, ["claude-haiku-4"])
        assert recovered["claude-haiku-4"].alpha == pytest.approx(1.0)
        assert recovered["claude-haiku-4"].beta == pytest.approx(1.0)

    def test_contextual_ucb1_reward_monotonicity_and_serving_latency_sla(self) -> None:
        """Higher quality & lower cost/latency strictly improve UCB1 reward; p95 < 10ms."""
        router = ContextualBanditRouter(exploration_weight=0.25, cost_penalty_weight=0.3)
        high_reward = router.compute_reward(quality_score=0.95, cost_usd=0.005, latency_ms=250.0)
        low_reward = router.compute_reward(quality_score=0.40, cost_usd=0.050, latency_ms=4000.0)
        assert high_reward > low_reward
        assert math.isfinite(high_reward) and math.isfinite(low_reward)

        ctx_key = router.make_context_key("medium", "code_review")
        models = ["m-cheap-good", "m-expensive-poor"]
        for _ in range(15):
            router.record_outcome(
                ctx_key, "m-cheap-good", quality_score=0.92, cost_usd=0.004, latency_ms=300.0
            )
            router.record_outcome(
                ctx_key, "m-expensive-poor", quality_score=0.45, cost_usd=0.045, latency_ms=3500.0
            )

        latencies_ms: list[float] = []
        for _ in range(100):
            t0 = time.perf_counter()
            sel = router.select_model(ctx_key, models)
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)
            assert sel.selected_model == "m-cheap-good"

        p95_ms = float(np.percentile(latencies_ms, 95))
        assert p95_ms < 10.0, f"Bandit selection p95 latency {p95_ms:.3f}ms exceeded 10ms SLA"


class TestThemeClustererMLTestScore:
    """ML Test Score invariants for semantic pain-point clustering."""

    @pytest.mark.asyncio
    async def test_clusterer_permutation_invariance_and_empty_boundary(self) -> None:
        """Shuffling input pain points yields identical cluster structure; empty input is safe."""
        clusterer = ThemeClusterer()
        assert await clusterer.cluster_pain_points([]) == []

        points = [
            _make_pain_point(0, "Wire transfers take forever and feel too slow", "int-1"),
            _make_pain_point(1, "Payments are waiting too long with slow latency", "int-2"),
            _make_pain_point(2, "Transfer speed has severe delay and timeouts", "int-3"),
            _make_pain_point(3, "Unclear error messages when payment fails", "int-4"),
            _make_pain_point(4, "Confusing error message with broken next steps", "int-5"),
            _make_pain_point(5, "Failed checkout shows unclear bug message", "int-6"),
        ]

        themes_fwd = await clusterer.cluster_pain_points(
            points, similarity_threshold=0.55, min_samples=2, total_interviews=6
        )
        themes_rev = await clusterer.cluster_pain_points(
            list(reversed(points)), similarity_threshold=0.55, min_samples=2, total_interviews=6
        )

        assert len(themes_fwd) >= 2
        assert len(themes_fwd) == len(themes_rev)
        fwd_sets = {frozenset(t.interview_ids) for t in themes_fwd}
        rev_sets = {frozenset(t.interview_ids) for t in themes_rev}
        assert fwd_sets == rev_sets
        for theme in themes_fwd:
            assert 0.0 <= theme.prevalence_pct <= 100.0
            assert 0.0 <= theme.avg_confidence <= 1.0


class TestCausalAttributionMLTestScore:
    """ML Test Score invariants for PSM, DiD, RDD, and ITS causal estimators."""

    def test_did_recovers_known_synthetic_treatment_effect_and_is_deterministic(self) -> None:
        """DiD recovers true lift (+12.0) within 95% CI and is bit-identical across runs."""
        rng = np.random.default_rng(42)
        rows: list[dict[str, object]] = []
        true_lift = 12.0
        for group_treated in (False, True):
            for period in ("pre", "post"):
                base = 50.0 + (5.0 if group_treated else 0.0) + (3.0 if period == "post" else 0.0)
                lift = true_lift if (group_treated and period == "post") else 0.0
                for _ in range(40):
                    rows.append(
                        {
                            "used_ai_recommendation": group_treated,
                            "period": period,
                            "outcome_type": "conversion_rate",
                            "outcome_value": float(base + lift + rng.normal(0.0, 1.5)),
                        }
                    )
        df = pd.DataFrame(rows)

        model_a = CausalAttributionModel(random_seed=42, n_bootstrap=100)
        model_b = CausalAttributionModel(random_seed=42, n_bootstrap=100)
        res_a = model_a.compute_attribution("rec-did-1", df, method=AttributionMethod.DID)
        res_b = model_b.compute_attribution("rec-did-1", df, method=AttributionMethod.DID)

        assert res_a.treatment_effect == pytest.approx(res_b.treatment_effect)
        assert res_a.p_value == pytest.approx(res_b.p_value)
        assert res_a.confidence_interval[0] <= true_lift <= res_a.confidence_interval[1]
        assert res_a.is_statistically_significant(alpha=0.01)
        assert 0.0 <= res_a.p_value <= 1.0
        assert 0.0 <= res_a.attribution_confidence <= 1.0

    def test_psm_monotonic_response_and_invalid_input_guards(self) -> None:
        """Doubling the true treatment lift increases PSM estimate; degenerate input raises."""
        rng = np.random.default_rng(99)
        n = 80
        cov = rng.normal(0.0, 1.0, size=n)
        treated = rng.random(n) < (1.0 / (1.0 + np.exp(-0.5 * cov)))
        noise = rng.normal(0.0, 0.5, size=n)

        df_small = pd.DataFrame(
            {
                "used_ai_recommendation": treated,
                "company_size": cov,
                "outcome_value": 10.0 + 2.0 * cov + 3.0 * treated.astype(float) + noise,
            }
        )
        df_large = pd.DataFrame(
            {
                "used_ai_recommendation": treated,
                "company_size": cov,
                "outcome_value": 10.0 + 2.0 * cov + 9.0 * treated.astype(float) + noise,
            }
        )

        estimator = CausalAttributionModel(random_seed=99, n_bootstrap=100)
        res_small = estimator.compute_attribution("rec-small", df_small, method="psm")
        res_large = estimator.compute_attribution("rec-large", df_large, method="psm")

        assert res_large.treatment_effect > res_small.treatment_effect + 3.0
        assert math.isfinite(res_small.standard_error) and res_small.standard_error >= 0.0

        with pytest.raises(ValueError, match="non-empty"):
            estimator.compute_attribution("rec-empty", pd.DataFrame())
        with pytest.raises(ValueError, match="Unknown attribution method"):
            estimator.compute_attribution("rec-bad", df_small, method="nonexistent")
