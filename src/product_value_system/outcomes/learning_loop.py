"""
Closed-Loop Learning System for Continuous AI Improvement (W7-03 / CAP-003).

Feeds post-launch causal attribution results back into prompt policies, context
retrieval depth, temperature controls, and preferred model selection on a <7-day
feedback cycle to continuously improve recommendation success rates.
"""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np

from product_value_system.outcomes.attribution_model import AttributionResult
from product_value_system.outcomes.outcome_definitions import (
    OUTCOME_DEFINITIONS,
    OutcomeTaxonomy,
)

logger = logging.getLogger(__name__)

_UNCERTAINTY_MARKERS: tuple[str, ...] = (
    "i think",
    "maybe",
    "probably",
    "not sure",
    "might work",
    "perhaps",
)
_METRIC_TOKEN_RE = re.compile(r"(\b\d+(?:\.\d+)?%|\bspecific_metrics\b|\bkpi\b|\btarget\b)", re.I)


@dataclass
class ParameterProfile:
    """Learned runtime generation configuration for a single AI recommendation use case."""

    recommendation_type: str
    temperature: float = 0.70
    min_prompt_chars: int = 350
    min_context_items: int = 4
    preferred_model: str = "claude-3-5-sonnet"
    prompt_directives: list[str] = field(default_factory=list)
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass
class ConfigurationUpdate:
    """Audit record of an automated learning-loop adjustment."""

    update_id: str
    timestamp: datetime
    recommendation_type: str
    action: str
    parameter_name: str
    previous_value: str
    new_value: str
    reason: str
    feedback_id: str


@dataclass
class LearningLoopFeedback:
    """Structured feedback artifact derived from causal outcome attribution."""

    recommendation_id: str
    recommendation_type: str
    outcome_success: bool
    outcome_value: float
    attribution_confidence: float
    successful_patterns: list[dict[str, Any]]
    failure_patterns: list[dict[str, Any]]
    suggested_improvements: list[str]
    created_at: datetime
    sample_size: int
    cycle_time_hours: float = 0.0
    feedback_id: str = field(default_factory=lambda: f"fb-{uuid.uuid4().hex[:10]}")


