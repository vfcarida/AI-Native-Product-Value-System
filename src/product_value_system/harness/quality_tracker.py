"""Lightweight real-time agent quality tracker with degradation detection (W4-03 / ADR-008)."""

from __future__ import annotations

import logging
import re
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol, runtime_checkable

logger = logging.getLogger(__name__)

_REASONING_MARKERS_RE = re.compile(
    r"\b(because|therefore|since|verify|compare|analyze|check|based\s+on|next|step|given|so\s+that|conclude|calculate|validate|evidence|metric|fallback)\b",
    re.I,
)
_WEAK_REASONING_RE = re.compile(
    r"\b(poor|guess|random|unsure|stuck|retry\s+same|no\s+idea|failed|broken|invalid)\b",
    re.I,
)


@runtime_checkable
class TelemetryClient(Protocol):
    """Minimal telemetry sink protocol accepted by harness runtime components."""

    def record_metric(
        self,
        name: str,
        value: float,
        labels: dict[str, Any] | None = None,
    ) -> None:
        """Record metric for ``TelemetryClient``.

        Args:
            name: Input value for name.
            value: Input value for value.
            labels: Input value for labels.
        """
        ...

    def record_event(self, name: str, payload: dict[str, Any]) -> None:
        """Record event for ``TelemetryClient``.

        Args:
            name: Input value for name.
            payload: Input value for payload.
        """
        ...


class PVSMetricsTelemetryAdapter:
    """Bridges harness quality/degradation signals to W3-01 ``PVSMetrics`` + structured logs."""

    def __init__(self, pvs_metrics: Any | None = None) -> None:
        self._pvs_metrics = pvs_metrics
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.metrics: list[tuple[str, float, dict[str, Any]]] = []

    def record_metric(
        self,
        name: str,
        value: float,
        labels: dict[str, Any] | None = None,
    ) -> None:
        """Record metric for ``PVSMetricsTelemetryAdapter``.

        Args:
            name: Input value for name.
            value: Input value for value.
            labels: Input value for labels.
        """
        tag_map = dict(labels or {})
        self.metrics.append((name, float(value), tag_map))
        if self._pvs_metrics is not None and name == "harness.quality.overall":
            record_quality = getattr(self._pvs_metrics, "record_quality_score", None)
            if callable(record_quality):
                record_quality(float(value) / 100.0, agent=str(tag_map.get("agent_type", "agent")))
        logger.debug("harness.metric name=%s value=%.4f labels=%s", name, value, tag_map)

    def record_event(self, name: str, payload: dict[str, Any]) -> None:
        """Record event for ``PVSMetricsTelemetryAdapter``.

        Args:
            name: Input value for name.
            payload: Input value for payload.
        """
        self.events.append((name, dict(payload)))
        logger.warning("harness.event name=%s payload=%s", name, payload)


@dataclass(slots=True)
class QualityThresholds:
    """Configurable thresholds driving degradation alerts and early-stop recommendations."""

    acceptable_task_progress: float = 20.0
    acceptable_reasoning_quality: float = 50.0
    acceptable_action_success_rate: float = 0.5
    degradation_window: int = 5
    degradation_drop_percent: float = 20.0
    early_stop_quality: float = 30.0
    early_stop_consecutive_steps: int = 10


