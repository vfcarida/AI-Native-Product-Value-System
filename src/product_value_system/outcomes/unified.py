"""Unified outcome tracking and learning bridge uniting ``learning/`` and ``outcomes/``.

Connects the Value-Stream operational Learn stage (``learning.OutcomeTracker``
and ``learning.FeedbackLoop``) with W7-03 post-launch recommendation tracking,
causal attribution, and hyperparameter tuning (``outcomes.OutcomeTrackerService``
and ``outcomes.LearningLoopSystem``) without requiring heavy scientific extras
(``pandas``/``scipy``) during slim imports.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from product_value_system.learning.analytics_adapter import AnalyticsAdapter, MockAnalyticsAdapter
from product_value_system.learning.feedback_loop import FeedbackAlert, FeedbackLoop
from product_value_system.learning.outcome_tracker import OutcomeMeasurement, OutcomeTracker

logger = logging.getLogger(__name__)


class UnifiedOutcomeHub:
    """Single facade bridging Value-Stream hypothesis measurement and W7-03 causal learning."""

    def __init__(
        self,
        *,
        analytics_adapter: AnalyticsAdapter | None = None,
        outcome_tracker: OutcomeTracker | None = None,
        feedback_loop: FeedbackLoop | None = None,
        outcome_service: Any | None = None,
        learning_loop: Any | None = None,
    ) -> None:
        self.outcome_tracker = outcome_tracker or OutcomeTracker(
            analytics_adapter or MockAnalyticsAdapter({}),
            outcome_service=outcome_service,
        )
        if outcome_service is not None and self.outcome_tracker.outcome_service is None:
            self.outcome_tracker.outcome_service = outcome_service
        self.outcome_service = outcome_service
        self.learning_loop = learning_loop
        self.feedback_loop = feedback_loop or FeedbackLoop(
            self.outcome_tracker,
            learning_loop=learning_loop,
        )

    def register_deployment(
        self,
        outcome_id: str,
        deployment_date: datetime,
        outcome_hypothesis: dict[str, Any],
        *,
        use_case: str = "product_strategy",
        development_cost_usd: float | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Register a deployed hypothesis in both operational and W7-03 outcome trackers."""
        self.outcome_tracker.register_deployment(
            outcome_id,
            deployment_date,
            outcome_hypothesis,
            development_cost_usd=development_cost_usd,
        )
        if self.outcome_service is not None:
            metric_name, baseline, target, _ = self.outcome_tracker._extract_metric_spec(
                outcome_hypothesis
            )
            self.outcome_service.track_recommendation(
                recommendation_id=outcome_id,
                use_case=use_case,
                deployed_at=deployment_date,
                baseline_metrics={metric_name: baseline},
                target_metrics={metric_name: target},
                metadata=dict(metadata or {}),
            )

    async def measure_and_learn(
        self,
        outcome_id: str,
        *,
        measurement_window_days: int = 30,
        baseline_window_days: int = 30,
    ) -> tuple[OutcomeMeasurement, list[FeedbackAlert]]:
        """Measure production outcome, trigger alerts, and sync to W7-03 tracking."""
        measurement = await self.outcome_tracker.measure_outcome(
            outcome_id,
            measurement_window_days=measurement_window_days,
            baseline_window_days=baseline_window_days,
        )
        alerts = await self.feedback_loop.evaluate_measurement(measurement)
        if self.outcome_service is not None:
            self._sync_measurement_to_service(measurement, measurement_window_days)
        return measurement, alerts

    def _sync_measurement_to_service(
        self, measurement: OutcomeMeasurement, window_days: int
    ) -> None:
        """Forward an operational measurement into ``OutcomeTrackerService`` checkpoints."""
        assert self.outcome_service is not None
        try:
            self.outcome_service.record_measurement(
                recommendation_id=measurement.outcome_id,
                metrics={measurement.primary_metric_name: measurement.current_value},
                checkpoint_days=window_days,
                measured_at=datetime.now(UTC),
            )
        except Exception as exc:
            logger.debug(
                "Skipped W7-03 outcome service checkpoint sync for %s: %s",
                measurement.outcome_id,
                exc,
            )


__all__ = ["UnifiedOutcomeHub"]
