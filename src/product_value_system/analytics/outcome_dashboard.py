"""
Outcome Impact & ROI Dashboard Generator (W7-03 / CAP-003).

Aggregates post-launch causal outcomes, computes executive business ROI, emits
Prometheus metrics snapshots, and generates Grafana v39 JSON dashboard configs.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from product_value_system.outcomes.learning_loop import LearningLoopSystem
from product_value_system.outcomes.outcome_tracker import OutcomeTrackerService


@dataclass(frozen=True)
class UseCaseOutcomeRow:
    """Per-use-case outcome rollup row for executive impact dashboards."""

    use_case: str
    recommendation_count: int
    success_rate: float
    avg_attribution_confidence: float
    avg_treatment_effect: float
    total_sample_size: int
    attributed_value_usd: float


@dataclass(frozen=True)
class ROISummary:
    """Executive return-on-investment calculation for the AI Product Value System."""

    attributed_value_usd: float
    system_cost_usd: float
    net_value_usd: float
    roi_multiple: float
    roi_percent: float
    payback_period_days: float


@dataclass(frozen=True)
class OutcomeDashboardSnapshot:
    """Point-in-time snapshot powering impact reports and Grafana telemetry."""

    generated_at: datetime
    tracking_coverage_rate: float
    total_recommendations: int
    avg_attribution_confidence: float
    overall_success_rate: float
    learning_success_rate_delta: float
    learning_improvements_applied: int
    avg_feedback_cycle_days: float
    roi: ROISummary
    use_case_rows: list[UseCaseOutcomeRow] = field(default_factory=list)


class OutcomeImpactDashboard:
    """Computes ROI, per-use-case outcome rollups, Prometheus metrics, and Grafana JSON."""

    def __init__(
        self,
        tracker: OutcomeTrackerService,
        learning_loop: LearningLoopSystem,
        *,
        system_cost_usd: float = 180_000.0,
        period_days: int = 90,
    ) -> None:
        self.tracker = tracker
        self.learning_loop = learning_loop
        self.system_cost_usd = float(system_cost_usd)
        self.period_days = int(period_days)

    def build_snapshot(self, *, reference_time: datetime | None = None) -> OutcomeDashboardSnapshot:
        """Aggregate current tracker + learning-loop state into a unified dashboard snapshot."""
        now = reference_time or datetime.now(UTC)
        coverage = self.tracker.get_tracking_coverage()
        attributions = self.tracker.get_attributions()
        values_usd = self.tracker.get_attributed_values_usd()
        loop_summary = self.learning_loop.get_improvement_summary(
            days=self.period_days, reference_time=now
        )

        by_use_case: dict[str, list[str]] = {}
        for rec in self.tracker.list_recommendations():
            by_use_case.setdefault(rec.use_case, []).append(rec.recommendation_id)

        rows: list[UseCaseOutcomeRow] = []
        all_confs: list[float] = []
        all_success: list[float] = []

        for use_case, rec_ids in sorted(by_use_case.items()):
            definition = self.tracker.taxonomy.get(use_case)
            uc_attrs = [attributions[rid] for rid in rec_ids if rid in attributions]
            if not uc_attrs:
                rows.append(
                    UseCaseOutcomeRow(
                        use_case=use_case,
                        recommendation_count=len(rec_ids),
                        success_rate=0.0,
                        avg_attribution_confidence=0.0,
                        avg_treatment_effect=0.0,
                        total_sample_size=0,
                        attributed_value_usd=0.0,
                    )
                )
                continue

            successes = [
                1.0
                if (a.p_value < 0.05 and definition.is_improvement(a.treatment_effect))
                else 0.0
                for a in uc_attrs
            ]
            confs = [a.attribution_confidence for a in uc_attrs]
            effects = [a.treatment_effect for a in uc_attrs]
            usd_sum = sum(values_usd.get(a.recommendation_id, 0.0) for a in uc_attrs)

            all_confs.extend(confs)
            all_success.extend(successes)

            rows.append(
                UseCaseOutcomeRow(
                    use_case=use_case,
                    recommendation_count=len(rec_ids),
                    success_rate=round(float(np.mean(successes)), 4),
                    avg_attribution_confidence=round(float(np.mean(confs)), 4),
                    avg_treatment_effect=round(float(np.mean(effects)), 4),
                    total_sample_size=int(sum(a.sample_size for a in uc_attrs)),
                    attributed_value_usd=round(float(usd_sum), 2),
                )
            )

        total_value = round(float(sum(values_usd.values())), 2)
        net_val = round(total_value - self.system_cost_usd, 2)
        roi_mult = round(total_value / self.system_cost_usd, 2) if self.system_cost_usd > 0 else 0.0
        roi_pct = (
            round((net_val / self.system_cost_usd) * 100.0, 2) if self.system_cost_usd > 0 else 0.0
        )
        daily_val = total_value / max(1, self.period_days)
        payback_days = round(self.system_cost_usd / daily_val, 1) if daily_val > 0 else 0.0

        roi = ROISummary(
            attributed_value_usd=total_value,
            system_cost_usd=round(self.system_cost_usd, 2),
            net_value_usd=net_val,
            roi_multiple=roi_mult,
            roi_percent=roi_pct,
            payback_period_days=payback_days,
        )

        return OutcomeDashboardSnapshot(
            generated_at=now,
            tracking_coverage_rate=float(coverage["tracking_coverage_rate"]),
            total_recommendations=int(coverage["total_recommendations"]),
            avg_attribution_confidence=round(float(np.mean(all_confs)), 4) if all_confs else 0.0,
            overall_success_rate=round(float(np.mean(all_success)), 4) if all_success else 0.0,
            learning_success_rate_delta=float(loop_summary["success_rate_delta"]),
            learning_improvements_applied=int(loop_summary["improvements_applied"]),
            avg_feedback_cycle_days=float(loop_summary["avg_cycle_time_days"]),
            roi=roi,
            use_case_rows=rows,
        )

    def render_prometheus_metrics(
        self,
        *,
        reference_time: datetime | None = None,
    ) -> str:
        """Emit Prometheus exposition format metrics for Grafana scraping."""
        snap = self.build_snapshot(reference_time=reference_time)
        lines: list[str] = [
            "# HELP pvs_outcome_tracking_coverage_ratio Share of AI recommendations tracked.",
            "# TYPE pvs_outcome_tracking_coverage_ratio gauge",
            f"pvs_outcome_tracking_coverage_ratio {snap.tracking_coverage_rate:.4f}",
            "# HELP pvs_outcome_attribution_confidence_avg Average causal attribution confidence.",
            "# TYPE pvs_outcome_attribution_confidence_avg gauge",
            f"pvs_outcome_attribution_confidence_avg {snap.avg_attribution_confidence:.4f}",
            "# HELP pvs_outcome_success_rate Overall AI recommendation outcome success rate.",
            "# TYPE pvs_outcome_success_rate gauge",
            f"pvs_outcome_success_rate {snap.overall_success_rate:.4f}",
            "# HELP pvs_outcome_attributed_value_usd Total causally attributed business value USD.",
            "# TYPE pvs_outcome_attributed_value_usd gauge",
            f"pvs_outcome_attributed_value_usd {snap.roi.attributed_value_usd:.2f}",
            "# HELP pvs_outcome_roi_multiple System ROI multiple (attributed value / cost).",
            "# TYPE pvs_outcome_roi_multiple gauge",
            f"pvs_outcome_roi_multiple {snap.roi.roi_multiple:.2f}",
            "# HELP pvs_learning_loop_cycle_days Average outcome-to-update cycle time in days.",
            "# TYPE pvs_learning_loop_cycle_days gauge",
            f"pvs_learning_loop_cycle_days {snap.avg_feedback_cycle_days:.4f}",
            "# HELP pvs_learning_loop_improvements_total Total automated learning updates applied.",
            "# TYPE pvs_learning_loop_improvements_total counter",
            f"pvs_learning_loop_improvements_total {snap.learning_improvements_applied}",
        ]
        for row in snap.use_case_rows:
            lines.append(
                f'pvs_outcome_use_case_success_rate{{use_case="{row.use_case}"}} '
                f"{row.success_rate:.4f}"
            )
            lines.append(
                f'pvs_outcome_use_case_confidence{{use_case="{row.use_case}"}} '
                f"{row.avg_attribution_confidence:.4f}"
            )
        return "\n".join(lines) + "\n"


def build_grafana_outcome_dashboard() -> dict[str, Any]:
    """Generate a Grafana v39 JSON dashboard configuration for W7-03 outcome & ROI metrics."""
    return {
        "uid": "pvs-outcomes-roi",
        "title": "PVS — Post-Launch Outcomes, Causal Attribution & ROI",
        "tags": ["pvs", "outcomes", "causal-attribution", "roi", "learning-loop"],
        "timezone": "utc",
        "schemaVersion": 39,
        "version": 1,
        "refresh": "1m",
        "panels": [
            {
                "id": 1,
                "title": "Causally Attributed Business Value (USD)",
                "type": "stat",
                "gridPos": {"h": 6, "w": 6, "x": 0, "y": 0},
                "targets": [
                    {
                        "expr": "pvs_outcome_attributed_value_usd",
                        "legendFormat": "Attributed Value USD",
                    }
                ],
                "fieldConfig": {"defaults": {"unit": "currencyUSD"}},
            },
            {
                "id": 2,
                "title": "AI System ROI Multiple",
                "type": "stat",
                "gridPos": {"h": 6, "w": 6, "x": 6, "y": 0},
                "targets": [{"expr": "pvs_outcome_roi_multiple", "legendFormat": "ROI (x)"}],
                "fieldConfig": {"defaults": {"unit": "short", "decimals": 2}},
            },
            {
                "id": 3,
                "title": "Average Attribution Confidence (Target >= 70%)",
                "type": "gauge",
                "gridPos": {"h": 6, "w": 6, "x": 12, "y": 0},
                "targets": [
                    {
                        "expr": "pvs_outcome_attribution_confidence_avg * 100",
                        "legendFormat": "Confidence %",
                    }
                ],
                "fieldConfig": {
                    "defaults": {
                        "unit": "percent",
                        "min": 0,
                        "max": 100,
                        "thresholds": {
                            "mode": "absolute",
                            "steps": [
                                {"color": "red", "value": None},
                                {"color": "orange", "value": 60},
                                {"color": "green", "value": 70},
                            ],
                        },
                    }
                },
            },
            {
                "id": 4,
                "title": "Learning Loop Cycle Time (Target < 7d)",
                "type": "stat",
                "gridPos": {"h": 6, "w": 6, "x": 18, "y": 0},
                "targets": [
                    {
                        "expr": "pvs_learning_loop_cycle_days",
                        "legendFormat": "Cycle Days",
                    }
                ],
                "fieldConfig": {
                    "defaults": {
                        "unit": "d",
                        "thresholds": {
                            "mode": "absolute",
                            "steps": [
                                {"color": "green", "value": None},
                                {"color": "orange", "value": 5},
                                {"color": "red", "value": 7},
                            ],
                        },
                    }
                },
            },
            {
                "id": 5,
                "title": "Outcome Success Rate by AI Use Case",
                "type": "timeseries",
                "gridPos": {"h": 8, "w": 12, "x": 0, "y": 6},
                "targets": [
                    {
                        "expr": "pvs_outcome_use_case_success_rate * 100",
                        "legendFormat": "{{use_case}}",
                    }
                ],
                "fieldConfig": {"defaults": {"unit": "percent", "min": 0, "max": 100}},
            },
            {
                "id": 6,
                "title": "Attribution Confidence & Learning Updates Over Time",
                "type": "timeseries",
                "gridPos": {"h": 8, "w": 12, "x": 12, "y": 6},
                "targets": [
                    {
                        "expr": "pvs_outcome_use_case_confidence * 100",
                        "legendFormat": "Confidence {{use_case}}",
                    },
                    {
                        "expr": "pvs_learning_loop_improvements_total",
                        "legendFormat": "Learning Updates",
                    },
                ],
            },
        ],
    }


def export_grafana_dashboard(output_path: str | Path) -> Path:
    """Write the Grafana v39 outcome & ROI dashboard JSON to ``output_path``."""
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    rendered = json.dumps(build_grafana_outcome_dashboard(), indent=2) + "\n"
    dest.write_text(rendered, encoding="utf-8")
    return dest


__all__ = [
    "OutcomeDashboardSnapshot",
    "OutcomeImpactDashboard",
    "ROISummary",
    "UseCaseOutcomeRow",
    "build_grafana_outcome_dashboard",
    "export_grafana_dashboard",
]