@dataclass(slots=True)
class QualityMetrics:
    """Quality indicator snapshot computed synchronously for an agent execution step."""

    timestamp: datetime
    step_number: int
    task_progress: float
    reasoning_quality: float
    action_success_rate: float
    token_efficiency: float
    overall_quality: float
    window_overall_quality: float = 0.0
    window_action_success_rate: float = 0.0
    window_time_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``QualityMetrics`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "timestamp": self.timestamp.isoformat(),
            "step_number": self.step_number,
            "task_progress": self.task_progress,
            "reasoning_quality": self.reasoning_quality,
            "action_success_rate": self.action_success_rate,
            "token_efficiency": self.token_efficiency,
            "overall_quality": self.overall_quality,
            "window_overall_quality": self.window_overall_quality,
            "window_action_success_rate": self.window_action_success_rate,
            "window_time_count": self.window_time_count,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> QualityMetrics:
        """Construct a ``QualityMetrics`` instance from a serialized dictionary.

        Args:
            raw: Input value for raw.

        Returns:
            QualityMetrics: Computed result of ``from_dict``.
        """
        ts = datetime.fromisoformat(str(raw["timestamp"]))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=UTC)
        return cls(
            timestamp=ts,
            step_number=int(raw["step_number"]),
            task_progress=float(raw["task_progress"]),
            reasoning_quality=float(raw["reasoning_quality"]),
            action_success_rate=float(raw["action_success_rate"]),
            token_efficiency=float(raw["token_efficiency"]),
            overall_quality=float(raw["overall_quality"]),
            window_overall_quality=float(raw.get("window_overall_quality", 0.0)),
            window_action_success_rate=float(raw.get("window_action_success_rate", 0.0)),
            window_time_count=int(raw.get("window_time_count", 0)),
        )


@dataclass(slots=True)
class QualityAlert:
    """Alert emitted when quality degrades, drops below baseline, or warrants early stop."""

    type: str
    severity: str
    message: str
    metrics: QualityMetrics

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``QualityAlert`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "type": self.type,
            "severity": self.severity,
            "message": self.message,
            "step_number": self.metrics.step_number,
            "overall_quality": self.metrics.overall_quality,
        }


def _score_reasoning(thought: str, *, success: bool, repeated_thought: bool) -> float:
    cleaned = thought.strip()
    if not cleaned:
        return 15.0 if success else 5.0
    words = cleaned.split()
    word_count = len(words)
    if word_count <= 2:
        score = 22.0
    elif word_count <= 5:
        score = 48.0
    elif word_count <= 60:
        score = 74.0
    else:
        score = 66.0
    marker_hits = len(_REASONING_MARKERS_RE.findall(cleaned))
    score += min(20.0, marker_hits * 7.0)
    weak_hits = len(_WEAK_REASONING_RE.findall(cleaned))
    score -= weak_hits * 18.0
    if repeated_thought:
        score -= 22.0
    if not success:
        score -= 18.0
    return max(0.0, min(100.0, score))


