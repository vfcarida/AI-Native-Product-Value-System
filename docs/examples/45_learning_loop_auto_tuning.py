"""Example 45: Feed outcome attribution back into LearningLoopSystem for auto-tuning."""

from __future__ import annotations

from datetime import UTC, datetime

from product_value_system.outcomes import AttributionResult, LearningLoopSystem


def main() -> None:
    """Demonstrate automatic temperature and prompt directive tuning on a failure signal."""
    loop = LearningLoopSystem()
    attr = AttributionResult(
        recommendation_id="rec-ex-45",
        outcome_type="feature_adoption",
        treatment_effect=-0.04,
        confidence_interval=(-0.08, -0.01),
        p_value=0.02,
        attribution_confidence=0.84,
        attribution_method="difference_in_differences",
        baseline_outcome=0.20,
        actual_outcome=0.16,
        counterfactual_outcome=0.20,
        measurement_date=datetime.now(UTC),
        sample_size=50,
        notes="Example failure attribution",
    )
    loop.ingest_outcome_feedback(
        attr,
        {
            "recommendation_type": "market_positioning",
            "prompt": "Brief prompt",
            "context": [],
            "temperature": 0.85,
            "output": "Maybe launch on social.",
        },
    )
    tuned = loop.get_recommended_config("market_positioning")
    assert tuned.temperature < 0.70
    print(
        f"Auto-tuned config: temperature={tuned.temperature} "
        f"min_prompt_chars={tuned.min_prompt_chars} directives={len(tuned.prompt_directives)}"
    )


if __name__ == "__main__":
    main()
