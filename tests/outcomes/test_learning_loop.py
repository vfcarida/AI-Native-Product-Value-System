"""Unit tests for Closed-Loop Learning System, Pattern Extraction, and Auto-Tuning (W7-03)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from product_value_system.outcomes import AttributionResult, LearningLoopSystem


def _make_attr(
    rec_id: str,
    *,
    effect: float = 0.12,
    p_value: float = 0.01,
    confidence: float = 0.86,
    measured_at: datetime | None = None,
    outcome_type: str = "product_launch",
) -> AttributionResult:
    return AttributionResult(
        recommendation_id=rec_id,
        outcome_type=outcome_type,
        treatment_effect=effect,
        confidence_interval=(effect - 0.04, effect + 0.04),
        p_value=p_value,
        attribution_confidence=confidence,
        attribution_method="propensity_score_matching",
        baseline_outcome=0.65,
        actual_outcome=0.65 + effect,
        counterfactual_outcome=0.65,
        measurement_date=measured_at or datetime(2026, 3, 1, tzinfo=UTC),
        sample_size=40,
        notes="synthetic test attribution",
    )


class TestLearningLoopSystem:
    """Validate feedback ingestion, polarity handling, auto-tuning, and <7-day cycle SLA."""

    def test_ingests_successful_outcome_and_extracts_success_patterns(self) -> None:
        loop = LearningLoopSystem()
        measured = datetime(2026, 3, 1, 10, 0, tzinfo=UTC)
        ingested = measured + timedelta(hours=18)

        fb = loop.ingest_outcome_feedback(
            _make_attr("rec-s1", effect=0.14, p_value=0.004, confidence=0.88, measured_at=measured),
            {
                "recommendation_type": "value_chain_strategy",
                "prompt": "A" * 520,
                "context": ["c1", "c2", "c3", "c4", "c5", "c6"],
                "temperature": 0.35,
                "output": "Ship checkout v2 targeting 78% launch completion and +12% KPI lift.",
                "model_name": "claude-3-5-sonnet",
            },
            ingested_at=ingested,
        )

        assert fb.outcome_success is True
        assert fb.cycle_time_hours == pytest.approx(18.0)
        p_types = {p["type"] for p in fb.successful_patterns}
        assert {
            "prompt_length",
            "context_depth",
            "low_temperature",
            "metric_specificity",
            "high_confidence_signal",
        }.issubset(p_types)
        assert len(fb.suggested_improvements) >= 3

    def test_respects_lower_is_better_polarity_for_defect_reduction(self) -> None:
        loop = LearningLoopSystem()
        # Negative treatment effect on defect rate means FEWER defects -> SUCCESS!
        fb_good = loop.ingest_outcome_feedback(
            _make_attr("rec-def-ok", effect=-0.95, p_value=0.002, confidence=0.84),
            {
                "recommendation_type": "testing_strategy",
                "prompt": "X" * 450,
                "context": ["a", "b", "c", "d", "e"],
                "temperature": 0.3,
                "output": "Target <1.5 defects per 1k LOC.",
            },
        )
        assert fb_good.outcome_success is True

        # Positive treatment effect on defect rate means MORE defects -> FAILURE!
        fb_bad = loop.ingest_outcome_feedback(
            _make_attr("rec-def-bad", effect=0.60, p_value=0.01, confidence=0.82),
            {
                "recommendation_type": "testing_strategy",
                "prompt": "short",
                "context": [],
                "temperature": 0.9,
                "output": "Maybe add tests.",
            },
        )
        assert fb_bad.outcome_success is False

    def test_applies_automatic_config_tuning_on_failure_patterns(self) -> None:
        loop = LearningLoopSystem()
        initial = loop.get_recommended_config("market_positioning")
        assert initial.temperature == pytest.approx(0.70)
        assert initial.min_prompt_chars == 350

        fb = loop.ingest_outcome_feedback(
            _make_attr("rec-f1", effect=-0.03, p_value=0.42, confidence=0.75),
            {
                "recommendation_type": "market_positioning",
                "prompt": "Write positioning brief.",
                "context": ["only_one"],
                "temperature": 0.85,
                "output": "I think maybe try social ads.",
            },
        )

        assert fb.outcome_success is False
        f_types = {p["type"] for p in fb.failure_patterns}
        assert {
            "prompt_too_short",
            "insufficient_context",
            "high_temperature",
            "uncertainty_markers",
            "missing_quantified_metrics",
        }.issubset(f_types)

        updated = loop.get_recommended_config("market_positioning")
        assert updated.temperature == pytest.approx(0.60)
        assert updated.min_prompt_chars >= 500
        assert updated.min_context_items >= 5
        assert len(updated.prompt_directives) >= 2
        assert len(loop.improvement_log) >= 4

    def test_low_attribution_confidence_skips_auto_mutation(self) -> None:
        loop = LearningLoopSystem(min_confidence_to_apply=0.60)
        before_temp = loop.get_recommended_config("value_chain_strategy").temperature
        loop.ingest_outcome_feedback(
            _make_attr("rec-noisy", effect=-0.05, p_value=0.50, confidence=0.35),
            {
                "recommendation_type": "value_chain_strategy",
                "prompt": "tiny",
                "context": [],
                "temperature": 0.95,
                "output": "Maybe launch soon",
            },
        )
        assert loop.get_recommended_config("value_chain_strategy").temperature == before_temp
        assert loop.improvement_log == []

    def test_model_promotion_switches_preferred_model_after_evidence(self) -> None:
        loop = LearningLoopSystem()
        # 3 failures on weak model, 3 successes on stronger model
        for i in range(3):
            loop.ingest_outcome_feedback(
                _make_attr(f"m-weak-{i}", effect=-0.02, p_value=0.40, confidence=0.75),
                {
                    "recommendation_type": "technical_implementation",
                    "model_name": "small-fast-model",
                    "prompt": "A" * 420,
                    "context": ["a", "b", "c", "d", "e"],
                    "temperature": 0.4,
                    "output": "Target 45 story points.",
                },
            )
        for i in range(3):
            loop.ingest_outcome_feedback(
                _make_attr(f"m-strong-{i}", effect=11.0, p_value=0.005, confidence=0.88),
                {
                    "recommendation_type": "technical_implementation",
                    "model_name": "claude-opus-4",
                    "prompt": "A" * 520,
                    "context": ["a", "b", "c", "d", "e"],
                    "temperature": 0.35,
                    "output": "Target 48 story points (+37% KPI).",
                },
            )
        profile = loop.get_recommended_config("technical_implementation")
        assert profile.preferred_model == "claude-opus-4"
        assert any(u.action == "switched_preferred_model" for u in loop.improvement_log)

    def test_improvement_summary_empty_and_rolling_delta(self) -> None:
        loop = LearningLoopSystem()
        empty = loop.get_improvement_summary(days=30)
        assert empty["total_feedback"] == 0
        assert empty["meets_cycle_sla"] is True

        base = datetime(2026, 1, 1, tzinfo=UTC)
        # First 10 days: 40% success; middle 10 days: 70%; last 10 days: 90%
        outcomes = [
            True, False, True, False, False, True, False, False, True, False,
            True, True, False, True, True, True, False, True, True, False,
            True, True, True, True, False, True, True, True, True, True,
        ]
        for day, ok in enumerate(outcomes):
            m_dt = base + timedelta(days=day)
            loop.ingest_outcome_feedback(
                _make_attr(
                    f"d-{day}",
                    effect=0.12 if ok else -0.02,
                    p_value=0.01 if ok else 0.45,
                    confidence=0.82,
                    measured_at=m_dt,
                ),
                {
                    "recommendation_type": "value_chain_strategy",
                    "prompt": "P" * (500 if ok else 150),
                    "context": ["c"] * (6 if ok else 1),
                    "temperature": 0.35 if ok else 0.85,
                    "output": "Target +15% KPI" if ok else "Maybe do this",
                },
                ingested_at=m_dt + timedelta(days=2),
            )

        summary = loop.get_improvement_summary(
            days=60, reference_time=base + timedelta(days=35)
        )
        assert summary["total_feedback"] == 30
        assert summary["early_success_rate"] == pytest.approx(0.40)
        assert summary["late_success_rate"] == pytest.approx(0.90)
        assert summary["success_rate_delta"] >= 0.10
        assert summary["avg_cycle_time_days"] == pytest.approx(2.0)
        assert summary["meets_cycle_sla"] is True
        assert summary["improvements_applied"] > 0

    def test_temperature_floor_and_directive_idempotency(self) -> None:
        loop = LearningLoopSystem()
        for i in range(10):
            loop.ingest_outcome_feedback(
                _make_attr(f"floor-{i}", effect=-0.05, p_value=0.40, confidence=0.80),
                {
                    "recommendation_type": "custom_use_case",
                    "prompt": "short",
                    "context": [],
                    "temperature": 0.90,
                    "output": "Maybe try something.",
                },
            )
        cfg = loop.get_recommended_config("custom_use_case")
        assert cfg.temperature >= 0.20
        assert len(cfg.prompt_directives) == len(set(cfg.prompt_directives))

    @pytest.mark.parametrize(
        "cycle_hours,expected_sla",
        [
            (12.0, True),
            (72.0, True),
            (160.0, True),
            (200.0, False),
        ],
    )
    def test_feedback_cycle_sla_boundary_detection(
        self,
        cycle_hours: float,
        expected_sla: bool,
    ) -> None:
        loop = LearningLoopSystem(cycle_sla_days=7.0)
        measured = datetime(2026, 3, 1, tzinfo=UTC)
        ingested = measured + timedelta(hours=cycle_hours)
        loop.ingest_outcome_feedback(
            _make_attr("sla-1", measured_at=measured),
            {"recommendation_type": "value_chain_strategy", "prompt": "A" * 500},
            ingested_at=ingested,
        )
        summary = loop.get_improvement_summary(days=30, reference_time=ingested + timedelta(days=1))
        assert summary["meets_cycle_sla"] is expected_sla