class QualityTracker:
    """Tracks per-step quality metrics in sub-millisecond latency with fault isolation."""

    def __init__(
        self,
        thresholds: QualityThresholds | None = None,
        window_size: int = 5,
        telemetry_client: Any | None = None,
        *,
        time_window_seconds: float = 60.0,
        expected_total_steps: int = 10,
        max_consecutive_failures: int = 3,
        agent_type: str = "agent",
    ) -> None:
        if window_size < 1:
            raise ValueError("window_size must be >= 1")
        if time_window_seconds <= 0:
            raise ValueError("time_window_seconds must be > 0")
        self.thresholds = thresholds or QualityThresholds()
        self.window_size = int(window_size)
        self.telemetry_client = telemetry_client
        self.time_window_seconds = float(time_window_seconds)
        self.expected_total_steps = max(1, int(expected_total_steps))
        self.max_consecutive_failures = max(1, int(max_consecutive_failures))
        self.agent_type = agent_type

        self.disabled = False
        self.failure_count = 0
        self._history: list[QualityMetrics] = []
        self._recent_outcomes: deque[bool] = deque(maxlen=self.window_size)
        self._total_actions = 0
        self._successful_actions = 0
        self._last_thought_norm = ""
        self._low_quality_streak = 0
        self._peak_window_quality: float | None = None

    def _emit_metric(self, name: str, value: float, labels: dict[str, Any]) -> None:
        if self.telemetry_client is None:
            return
        try:
            fn = getattr(self.telemetry_client, "record_metric", None)
            if callable(fn):
                fn(name, value, labels)
        except Exception as exc:
            logger.debug("quality_tracker.telemetry_error name=%s error=%s", name, exc)

    def _emit_event(self, name: str, payload: dict[str, Any]) -> None:
        if self.telemetry_client is None:
            return
        try:
            fn = getattr(self.telemetry_client, "record_event", None)
            if callable(fn):
                fn(name, payload)
        except Exception as exc:
            logger.debug("quality_tracker.telemetry_event_error name=%s error=%s", name, exc)

    @staticmethod
    def _extract_explicit_scores(result: Any) -> tuple[float | None, float | None]:
        explicit_score: float | None = None
        explicit_progress: float | None = None
        if isinstance(result, Mapping):
            raw_score = result.get("score")
            if isinstance(raw_score, (int, float)) and not isinstance(raw_score, bool):
                explicit_score = max(0.0, min(100.0, float(raw_score)))
            raw_progress = result.get("progress")
            if isinstance(raw_progress, (int, float)) and not isinstance(raw_progress, bool):
                explicit_progress = max(0.0, min(100.0, float(raw_progress)))
        return explicit_score, explicit_progress

    @staticmethod
    def _compute_token_efficiency(
        *,
        tokens_used: int,
        useful_tokens: int | None,
        explicit_score: float | None,
        success: bool,
        repeated: bool,
        result: Any,
    ) -> float:
        if tokens_used > 0:
            useful = (
                tokens_used
                if (useful_tokens is None and success and not repeated)
                else (int(tokens_used * 0.25) if useful_tokens is None else useful_tokens)
            )
            return max(0.0, min(1.0, useful / tokens_used))
        if explicit_score is not None:
            return explicit_score / 100.0
        if not success:
            return 0.20 if not repeated else 0.10
        if repeated:
            return 0.50
        has_payload = result is not None and result != "" and result != {}
        return 0.90 if has_payload else 0.78

    def _update_quality_streaks(self, overall: float) -> None:
        if overall < self.thresholds.early_stop_quality:
            self._low_quality_streak += 1
        else:
            self._low_quality_streak = 0

        deg_w = max(1, int(self.thresholds.degradation_window))
        if len(self._history) >= deg_w:
            deg_avg = sum(m.overall_quality for m in self._history[-deg_w:]) / deg_w
            if self._peak_window_quality is None or deg_avg > self._peak_window_quality:
                self._peak_window_quality = deg_avg

    def _compute_step_metrics(
        self,
        *,
        step_number: int,
        thought: str,
        action: str,
        result: Any,
        success: bool,
        tokens_used: int,
        useful_tokens: int | None,
        expected_steps: int | None,
        timestamp: datetime,
    ) -> QualityMetrics:
        _ = action
        self._total_actions += 1
        if success:
            self._successful_actions += 1
        self._recent_outcomes.append(bool(success))

        action_rate = self._successful_actions / self._total_actions
        window_action_rate = sum(1 for ok in self._recent_outcomes if ok) / len(
            self._recent_outcomes
        )
        explicit_score, explicit_progress = self._extract_explicit_scores(result)

        thought_norm = " ".join(thought.strip().lower().split())
        repeated = bool(thought_norm and thought_norm == self._last_thought_norm)
        self._last_thought_norm = thought_norm

        reasoning = (
            explicit_score
            if explicit_score is not None
            else _score_reasoning(thought, success=success, repeated_thought=repeated)
        )

        denom = max(1, expected_steps or self.expected_total_steps)
        if explicit_progress is not None:
            progress = explicit_progress
        elif explicit_score is not None:
            progress = explicit_score
        else:
            progress = max(0.0, min(100.0, (self._successful_actions / denom) * 100.0))

        token_eff = self._compute_token_efficiency(
            tokens_used=tokens_used,
            useful_tokens=useful_tokens,
            explicit_score=explicit_score,
            success=success,
            repeated=repeated,
            result=result,
        )
        overall_raw = (
            0.85 * explicit_score + 0.15 * (window_action_rate * 100.0)
            if explicit_score is not None
            else (
                0.35 * reasoning
                + 0.35 * (window_action_rate * 100.0)
                + 0.15 * progress
                + 0.15 * (token_eff * 100.0)
            )
        )
        overall = round(max(0.0, min(100.0, overall_raw)), 3)

        recent_scores = [m.overall_quality for m in self._history[-(self.window_size - 1) :]] + [
            overall
        ]
        window_overall = round(sum(recent_scores) / len(recent_scores), 3)
        cutoff = timestamp - timedelta(seconds=self.time_window_seconds)
        time_count = 1 + sum(1 for m in self._history if m.timestamp >= cutoff)

        metrics = QualityMetrics(
            timestamp=timestamp,
            step_number=step_number,
            task_progress=round(progress, 3),
            reasoning_quality=round(reasoning, 3),
            action_success_rate=round(action_rate, 4),
            token_efficiency=round(token_eff, 4),
            overall_quality=overall,
            window_overall_quality=window_overall,
            window_action_success_rate=round(window_action_rate, 4),
            window_time_count=time_count,
        )
        self._history.append(metrics)
        self._update_quality_streaks(overall)

        self.failure_count = 0
        self._emit_metric(
            "harness.quality.overall",
            metrics.overall_quality,
            {"agent_type": self.agent_type, "step": step_number},
        )
        self._emit_metric(
            "harness.quality.action_success_rate",
            metrics.action_success_rate,
            {"agent_type": self.agent_type},
        )
        return metrics

    async def track_step(
        self,
        step_number: int,
        thought: str,
        action: str,
        result: Any,
        success: bool,
        *,
        tokens_used: int = 0,
        useful_tokens: int | None = None,
        expected_steps: int | None = None,
        timestamp: datetime | None = None,
    ) -> QualityMetrics:
        """Compute and record quality metrics for one step without raising into callers."""
        ts = timestamp or datetime.now(UTC)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=UTC)
        if self.disabled:
            return self.get_current_metrics()
        try:
            return self._compute_step_metrics(
                step_number=step_number,
                thought=thought,
                action=action,
                result=result,
                success=success,
                tokens_used=tokens_used,
                useful_tokens=useful_tokens,
                expected_steps=expected_steps,
                timestamp=ts,
            )
        except Exception as exc:
            self.failure_count += 1
            self._emit_event(
                "harness.quality_tracker.error",
                {"agent_type": self.agent_type, "failures": self.failure_count, "error": str(exc)},
            )
            if self.failure_count >= self.max_consecutive_failures:
                self.disabled = True
                logger.warning(
                    "quality_tracker.disabled after %d consecutive failures: %s",
                    self.failure_count,
                    exc,
                )
            return self.get_current_metrics()

    async def check_quality_alerts(self) -> list[QualityAlert]:
        """Inspect sliding-window history and return active quality alerts."""
        if not self._history:
            return []
        latest = self._history[-1]
        alerts: list[QualityAlert] = []
        deg_w = max(1, int(self.thresholds.degradation_window))

        if len(self._history) >= deg_w * 2:
            recent_avg = sum(m.overall_quality for m in self._history[-deg_w:]) / deg_w
            baseline_avg = self._peak_window_quality or (
                sum(m.overall_quality for m in self._history[-2 * deg_w : -deg_w]) / deg_w
            )
            if baseline_avg > 0:
                drop_pct = ((baseline_avg - recent_avg) / baseline_avg) * 100.0
                if drop_pct > self.thresholds.degradation_drop_percent:
                    alerts.append(
                        QualityAlert(
                            type="degradation",
                            severity="warning",
                            message=(
                                f"Quality dropped {drop_pct:.1f}% (from {baseline_avg:.1f} to "
                                f"{recent_avg:.1f}) over the last {deg_w} steps."
                            ),
                            metrics=latest,
                        )
                    )

        if (
            latest.reasoning_quality < self.thresholds.acceptable_reasoning_quality
            or latest.window_action_success_rate < self.thresholds.acceptable_action_success_rate
        ):
            alerts.append(
                QualityAlert(
                    type="low_quality",
                    severity="warning",
                    message=(
                        f"Step {latest.step_number} quality below threshold "
                        f"(reasoning={latest.reasoning_quality:.1f}, "
                        f"window_success={latest.window_action_success_rate:.2f})."
                    ),
                    metrics=latest,
                )
            )

        if (
            len(self._history) >= 10
            and latest.task_progress < self.thresholds.acceptable_task_progress
        ):
            alerts.append(
                QualityAlert(
                    type="low_progress",
                    severity="warning",
                    message=(
                        f"Task progress ({latest.task_progress:.1f}%) below minimum "
                        f"{self.thresholds.acceptable_task_progress:.1f}% after 10 steps."
                    ),
                    metrics=latest,
                )
            )

        if self.should_stop_early():
            alerts.append(
                QualityAlert(
                    type="early_stop_recommended",
                    severity="critical",
                    message=(
                        f"Sustained quality below {self.thresholds.early_stop_quality:.1f} "
                        f"for {self._low_quality_streak} consecutive steps."
                    ),
                    metrics=latest,
                )
            )

        return alerts

    def should_stop_early(self) -> bool:
        """Return ``True`` on sustained quality below ``early_stop_quality``."""
        return self._low_quality_streak >= self.thresholds.early_stop_consecutive_steps

    def get_current_metrics(self) -> QualityMetrics:
        """Return the latest recorded :class:`QualityMetrics`, or a neutral baseline snapshot."""
        if self._history:
            return self._history[-1]
        return QualityMetrics(
            timestamp=datetime.now(UTC),
            step_number=0,
            task_progress=0.0,
            reasoning_quality=100.0,
            action_success_rate=1.0,
            token_efficiency=1.0,
            overall_quality=100.0,
            window_overall_quality=100.0,
            window_action_success_rate=1.0,
            window_time_count=0,
        )

    def get_quality_report(self) -> dict[str, Any]:
        """Produce a structured summary of real-time quality metrics across execution."""
        if not self._history:
            return {
                "steps_tracked": 0,
                "disabled": self.disabled,
                "mean_overall_quality": 0.0,
                "min_overall_quality": 0.0,
                "max_overall_quality": 0.0,
                "final_action_success_rate": 0.0,
                "early_stop_recommended": False,
                "low_quality_streak": 0,
            }
        scores = [m.overall_quality for m in self._history]
        return {
            "steps_tracked": len(self._history),
            "disabled": self.disabled,
            "mean_overall_quality": round(sum(scores) / len(scores), 3),
            "min_overall_quality": round(min(scores), 3),
            "max_overall_quality": round(max(scores), 3),
            "final_overall_quality": self._history[-1].overall_quality,
            "final_action_success_rate": self._history[-1].action_success_rate,
            "final_task_progress": self._history[-1].task_progress,
            "early_stop_recommended": self.should_stop_early(),
            "low_quality_streak": self._low_quality_streak,
        }

    def to_state(self) -> dict[str, Any]:
        """Serialize tracker history for lossless checkpoint/restore."""
        return {
            "disabled": self.disabled,
            "failure_count": self.failure_count,
            "total_actions": self._total_actions,
            "successful_actions": self._successful_actions,
            "last_thought_norm": self._last_thought_norm,
            "low_quality_streak": self._low_quality_streak,
            "peak_window_quality": self._peak_window_quality,
            "recent_outcomes": list(self._recent_outcomes),
            "history": [m.to_dict() for m in self._history],
        }

    def load_state(self, state: Mapping[str, Any]) -> None:
        """Restore tracker history captured by :meth:`to_state`."""
        self.disabled = bool(state.get("disabled", False))
        self.failure_count = int(state.get("failure_count", 0))
        self._total_actions = int(state.get("total_actions", 0))
        self._successful_actions = int(state.get("successful_actions", 0))
        self._last_thought_norm = str(state.get("last_thought_norm", ""))
        self._low_quality_streak = int(state.get("low_quality_streak", 0))
        raw_peak = state.get("peak_window_quality")
        self._peak_window_quality = float(raw_peak) if raw_peak is not None else None
        self._recent_outcomes = deque(
            (bool(x) for x in (state.get("recent_outcomes") or ())),
            maxlen=self.window_size,
        )
        self._history = [QualityMetrics.from_dict(m) for m in (state.get("history") or ())]


__all__ = [
    "PVSMetricsTelemetryAdapter",
    "QualityAlert",
    "QualityMetrics",
    "QualityThresholds",
    "QualityTracker",
    "TelemetryClient",
]