class LearningLoopSystem:
    """
    Closed-loop learning engine converting post-launch causal attribution into
    prompt, context, temperature, and model-selection improvements.
    """

    def __init__(
        self,
        *,
        taxonomy: OutcomeTaxonomy | None = None,
        min_confidence_to_apply: float = 0.50,
        significance_alpha: float = 0.05,
        cycle_sla_days: float = 7.0,
    ) -> None:
        self.taxonomy = taxonomy or OutcomeTaxonomy()
        self.min_confidence_to_apply = float(min_confidence_to_apply)
        self.significance_alpha = float(significance_alpha)
        self.cycle_sla_days = float(cycle_sla_days)
        self.feedback_history: list[LearningLoopFeedback] = []
        self.improvement_log: list[ConfigurationUpdate] = []
        self.profiles: dict[str, ParameterProfile] = {
            uc: ParameterProfile(recommendation_type=uc) for uc in OUTCOME_DEFINITIONS
        }
        self._model_outcomes: dict[str, dict[str, list[int]]] = {}

    def get_recommended_config(self, recommendation_type: str) -> ParameterProfile:
        """Return the current learned ``ParameterProfile`` for ``recommendation_type``."""
        if recommendation_type not in self.profiles:
            self.profiles[recommendation_type] = ParameterProfile(
                recommendation_type=recommendation_type
            )
        return self.profiles[recommendation_type]

    def _is_outcome_successful(
        self,
        recommendation_type: str,
        attribution_result: AttributionResult,
    ) -> bool:
        if attribution_result.p_value >= self.significance_alpha:
            return False
        if recommendation_type in self.taxonomy.list_use_cases():
            definition = self.taxonomy.get(recommendation_type)
            return definition.is_improvement(attribution_result.treatment_effect)
        return attribution_result.treatment_effect > 0.0

    def ingest_outcome_feedback(
        self,
        attribution_result: AttributionResult,
        recommendation_data: dict[str, Any],
        *,
        ingested_at: datetime | None = None,
    ) -> LearningLoopFeedback:
        """
        Ingest an ``AttributionResult`` and original recommendation metadata,
        extract behavioral patterns, and apply safe configuration improvements.
        """
        now = ingested_at or datetime.now(UTC)
        rec_type = str(recommendation_data.get("recommendation_type", "general"))
        outcome_success = self._is_outcome_successful(rec_type, attribution_result)

        cycle_delta = (now - attribution_result.measurement_date).total_seconds() / 3600.0
        cycle_time_hours = max(0.0, float(cycle_delta))

        successful_patterns: list[dict[str, Any]] = []
        failure_patterns: list[dict[str, Any]] = []
        if outcome_success:
            successful_patterns = self._extract_success_patterns(
                attribution_result, recommendation_data
            )
        else:
            failure_patterns = self._extract_failure_patterns(
                attribution_result, recommendation_data
            )

        suggested_improvements = self._generate_improvement_suggestions(
            outcome_success=outcome_success,
            successful_patterns=successful_patterns,
            failure_patterns=failure_patterns,
        )

        feedback = LearningLoopFeedback(
            recommendation_id=attribution_result.recommendation_id,
            recommendation_type=rec_type,
            outcome_success=outcome_success,
            outcome_value=attribution_result.actual_outcome,
            attribution_confidence=attribution_result.attribution_confidence,
            successful_patterns=successful_patterns,
            failure_patterns=failure_patterns,
            suggested_improvements=suggested_improvements,
            created_at=now,
            sample_size=attribution_result.sample_size,
            cycle_time_hours=cycle_time_hours,
        )
        self.feedback_history.append(feedback)

        model_name = str(recommendation_data.get("model_name") or "").strip()
        if model_name:
            self._record_model_outcome(rec_type, model_name, outcome_success)

        if attribution_result.attribution_confidence >= self.min_confidence_to_apply:
            self._apply_improvements(feedback, recommendation_data, now=now)
        else:
            logger.info(
                "Skipping auto-update for %s due to low attribution confidence (%.2f < %.2f)",
                attribution_result.recommendation_id,
                attribution_result.attribution_confidence,
                self.min_confidence_to_apply,
            )

        return feedback

    def _record_model_outcome(
        self,
        recommendation_type: str,
        model_name: str,
        success: bool,
    ) -> None:
        bucket = self._model_outcomes.setdefault(recommendation_type, {})
        bucket.setdefault(model_name, []).append(1 if success else 0)

    def _extract_success_patterns(
        self,
        attribution_result: AttributionResult,
        recommendation_data: dict[str, Any],
    ) -> list[dict[str, Any]]:
        patterns: list[dict[str, Any]] = []
        prompt_length = len(str(recommendation_data.get("prompt", "")))
        if prompt_length >= 400:
            patterns.append(
                {
                    "type": "prompt_length",
                    "value": prompt_length,
                    "note": "Detailed prompts correlated with positive causal outcomes",
                }
            )

        context_items = len(recommendation_data.get("context", []) or [])
        if context_items >= 5:
            patterns.append(
                {
                    "type": "context_depth",
                    "value": context_items,
                    "note": "Rich domain context improved recommendation impact",
                }
            )

        temperature = float(recommendation_data.get("temperature", 0.7))
        if temperature <= 0.5:
            patterns.append(
                {
                    "type": "low_temperature",
                    "value": temperature,
                    "note": "Lower sampling temperature produced reliable outputs",
                }
            )

        output_text = str(recommendation_data.get("output", ""))
        if _METRIC_TOKEN_RE.search(output_text):
            patterns.append(
                {
                    "type": "metric_specificity",
                    "value": True,
                    "note": "Quantified targets and KPIs correlated with execution success",
                }
            )

        if attribution_result.attribution_confidence >= 0.80:
            patterns.append(
                {
                    "type": "high_confidence_signal",
                    "value": round(attribution_result.attribution_confidence, 3),
                    "note": "Strong causal signal suitable for policy reinforcement",
                }
            )
        return patterns

    def _extract_failure_patterns(
        self,
        attribution_result: AttributionResult,
        recommendation_data: dict[str, Any],
    ) -> list[dict[str, Any]]:
        patterns: list[dict[str, Any]] = []
        prompt_length = len(str(recommendation_data.get("prompt", "")))
        if prompt_length < 250:
            patterns.append(
                {
                    "type": "prompt_too_short",
                    "value": prompt_length,
                    "note": "Brief prompts lacked necessary business constraints",
                }
            )

        context_items = len(recommendation_data.get("context", []) or [])
        if context_items < 3:
            patterns.append(
                {
                    "type": "insufficient_context",
                    "value": context_items,
                    "note": "Sparse retrieved context limited recommendation grounding",
                }
            )

        temperature = float(recommendation_data.get("temperature", 0.7))
        if temperature > 0.65:
            patterns.append(
                {
                    "type": "high_temperature",
                    "value": temperature,
                    "note": "High temperature increased variance and weak recommendations",
                }
            )

        output_lower = str(recommendation_data.get("output", "")).lower()
        if any(marker in output_lower for marker in _UNCERTAINTY_MARKERS):
            patterns.append(
                {
                    "type": "uncertainty_markers",
                    "value": True,
                    "note": "Uncertain/hedging language correlated with failed outcomes",
                }
            )

        if not _METRIC_TOKEN_RE.search(output_lower):
            patterns.append(
                {
                    "type": "missing_quantified_metrics",
                    "value": True,
                    "note": "Recommendation lacked measurable KPIs or target thresholds",
                }
            )
        return patterns

    def _generate_improvement_suggestions(
        self,
        *,
        outcome_success: bool,
        successful_patterns: list[dict[str, Any]],
        failure_patterns: list[dict[str, Any]],
    ) -> list[str]:
        suggestions: list[str] = []
        if outcome_success:
            for pattern in successful_patterns:
                p_type = pattern["type"]
                if p_type == "prompt_length":
                    suggestions.append(
                        f"Maintain detailed prompt structure (>={pattern['value']} chars)"
                    )
                elif p_type == "low_temperature":
                    suggestions.append(
                        f"Keep sampling temperature near {float(pattern['value']):.2f}"
                    )
                elif p_type == "context_depth":
                    suggestions.append(
                        f"Retain rich context retrieval (>={pattern['value']} artifacts)"
                    )
                elif p_type == "metric_specificity":
                    suggestions.append("Continue enforcing quantified KPI targets in outputs")
        else:
            for pattern in failure_patterns:
                p_type = pattern["type"]
                if p_type == "prompt_too_short":
                    suggestions.append(
                        "Increase prompt detail — require business constraints and success criteria"
                    )
                elif p_type == "insufficient_context":
                    suggestions.append(
                        "Increase retrieved context depth to at least 5 historical artifacts"
                    )
                elif p_type == "high_temperature":
                    suggestions.append(
                        f"Reduce temperature from {float(pattern['value']):.2f} toward 0.35"
                    )
                elif p_type == "uncertainty_markers":
                    suggestions.append(
                        "Add confidence calibration directive — cite explicit supporting evidence"
                    )
                elif p_type == "missing_quantified_metrics":
                    suggestions.append(
                        "Enforce prompt directive requiring numeric KPI targets and timelines"
                    )
        return suggestions

    def _record_update(
        self,
        *,
        now: datetime,
        rec_type: str,
        action: str,
        parameter_name: str,
        previous_value: str,
        new_value: str,
        reason: str,
        feedback_id: str,
    ) -> None:
        self.improvement_log.append(
            ConfigurationUpdate(
                update_id=f"upd-{uuid.uuid4().hex[:10]}",
                timestamp=now,
                recommendation_type=rec_type,
                action=action,
                parameter_name=parameter_name,
                previous_value=previous_value,
                new_value=new_value,
                reason=reason,
                feedback_id=feedback_id,
            )
        )

    def _apply_improvements(
        self,
        feedback: LearningLoopFeedback,
        recommendation_data: dict[str, Any],
        *,
        now: datetime,
    ) -> None:
        profile = self.get_recommended_config(feedback.recommendation_type)

        for suggestion in feedback.suggested_improvements:
            low = suggestion.lower()
            if "reduce temperature" in low:
                prev = profile.temperature
                new_temp = round(max(0.20, prev - 0.10), 2)
                if new_temp != prev:
                    profile.temperature = new_temp
                    profile.updated_at = now
                    self._record_update(
                        now=now,
                        rec_type=feedback.recommendation_type,
                        action="adjusted_temperature",
                        parameter_name="temperature",
                        previous_value=f"{prev:.2f}",
                        new_value=f"{new_temp:.2f}",
                        reason=suggestion,
                        feedback_id=feedback.feedback_id,
                    )
            elif "increase prompt detail" in low:
                prev_chars = profile.min_prompt_chars
                new_chars = min(1200, max(prev_chars, 500))
                if new_chars != prev_chars:
                    profile.min_prompt_chars = new_chars
                    profile.updated_at = now
                    self._record_update(
                        now=now,
                        rec_type=feedback.recommendation_type,
                        action="updated_prompt_template",
                        parameter_name="min_prompt_chars",
                        previous_value=str(prev_chars),
                        new_value=str(new_chars),
                        reason=suggestion,
                        feedback_id=feedback.feedback_id,
                    )
            elif "increase retrieved context" in low:
                prev_ctx = profile.min_context_items
                new_ctx = min(12, max(prev_ctx + 1, 5))
                if new_ctx != prev_ctx:
                    profile.min_context_items = new_ctx
                    profile.updated_at = now
                    self._record_update(
                        now=now,
                        rec_type=feedback.recommendation_type,
                        action="expanded_context_retrieval",
                        parameter_name="min_context_items",
                        previous_value=str(prev_ctx),
                        new_value=str(new_ctx),
                        reason=suggestion,
                        feedback_id=feedback.feedback_id,
                    )
            elif "confidence calibration" in low or "numeric kpi" in low:
                directive = suggestion
                if directive not in profile.prompt_directives:
                    profile.prompt_directives.append(directive)
                    profile.updated_at = now
                    self._record_update(
                        now=now,
                        rec_type=feedback.recommendation_type,
                        action="added_prompt_directive",
                        parameter_name="prompt_directives",
                        previous_value=str(len(profile.prompt_directives) - 1),
                        new_value=str(len(profile.prompt_directives)),
                        reason=suggestion,
                        feedback_id=feedback.feedback_id,
                    )

        # Promote best-performing model once >=3 outcomes exist per candidate
        candidates = self._model_outcomes.get(feedback.recommendation_type, {})
        eligible = {
            m: float(np.mean(outcomes))
            for m, outcomes in candidates.items()
            if len(outcomes) >= 3
        }
        if eligible:
            best_model = max(eligible, key=lambda m: eligible[m])
            if best_model != profile.preferred_model:
                prev_model = profile.preferred_model
                profile.preferred_model = best_model
                profile.updated_at = now
                self._record_update(
                    now=now,
                    rec_type=feedback.recommendation_type,
                    action="switched_preferred_model",
                    parameter_name="preferred_model",
                    previous_value=prev_model,
                    new_value=best_model,
                    reason=f"Model {best_model} achieved {eligible[best_model]:.1%} win rate",
                    feedback_id=feedback.feedback_id,
                )

        _ = recommendation_data

    def get_improvement_summary(
        self,
        *,
        days: int = 90,
        reference_time: datetime | None = None,
    ) -> dict[str, Any]:
        """Compute aggregate learning-loop velocity, success rate trajectory, and cycle SLA."""
        ref = reference_time or datetime.now(UTC)
        cutoff = ref - timedelta(days=days)
        recent = sorted(
            [f for f in self.feedback_history if f.created_at >= cutoff],
            key=lambda f: f.created_at,
        )
        recent_updates = [u for u in self.improvement_log if u.timestamp >= cutoff]

        if not recent:
            return {
                "period_days": days,
                "total_feedback": 0,
                "success_rate": 0.0,
                "early_success_rate": 0.0,
                "late_success_rate": 0.0,
                "success_rate_delta": 0.0,
                "improvements_applied": len(recent_updates),
                "avg_attribution_confidence": 0.0,
                "avg_cycle_time_days": 0.0,
                "meets_cycle_sla": True,
            }

        success_flags = [1.0 if f.outcome_success else 0.0 for f in recent]
        overall_rate = float(np.mean(success_flags))

        split = max(1, len(success_flags) // 3)
        early_rate = float(np.mean(success_flags[:split]))
        late_rate = float(np.mean(success_flags[-split:]))
        delta = late_rate - early_rate

        avg_conf = float(np.mean([f.attribution_confidence for f in recent]))
        avg_cycle_days = float(np.mean([f.cycle_time_hours for f in recent])) / 24.0

        return {
            "period_days": days,
            "total_feedback": len(recent),
            "success_rate": round(overall_rate, 4),
            "early_success_rate": round(early_rate, 4),
            "late_success_rate": round(late_rate, 4),
            "success_rate_delta": round(delta, 4),
            "improvements_applied": len(recent_updates),
            "avg_attribution_confidence": round(avg_conf, 4),
            "avg_cycle_time_days": round(avg_cycle_days, 4),
            "meets_cycle_sla": avg_cycle_days < self.cycle_sla_days,
        }


__all__ = [
    "ConfigurationUpdate",
    "LearningLoopFeedback",
    "LearningLoopSystem",
    "ParameterProfile",
]
