"""End-to-end 90-day synthetic pilot validating W7-03 acceptance criteria & Grafana dashboard."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from product_value_system.analytics import (
    OutcomeImpactDashboard,
    build_grafana_outcome_dashboard,
)
from product_value_system.analytics.outcome_dashboard import export_grafana_dashboard
from product_value_system.outcomes import (
    OUTCOME_DEFINITIONS,
    LearningLoopSystem,
    OutcomeTrackerService,
)


def _generate_causal_frame_for_use_case(
    use_case: str,
    *,
    is_success: bool,
    rng: np.random.Generator,
) -> pd.DataFrame:
    """Create a realistic quasi-experimental dataset matching the use case's attribution method."""
    defn = OUTCOME_DEFINITIONS[use_case]
    method = defn.attribution_method
    base = defn.baseline_value if defn.baseline_value is not None else 1.0
    direction_sign = -1.0 if defn.is_lower_better else 1.0

    # Magnitude scaled to metric units (clear positive lift vs. measurable regression drag)
    lift_mag = max(abs(base) * 0.28, 0.12)
    effect = direction_sign * lift_mag if is_success else -direction_sign * (lift_mag * 0.70)
    noise_sd = max(abs(base) * 0.06, 0.025)

    if method == "propensity_score_matching":
        n = 100
        size = rng.normal(0.0, 1.0, n)
        prior = rng.uniform(0.3, 0.9, n)
        exp = rng.normal(5.0, 1.0, n)
        comp = rng.uniform(1.0, 5.0, n)
        treated = rng.random(n) < (1.0 / (1.0 + np.exp(-0.3 * size)))
        if treated.all() or not treated.any():
            treated[: n // 2] = True
            treated[n // 2 :] = False
        y = base + 0.05 * size + treated.astype(float) * effect + rng.normal(0.0, noise_sd, n)
        return pd.DataFrame(
            {
                "outcome_type": defn.outcome_type.value,
                "company_size": size,
                "prior_success_rate": prior,
                "team_experience": exp,
                "product_complexity": comp,
                "used_ai_recommendation": treated,
                "outcome_value": y,
            }
        )

    if method == "difference_in_differences":
        k = 30
        c_pre = rng.normal(base, noise_sd, k)
        c_post = rng.normal(base + 0.01 * abs(base), noise_sd, k)
        t_pre = rng.normal(base, noise_sd, k)
        t_post = rng.normal(base + 0.01 * abs(base) + effect, noise_sd, k)
        return pd.DataFrame(
            {
                "outcome_type": defn.outcome_type.value,
                "used_ai_recommendation": [False] * (2 * k) + [True] * (2 * k),
                "period": ["pre"] * k + ["post"] * k + ["pre"] * k + ["post"] * k,
                "outcome_value": np.concatenate([c_pre, c_post, t_pre, t_post]),
            }
        )

    if method == "regression_discontinuity":
        n = 120
        cutoff = 50.0
        scores = rng.uniform(40.5, 59.5, n)
        treated = (scores >= cutoff).astype(float)
        y = base + 0.01 * (scores - cutoff) + treated * effect + rng.normal(0.0, noise_sd, n)
        return pd.DataFrame(
            {
                "outcome_type": defn.outcome_type.value,
                "assignment_score": scores,
                "cutoff_threshold": cutoff,
                "outcome_value": y,
            }
        )

    # Interrupted Time Series (ITS)
    start = datetime(2026, 1, 1, tzinfo=UTC)
    int_dt = start + timedelta(days=25)
    t = np.arange(50, dtype=float)
    post = (t >= 25.0).astype(float)
    y = base + post * effect + rng.normal(0.0, noise_sd, 50)
    return pd.DataFrame(
        {
            "outcome_type": defn.outcome_type.value,
            "date": [start + timedelta(days=int(d)) for d in t],
            "intervention_date": int_dt,
            "outcome_value": y,
        }
    )


class TestEndToEnd90DaySyntheticPilot:
    """Validate all W7-03 acceptance criteria simultaneously in a deterministic 90-day pilot."""

    def test_90_day_pilot_meets_all_w7_03_acceptance_criteria(self) -> None:
        rng = np.random.default_rng(2026)
        tracker = OutcomeTrackerService()
        loop = LearningLoopSystem()
        use_cases = list(OUTCOME_DEFINITIONS.keys())
        pilot_start = datetime(2026, 1, 1, tzinfo=UTC)

        # Simulate 48 AI recommendations across 90 days covering all 8 use cases
        for idx in range(48):
            uc = use_cases[idx % len(use_cases)]
            day_offset = int((idx / 48.0) * 88)
            launch_ts = pilot_start + timedelta(days=day_offset)
            rec_id = f"pilot-{idx:03d}"

            # Pull current learned configuration from the learning loop!
            cfg = loop.get_recommended_config(uc)
            prompt_len = max(180, cfg.min_prompt_chars) if idx >= 8 else 180
            ctx_count = max(2, cfg.min_context_items) if idx >= 8 else 2
            temp = cfg.temperature if idx >= 8 else 0.85
            has_kpis = len(cfg.prompt_directives) > 0 or idx >= 16

            # Quality improves as learning loop optimizes temperature, prompt, context & KPIs
            quality_prob = 0.50
            if temp <= 0.60:
                quality_prob += 0.18
            if prompt_len >= 500:
                quality_prob += 0.12
            if ctx_count >= 5:
                quality_prob += 0.10
            if has_kpis:
                quality_prob += 0.08
            is_success = bool(rng.random() < min(0.95, quality_prob))

            rec = tracker.register_recommendation(
                rec_id,
                uc,
                f"prod-{idx % 6}",
                launched_at=launch_ts,
                model_name=cfg.preferred_model,
                temperature=temp,
                prompt="S" * prompt_len,
                context=[f"artifact_{k}" for k in range(ctx_count)],
                output=(
                    "Action plan targeting +25% KPI improvement within 60 days."
                    if has_kpis
                    else "Maybe ship this iteration."
                ),
            )
            df = _generate_causal_frame_for_use_case(uc, is_success=is_success, rng=rng)
            attr = tracker.evaluate_attribution(rec_id, df)
            # Align measurement timestamp with simulated pilot calendar
            attr.measurement_date = launch_ts + timedelta(days=30)
            tracker.record_measurement(
                rec_id,
                attr.actual_outcome,
                window_days=30,
                measured_at=attr.measurement_date,
            )
            # Learning loop ingests feedback within 1.5 - 3.5 days (< 7d SLA)
            ingest_ts = attr.measurement_date + timedelta(hours=36 + (idx % 48))
            loop.ingest_outcome_feedback(
                attr,
                rec.to_recommendation_data(),
                ingested_at=ingest_ts,
            )

        ref_end = pilot_start + timedelta(days=130)
        dashboard = OutcomeImpactDashboard(
            tracker,
            loop,
            system_cost_usd=180_000.0,
            period_days=90,
        )
        snap = dashboard.build_snapshot(reference_time=ref_end)
        loop_summary = loop.get_improvement_summary(days=140, reference_time=ref_end)

        # AC 1: 100% of AI recommendations tracked
        assert snap.tracking_coverage_rate == 1.0
        assert snap.total_recommendations == 48
        assert len(snap.use_case_rows) == 8

        # AC 2: Average causal attribution confidence > 70%
        assert snap.avg_attribution_confidence > 0.70

        # AC 3: Learning loop operational with <7-day feedback cycle
        assert loop_summary["meets_cycle_sla"] is True
        assert loop_summary["avg_cycle_time_days"] < 7.0
        assert loop_summary["improvements_applied"] > 0

        # AC 4: Measurable >= +10% improvement in recommendation success rate over 90 days
        assert loop_summary["success_rate_delta"] >= 0.10
        assert loop_summary["late_success_rate"] > loop_summary["early_success_rate"]

        # AC 5: Positive executive ROI & valid Prometheus / Grafana export
        assert snap.roi.attributed_value_usd > 0.0
        assert snap.roi.roi_multiple > 1.0
        assert snap.roi.payback_period_days > 0.0

        prom_text = dashboard.render_prometheus_metrics(reference_time=ref_end)
        assert "pvs_outcome_tracking_coverage_ratio 1.0000" in prom_text
        assert "pvs_outcome_attribution_confidence_avg" in prom_text
        assert "pvs_outcome_roi_multiple" in prom_text
        assert 'use_case="value_chain_strategy"' in prom_text


class TestGrafanaOutcomeDashboard:
    """Validate programmatic and provisioned Grafana v39 ROI dashboard JSON."""

    def test_grafana_dashboard_matches_provisioned_file_and_schema(self, tmp_path: Path) -> None:
        generated = build_grafana_outcome_dashboard()
        provisioned_path = Path("monitoring/grafana/dashboards/outcomes_roi.json")
        assert provisioned_path.exists()
        provisioned = json.loads(provisioned_path.read_text(encoding="utf-8"))

        assert generated == provisioned
        assert provisioned["uid"] == "pvs-outcomes-roi"
        assert provisioned["schemaVersion"] == 39
        assert len(provisioned["panels"]) == 6

        exprs = " ".join(
            t["expr"] for p in provisioned["panels"] for t in p.get("targets", [])
        )
        for required_metric in (
            "pvs_outcome_attributed_value_usd",
            "pvs_outcome_roi_multiple",
            "pvs_outcome_attribution_confidence_avg",
            "pvs_learning_loop_cycle_days",
            "pvs_outcome_use_case_success_rate",
            "pvs_learning_loop_improvements_total",
        ):
            assert required_metric in exprs

        exported = export_grafana_dashboard(tmp_path / "exported_outcomes.json")
        assert json.loads(exported.read_text(encoding="utf-8")) == generated

    def test_dashboard_handles_unattributed_and_zero_cost_gracefully(self) -> None:
        tracker = OutcomeTrackerService()
        loop = LearningLoopSystem()
        tracker.register_recommendation("unattr-1", "value_chain_strategy", "prod-z")
        dash = OutcomeImpactDashboard(tracker, loop, system_cost_usd=0.0, period_days=30)
        snap = dash.build_snapshot()
        assert snap.total_recommendations == 1
        assert snap.tracking_coverage_rate == 1.0
        assert snap.roi.roi_multiple == 0.0
        assert len(snap.use_case_rows) == 1
        assert snap.use_case_rows[0].avg_attribution_confidence == 0.0

    @pytest.mark.parametrize("use_case", sorted(OUTCOME_DEFINITIONS.keys()))
    def test_synthetic_causal_pipeline_per_use_case(self, use_case: str) -> None:
        rng = np.random.default_rng(100 + len(use_case))
        tracker = OutcomeTrackerService()
        loop = LearningLoopSystem()
        rec = tracker.register_recommendation(
            f"uc-{use_case}",
            use_case,
            "prod-synth",
            prompt="Detailed strategy " * 35,
            context=["ctx1", "ctx2", "ctx3", "ctx4", "ctx5"],
            temperature=0.35,
            output="Deliver >=25% KPI target within 60 days.",
        )
        df = _generate_causal_frame_for_use_case(use_case, is_success=True, rng=rng)
        attr = tracker.evaluate_attribution(rec.recommendation_id, df)
        fb = loop.ingest_outcome_feedback(attr, rec.to_recommendation_data())

        assert attr.attribution_confidence > 0.70
        assert fb.outcome_success is True
        assert tracker.get_attributed_values_usd()[rec.recommendation_id] > 0.0
