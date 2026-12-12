"""Unit tests for RealismEvaluator, hallucination/consistency checks, and baselines (W6-01)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from product_value_system.simulation.persona_manager import Persona, PersonaManager
from product_value_system.simulation.realism_evaluator import RealismEvaluator, RealismScore
from product_value_system.simulation.scenario_runner import ScenarioSimulationResult


def _make_sim_result(
    transcript: list[dict[str, str]],
    personas: list[Persona] | None = None,
    structured_feedback: dict[str, object] | None = None,
) -> ScenarioSimulationResult:
    return ScenarioSimulationResult(
        scenario_id="realism_unit_scenario",
        personas=personas or [],
        transcript=transcript,
        structured_feedback=structured_feedback or {},
        duration_seconds=0.05,
        success=True,
    )


class TestRealismEvaluatorConfiguration:
    def test_invalid_threshold_rejected(self) -> None:
        with pytest.raises(ValueError, match="threshold"):
            RealismEvaluator(threshold=101.0)
        with pytest.raises(ValueError, match="threshold"):
            RealismEvaluator(threshold=-1.0)

    def test_custom_weights_normalized(self) -> None:
        ev = RealismEvaluator(
            threshold=75.0,
            weights={
                "response_diversity": 2.0,
                "demographic_consistency": 2.0,
                "interaction_plausibility": 4.0,
                "conversational_coherence": 2.0,
            },
        )
        assert pytest.approx(sum(ev.weights.values())) == 1.0
        assert pytest.approx(ev.weights["interaction_plausibility"]) == 0.4


class TestRealismMetrics:
    @pytest.mark.asyncio
    async def test_diverse_realistic_responses_score_high(self) -> None:
        pm = PersonaManager()
        personas = [
            await pm.load_persona("tech_savvy_millennial"),
            await pm.load_persona("retired_civil_engineer"),
            await pm.load_persona("small_bakery_owner"),
        ]
        res = _make_sim_result(
            personas=personas,
            transcript=[
                {
                    "persona_id": "tech_savvy_millennial",
                    "speaker": "Alex Mercer",
                    "content": (
                        "Because I value keyboard automation and API performance, "
                        "I would benchmark latency before integrating this assistant into CI."
                    ),
                },
                {
                    "persona_id": "retired_civil_engineer",
                    "speaker": "Arthur Pendelton",
                    "content": (
                        "For retirement planning tools, I need proven reliability, clear security "
                        "safeguards, and legible large buttons without confusing jargon."
                    ),
                },
                {
                    "persona_id": "small_bakery_owner",
                    "speaker": "Beatriz Almeida",
                    "content": (
                        "My primary concern is simple morning order planning and clear pricing "
                        "with plain onboarding guidance rather than hidden add-on fees."
                    ),
                },
            ],
        )
        ev = RealismEvaluator(threshold=70.0)
        score = await ev.evaluate(res)
        assert isinstance(score, RealismScore)
        assert score.overall_score >= 80.0
        assert score.response_diversity >= 80.0
        assert score.demographic_consistency >= 90.0
        assert score.hallucinations == []
        assert score.inconsistencies == []
        assert score.meets_threshold is True
        assert len(score.examples["good"]) >= 1
        assert "No real user baseline supplied" in score.warnings[0]

    @pytest.mark.asyncio
    async def test_identical_parroted_responses_penalize_diversity_and_coherence(self) -> None:
        res = _make_sim_result(
            transcript=[
                {"speaker": "User A", "content": "I like this product very much."},
                {"speaker": "User B", "content": "I like this product very much."},
                {"speaker": "User C", "content": "I like this product very much."},
            ]
        )
        score = await RealismEvaluator().evaluate(res)
        assert score.response_diversity < 40.0
        assert score.conversational_coherence <= 55.0

    @pytest.mark.asyncio
    async def test_out_of_character_slang_and_age_mismatch_flagged(self) -> None:
        pm = PersonaManager()
        senior = await pm.load_persona("retired_civil_engineer")
        res = _make_sim_result(
            personas=[senior],
            transcript=[
                {
                    "persona_id": senior.id,
                    "speaker": senior.name,
                    "content": "Bruh this slaps no cap fr fr and I am 22 years old!",
                }
            ],
        )
        score = await RealismEvaluator().evaluate(res)
        assert score.demographic_consistency < 50.0
        assert len(score.inconsistencies) == 2
        assert any("out-of-character slang" in msg for msg in score.inconsistencies)
        assert any("claimed age 22" in msg for msg in score.inconsistencies)

    @pytest.mark.asyncio
    async def test_hallucination_and_prompt_leak_detection_with_zero_fp(self) -> None:
        ev = RealismEvaluator()
        # 20 realistic responses should yield 0 hallucinations
        realistic = [
            (
                f"Persona feedback #{i}: Clear workflow value, "
                "though I need better CSV export reliability."
            )
            for i in range(20)
        ]
        assert ev._detect_hallucinations(realistic) == []

        # Hallucinated + leaked responses should be caught and penalized
        bad = _make_sim_result(
            transcript=[
                {
                    "speaker": "BuggyBot",
                    "content": (
                        "As an AI language model, this app grants time travel "
                        "and 1000% guaranteed free unlimited money."
                    ),
                },
                {
                    "speaker": "BuggyBot2",
                    "content": "It runs teleportation without electricity or device.",
                },
            ]
        )
        score = await ev.evaluate(bad)
        assert len(score.hallucinations) >= 4
        assert score.interaction_plausibility < 40.0
        assert len(score.examples["poor"]) >= 1

    @pytest.mark.asyncio
    async def test_same_speaker_contradiction_detected(self) -> None:
        res = _make_sim_result(
            transcript=[
                {
                    "persona_id": "p1",
                    "speaker": "Alex",
                    "content": "I love this feature because it is intuitive and helpful.",
                },
                {
                    "persona_id": "p1",
                    "speaker": "Alex",
                    "content": "I completely hate this feature because it is broken and confusing.",
                },
            ]
        )
        score = await RealismEvaluator().evaluate(res)
        assert any("contradicted earlier stance" in inc for inc in score.inconsistencies)
        assert score.conversational_coherence < 70.0


class TestBaselineComparisonAndGracefulDegradation:
    def test_compare_to_baseline_aligned_vs_skewed_and_empty(self) -> None:
        ev = RealismEvaluator()
        empty = ev.compare_to_baseline([], ["helpful tool"])
        assert empty["kl_divergence"] == 1.0
        assert empty["sentiment_alignment"] == 0.0

        synth = [
            "Helpful and clear workflow saving weekly hours.",
            "Valuable and intuitive design I would adopt.",
            "I would pilot this with my team next month.",
            "My main concern is expensive pricing risk.",
        ]
        real_aligned = [
            "Great helpful assistant with clear onboarding.",
            "Useful and efficient tool for daily reports.",
            "We need to review audit policies before deciding.",
            "Worried about friction and confusing billing tiers.",
        ]
        aligned = ev.compare_to_baseline(synth, real_aligned)
        assert aligned["kl_divergence"] < 0.05
        assert aligned["sentiment_alignment"] >= 0.95

        real_opposite = [
            "Terrible broken slow interface with confusing risk.",
            "Hate the expensive friction and difficult setup.",
            "Worried and hesitant about every barrier here.",
            "Confusing slow broken tool with terrible pricing.",
        ]
        skewed = ev.compare_to_baseline(synth, real_opposite)
        assert skewed["kl_divergence"] > 1.0
        assert skewed["sentiment_alignment"] < 0.5

    @pytest.mark.asyncio
    async def test_structured_feedback_fallback_and_empty_baseline_warning(self) -> None:
        ev = RealismEvaluator()
        res = _make_sim_result(
            transcript=[],
            structured_feedback={
                "responses": [
                    "Clear and valuable summary workflow because it removes manual copy-paste.",
                    "My concern is transparent pricing and reliable exports for small teams.",
                ]
            },
        )
        score = await ev.evaluate(res, real_user_baseline={"responses": []})
        assert score.overall_score > 60.0
        assert any("contained no responses" in w for w in score.warnings)

    @pytest.mark.asyncio
    async def test_evaluate_handles_unexpected_exception_gracefully(self) -> None:
        class _BrokenResult:
            @property
            def transcript(self) -> list[dict[str, str]]:
                raise RuntimeError("corrupted transcript storage")

        score = await RealismEvaluator().evaluate(_BrokenResult())
        assert score.overall_score == 0.0
        assert score.meets_threshold is False
        assert any("Realism evaluation failed" in w for w in score.warnings)

    @pytest.mark.asyncio
    async def test_evaluate_batch_and_generate_markdown_report(self) -> None:
        ev = RealismEvaluator(threshold=70.0)
        assert "No simulation runs evaluated" in ev.generate_report([])

        sim_a = _make_sim_result(
            transcript=[
                {
                    "speaker": "A",
                    "content": "Valuable and clear onboarding because it explains every step.",
                },
                {
                    "speaker": "B",
                    "content": "My concern is predictable pricing and reliable CSV exports.",
                },
            ]
        )
        sim_b = SimpleNamespace(
            transcript=[{"speaker": "C", "content": "ok"}],
            personas=[],
            structured_feedback={},
        )
        scores = await ev.evaluate_batch(
            [sim_a, sim_b], real_user_baselines=[["Helpful clear steps."], None]
        )
        assert len(scores) == 2
        assert scores[0].baseline_comparison is not None
        assert scores[1].baseline_comparison is None
        assert "overall_score" in scores[0].to_dict()

        report = ev.generate_report(scores)
        assert "# Simulation Realism Report" in report
        assert "| #1 |" in report
        assert "| #2 |" in report
        assert "High-Realism Examples" in report
