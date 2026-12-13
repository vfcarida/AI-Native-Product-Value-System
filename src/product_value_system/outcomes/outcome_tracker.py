"""
Automated Post-Launch Outcome Tracker (W7-03 / CAP-003).

Tracks 100% of AI recommendations across 30/60/90-day post-launch checkpoints,
persists measurements (in-memory or SQLite matching the PostgreSQL DDL schema),
integrates with Jira and Mixpanel connectors, and executes causal attribution.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from product_value_system.integrations.jira_integration import JiraOutcomeClient
from product_value_system.integrations.mixpanel_integration import MixpanelOutcomeClient
from product_value_system.outcomes.attribution_model import (
    AttributionMethod,
    AttributionResult,
    CausalAttributionModel,
)
from product_value_system.outcomes.outcome_definitions import (
    OutcomeDefinition,
    OutcomeTaxonomy,
)

logger = logging.getLogger(__name__)


@dataclass
class OutcomeCheckpoint:
    """Scheduled post-launch measurement window (e.g., 30, 60, or 90 days)."""

    recommendation_id: str
    window_days: int
    due_at: datetime
    status: str = "pending"  # pending, completed, missed, skipped
    completed_at: datetime | None = None


@dataclass
class TrackedRecommendation:
    """AI recommendation registered for post-launch outcome tracking."""

    recommendation_id: str
    use_case: str
    product_id: str
    launched_at: datetime
    squad_id: str = "core-product"
    model_name: str = "claude-3-5-sonnet"
    temperature: float = 0.7
    prompt: str = ""
    context: list[str] = field(default_factory=list)
    output: str = ""
    implemented: bool = True
    status: str = "tracking"
    metadata: dict[str, Any] = field(default_factory=dict)
    checkpoints: list[OutcomeCheckpoint] = field(default_factory=list)

    def to_recommendation_data(self) -> dict[str, Any]:
        """Convert to dictionary expected by ``LearningLoopSystem``."""
        return {
            "recommendation_id": self.recommendation_id,
            "recommendation_type": self.use_case,
            "product_id": self.product_id,
            "model_name": self.model_name,
            "temperature": self.temperature,
            "prompt": self.prompt,
            "context": list(self.context),
            "output": self.output,
            "launched_at": self.launched_at,
            "metadata": dict(self.metadata),
        }


@dataclass
class OutcomeMeasurementRecord:
    """Concrete observed metric value linked to a tracked AI recommendation."""

    measurement_id: str
    recommendation_id: str
    use_case: str
    outcome_type: str
    metric_name: str
    window_days: int
    metric_value: float
    measured_at: datetime
    baseline_value: float | None = None
    used_ai_recommendation: bool = True
    period: str = "post"
    data_source: str = "manual"
    covariates: dict[str, Any] = field(default_factory=dict)


class OutcomeTrackerService:
    """
    Central post-launch outcome tracking service with automated 30/60/90-day
    checkpointing, optional SQLite durability, connector polling, and attribution.
    """

    def __init__(
        self,
        *,
        taxonomy: OutcomeTaxonomy | None = None,
        attribution_model: CausalAttributionModel | None = None,
        db_path: str | Path | None = None,
    ) -> None:
        self.taxonomy = taxonomy or OutcomeTaxonomy()
        self.attribution_model = attribution_model or CausalAttributionModel()
        self._db_path = Path(db_path) if db_path is not None else None
        self._recommendations: dict[str, TrackedRecommendation] = {}
        self._measurements: list[OutcomeMeasurementRecord] = []
        self._attributions: dict[str, AttributionResult] = {}
        self._attributed_values_usd: dict[str, float] = {}

        if self._db_path is not None:
            self._init_sqlite()

    def _connect(self) -> sqlite3.Connection:
        assert self._db_path is not None
        conn = sqlite3.connect(str(self._db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_sqlite(self) -> None:
        assert self._db_path is not None
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS ai_recommendations (
                    recommendation_id TEXT PRIMARY KEY,
                    use_case TEXT NOT NULL,
                    product_id TEXT NOT NULL,
                    squad_id TEXT,
                    model_name TEXT NOT NULL,
                    temperature REAL NOT NULL,
                    prompt TEXT NOT NULL,
                    context_json TEXT NOT NULL,
                    output TEXT NOT NULL,
                    implemented INTEGER NOT NULL,
                    launched_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    metadata_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS outcome_checkpoints (
                    recommendation_id TEXT NOT NULL,
                    window_days INTEGER NOT NULL,
                    due_at TEXT NOT NULL,
                    completed_at TEXT,
                    status TEXT NOT NULL,
                    PRIMARY KEY (recommendation_id, window_days)
                );
                CREATE TABLE IF NOT EXISTS outcome_measurements (
                    measurement_id TEXT PRIMARY KEY,
                    recommendation_id TEXT NOT NULL,
                    use_case TEXT NOT NULL,
                    outcome_type TEXT NOT NULL,
                    metric_name TEXT NOT NULL,
                    window_days INTEGER NOT NULL,
                    metric_value REAL NOT NULL,
                    baseline_value REAL,
                    used_ai_recommendation INTEGER NOT NULL,
                    period TEXT NOT NULL,
                    data_source TEXT NOT NULL,
                    measured_at TEXT NOT NULL,
                    covariates_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS outcome_attributions (
                    recommendation_id TEXT PRIMARY KEY,
                    use_case TEXT NOT NULL,
                    outcome_type TEXT NOT NULL,
                    attribution_method TEXT NOT NULL,
                    treatment_effect REAL NOT NULL,
                    ci_lower REAL NOT NULL,
                    ci_upper REAL NOT NULL,
                    p_value REAL NOT NULL,
                    attribution_confidence REAL NOT NULL,
                    baseline_outcome REAL NOT NULL,
                    actual_outcome REAL NOT NULL,
                    counterfactual_outcome REAL NOT NULL,
                    attributed_value_usd REAL NOT NULL,
                    sample_size INTEGER NOT NULL,
                    measured_at TEXT NOT NULL,
                    notes TEXT NOT NULL
                );
                """
            )

    def register_recommendation(
        self,
        recommendation_id: str,
        use_case: str,
        product_id: str,
        *,
        launched_at: datetime | None = None,
        squad_id: str = "core-product",
        model_name: str = "claude-3-5-sonnet",
        temperature: float = 0.7,
        prompt: str = "",
        context: list[str] | None = None,
        output: str = "",
        implemented: bool = True,
        metadata: dict[str, Any] | None = None,
    ) -> TrackedRecommendation:
        """
        Register an AI recommendation and automatically schedule its 30/60/90-day
        post-launch outcome checkpoints from ``OutcomeTaxonomy``.
        """
        definition: OutcomeDefinition = self.taxonomy.get(use_case)
        launch_ts = launched_at or datetime.now(UTC)
        checkpoints = [
            OutcomeCheckpoint(
                recommendation_id=recommendation_id,
                window_days=window,
                due_at=launch_ts + timedelta(days=window),
            )
            for window in definition.checkpoint_days
        ]
        rec = TrackedRecommendation(
            recommendation_id=recommendation_id,
            use_case=use_case,
            product_id=product_id,
            launched_at=launch_ts,
            squad_id=squad_id,
            model_name=model_name,
            temperature=temperature,
            prompt=prompt,
            context=list(context or []),
            output=output,
            implemented=implemented,
            status="tracking",
            metadata=dict(metadata or {}),
            checkpoints=checkpoints,
        )
        self._recommendations[recommendation_id] = rec

        if self._db_path is not None:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO ai_recommendations
                    (recommendation_id, use_case, product_id, squad_id, model_name, temperature,
                     prompt, context_json, output, implemented, launched_at, status, metadata_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        rec.recommendation_id,
                        rec.use_case,
                        rec.product_id,
                        rec.squad_id,
                        rec.model_name,
                        rec.temperature,
                        rec.prompt,
                        json.dumps(rec.context),
                        rec.output,
                        int(rec.implemented),
                        rec.launched_at.isoformat(),
                        rec.status,
                        json.dumps(rec.metadata),
                    ),
                )
                for cp in checkpoints:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO outcome_checkpoints
                        (recommendation_id, window_days, due_at, completed_at, status)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            cp.recommendation_id,
                            cp.window_days,
                            cp.due_at.isoformat(),
                            None,
                            cp.status,
                        ),
                    )
        return rec

    def get_recommendation(self, recommendation_id: str) -> TrackedRecommendation:
        """Retrieve a tracked recommendation by ID."""
        if recommendation_id not in self._recommendations:
            raise KeyError(f"Unknown recommendation_id={recommendation_id!r}")
        return self._recommendations[recommendation_id]

    def list_recommendations(self) -> list[TrackedRecommendation]:
        """Return all registered recommendations."""
        return list(self._recommendations.values())

    def get_due_checkpoints(self, *, as_of: datetime | None = None) -> list[OutcomeCheckpoint]:
        """Return all pending 30/60/90-day checkpoints due on or before ``as_of``."""
        now = as_of or datetime.now(UTC)
        due: list[OutcomeCheckpoint] = []
        for rec in self._recommendations.values():
            for cp in rec.checkpoints:
                if cp.status == "pending" and cp.due_at <= now:
                    due.append(cp)
        due.sort(key=lambda c: c.due_at)
        return due

    def record_measurement(
        self,
        recommendation_id: str,
        metric_value: float,
        *,
        window_days: int = 30,
        measured_at: datetime | None = None,
        used_ai_recommendation: bool = True,
        period: str = "post",
        data_source: str | None = None,
        covariates: dict[str, Any] | None = None,
    ) -> OutcomeMeasurementRecord:
        """Record a post-launch (or pre-launch baseline) measurement and complete checkpoint."""
        rec = self.get_recommendation(recommendation_id)
        definition = self.taxonomy.get(rec.use_case)
        ts = measured_at or datetime.now(UTC)
        record = OutcomeMeasurementRecord(
            measurement_id=f"meas-{uuid.uuid4().hex[:12]}",
            recommendation_id=recommendation_id,
            use_case=rec.use_case,
            outcome_type=definition.outcome_type.value,
            metric_name=definition.metric_name,
            window_days=window_days,
            metric_value=float(metric_value),
            measured_at=ts,
            baseline_value=definition.baseline_value,
            used_ai_recommendation=used_ai_recommendation,
            period=period,
            data_source=data_source or definition.data_source,
            covariates=dict(covariates or {}),
        )
        self._measurements.append(record)

        if period == "post":
            for cp in rec.checkpoints:
                if cp.window_days == window_days and cp.status == "pending":
                    cp.status = "completed"
                    cp.completed_at = ts
            if rec.checkpoints and all(cp.status == "completed" for cp in rec.checkpoints):
                rec.status = "completed"

        if self._db_path is not None:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO outcome_measurements
                    (measurement_id, recommendation_id, use_case, outcome_type, metric_name,
                     window_days, metric_value, baseline_value, used_ai_recommendation,
                     period, data_source, measured_at, covariates_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record.measurement_id,
                        record.recommendation_id,
                        record.use_case,
                        record.outcome_type,
                        record.metric_name,
                        record.window_days,
                        record.metric_value,
                        record.baseline_value,
                        int(record.used_ai_recommendation),
                        record.period,
                        record.data_source,
                        record.measured_at.isoformat(),
                        json.dumps(record.covariates),
                    ),
                )
                if period == "post":
                    conn.execute(
                        """
                        UPDATE outcome_checkpoints
                        SET status = 'completed', completed_at = ?
                        WHERE recommendation_id = ? AND window_days = ?
                        """,
                        (ts.isoformat(), recommendation_id, window_days),
                    )
                    if rec.status == "completed":
                        conn.execute(
                            "UPDATE ai_recommendations SET status = 'completed' "
                            "WHERE recommendation_id = ?",
                            (recommendation_id,),
                        )
        return record

    async def collect_from_jira(
        self,
        recommendation_id: str,
        jira_client: JiraOutcomeClient,
        project_key: str,
        *,
        window_days: int = 60,
        kloc_delivered: float = 10.0,
    ) -> OutcomeMeasurementRecord:
        """Pull live post-launch engineering metrics from Jira and store measurement."""
        rec = self.get_recommendation(recommendation_id)
        definition = self.taxonomy.get(rec.use_case)
        if definition.metric_name == "implementation_velocity":
            snap = await jira_client.fetch_implementation_velocity(
                project_key, window_days=window_days
            )
        elif definition.metric_name == "production_defect_rate":
            snap = await jira_client.fetch_defect_rate(
                project_key, kloc_delivered=kloc_delivered, window_days=window_days
            )
        else:
            snap = await jira_client.fetch_launch_readiness(project_key, window_days=window_days)
        return self.record_measurement(
            recommendation_id,
            snap.value,
            window_days=window_days,
            measured_at=snap.measured_at,
            data_source="jira_api",
            covariates=dict(snap.metadata),
        )

    async def collect_from_mixpanel(
        self,
        recommendation_id: str,
        mixpanel_client: MixpanelOutcomeClient,
        *,
        feature_event: str = "feature_adopted",
        window_days: int = 30,
    ) -> OutcomeMeasurementRecord:
        """Pull post-launch adoption or retention metrics from Mixpanel and store measurement."""
        rec = self.get_recommendation(recommendation_id)
        definition = self.taxonomy.get(rec.use_case)
        if definition.metric_name == "day_30_user_retention_rate":
            snap = await mixpanel_client.fetch_cohort_retention(window_days=window_days)
        else:
            snap = await mixpanel_client.fetch_feature_adoption_rate(
                feature_event, window_days=window_days
            )
        return self.record_measurement(
            recommendation_id,
            snap.value,
            window_days=window_days,
            measured_at=snap.measured_at,
            data_source="mixpanel_analytics",
            covariates=dict(snap.metadata),
        )

    def evaluate_attribution(
        self,
        recommendation_id: str,
        outcome_data: pd.DataFrame,
        *,
        method: str | AttributionMethod | None = None,
    ) -> AttributionResult:
        """Run causal attribution for ``recommendation_id`` and persist result + USD ROI."""
        rec = self.get_recommendation(recommendation_id)
        definition = self.taxonomy.get(rec.use_case)
        selected_method = method if method is not None else definition.attribution_method
        result = self.attribution_model.compute_attribution(
            recommendation_id=recommendation_id,
            outcome_data=outcome_data,
            method=selected_method,
        )
        usd_val = definition.estimate_business_value_usd(
            result.treatment_effect, sample_size=result.sample_size
        )
        self._attributions[recommendation_id] = result
        self._attributed_values_usd[recommendation_id] = usd_val

        if self._db_path is not None:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO outcome_attributions
                    (recommendation_id, use_case, outcome_type, attribution_method,
                     treatment_effect, ci_lower, ci_upper, p_value, attribution_confidence,
                     baseline_outcome, actual_outcome, counterfactual_outcome,
                     attributed_value_usd, sample_size, measured_at, notes)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        recommendation_id,
                        rec.use_case,
                        result.outcome_type,
                        result.attribution_method,
                        result.treatment_effect,
                        result.confidence_interval[0],
                        result.confidence_interval[1],
                        result.p_value,
                        result.attribution_confidence,
                        result.baseline_outcome,
                        result.actual_outcome,
                        result.counterfactual_outcome,
                        usd_val,
                        result.sample_size,
                        result.measurement_date.isoformat(),
                        result.notes,
                    ),
                )
        return result

    def get_measurements(
        self,
        *,
        recommendation_id: str | None = None,
        use_case: str | None = None,
    ) -> list[OutcomeMeasurementRecord]:
        """Filter recorded measurements by recommendation ID or use case."""
        items = self._measurements
        if recommendation_id is not None:
            items = [m for m in items if m.recommendation_id == recommendation_id]
        if use_case is not None:
            items = [m for m in items if m.use_case == use_case]
        return list(items)

    def get_attributions(self) -> dict[str, AttributionResult]:
        """Return mapping of ``recommendation_id`` -> ``AttributionResult``."""
        return dict(self._attributions)

    def get_attributed_values_usd(self) -> dict[str, float]:
        """Return mapping of ``recommendation_id`` -> estimated business value in USD."""
        return dict(self._attributed_values_usd)

    def get_tracking_coverage(self) -> dict[str, Any]:
        """Report outcome tracking coverage across all registered AI recommendations."""
        total = len(self._recommendations)
        with_checkpoints = sum(1 for r in self._recommendations.values() if len(r.checkpoints) > 0)
        measured_ids = {m.recommendation_id for m in self._measurements}
        attributed_ids = set(self._attributions.keys())
        return {
            "total_recommendations": total,
            "tracked_recommendations": with_checkpoints,
            "tracking_coverage_rate": (with_checkpoints / total) if total > 0 else 1.0,
            "measured_recommendations": len(measured_ids),
            "attributed_recommendations": len(attributed_ids),
            "total_measurements": len(self._measurements),
            "total_attributed_value_usd": round(sum(self._attributed_values_usd.values()), 2),
        }

    def export_measurements_dataframe(self, *, use_case: str | None = None) -> pd.DataFrame:
        """Export stored measurements as a DataFrame suitable for attribution modeling."""
        rows: list[dict[str, Any]] = []
        for m in self.get_measurements(use_case=use_case):
            row: dict[str, Any] = {
                "recommendation_id": m.recommendation_id,
                "use_case": m.use_case,
                "outcome_type": m.outcome_type,
                "metric_name": m.metric_name,
                "window_days": m.window_days,
                "outcome_value": m.metric_value,
                "used_ai_recommendation": m.used_ai_recommendation,
                "period": m.period,
                "date": m.measured_at,
                "data_source": m.data_source,
            }
            for ck, cv in m.covariates.items():
                if ck not in row:
                    row[ck] = cv
            rows.append(row)
        return pd.DataFrame(rows)


__all__ = [
    "OutcomeCheckpoint",
    "OutcomeMeasurementRecord",
    "OutcomeTrackerService",
    "TrackedRecommendation",
]
