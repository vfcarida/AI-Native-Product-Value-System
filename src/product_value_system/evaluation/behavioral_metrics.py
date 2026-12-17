"""Compact behavioral metrics data models and serialization helpers (W4-04 / ADR-008)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

MAX_EMBEDDED_SAMPLES = 200
MAX_PROFILE_BYTES_TARGET = 50 * 1024  # 50 KiB (NFR-1.3)

DEFAULT_BEHAVIORAL_WEIGHTS: dict[str, float] = {
    "tool_usage": 0.30,
    "reasoning_patterns": 0.25,
    "error_recovery": 0.25,
    "consistency": 0.20,
}


def downsample_floats(values: list[float], limit: int = MAX_EMBEDDED_SAMPLES) -> list[float]:
    """Deterministically cap sample vectors so serialized profiles stay well under 50 KiB."""
    if len(values) <= limit:
        return [round(float(v), 4) for v in values]
    step = (len(values) - 1) / max(1, limit - 1)
    return [round(float(values[round(i * step)]), 4) for i in range(limit)]


@dataclass(slots=True)
class OptimizationRecommendation:
    """Ranked, actionable optimization opportunity emitted by behavioral analysis."""

    category: str
    title: str
    description: str
    estimated_impact: str
    priority_score: float

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``OptimizationRecommendation`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "category": self.category,
            "title": self.title,
            "description": self.description,
            "estimated_impact": self.estimated_impact,
            "priority_score": round(float(self.priority_score), 3),
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> OptimizationRecommendation:
        """Construct a ``OptimizationRecommendation`` instance from a serialized dictionary.

        Args:
            raw: Input value for raw.

        Returns:
            OptimizationRecommendation: Computed result of ``from_dict``.
        """
        return cls(
            category=str(raw.get("category", "general")),
            title=str(raw.get("title", "")),
            description=str(raw.get("description", "")),
            estimated_impact=str(raw.get("estimated_impact", "")),
            priority_score=float(raw.get("priority_score", 0.0)),
        )


@dataclass(slots=True)
class ToolUsageMetrics:
    """Aggregated cross-trajectory tool execution telemetry and efficiency indicators."""

    total_calls: int = 0
    calls_by_tool: dict[str, int] = field(default_factory=dict)
    success_rate_by_tool: dict[str, float] = field(default_factory=dict)
    overall_success_rate: float = 1.0
    redundant_calls: int = 0
    redundancy_rate: float = 0.0
    redundant_by_tool: dict[str, int] = field(default_factory=dict)
    avg_latency_by_tool: dict[str, float] = field(default_factory=dict)
    latency_percentiles_by_tool: dict[str, dict[str, float]] = field(default_factory=dict)
    success_rate_by_context: dict[str, float] = field(default_factory=dict)
    optimal_sequences: list[dict[str, Any]] = field(default_factory=list)
    optimal_selection_score: float = 1.0
    per_trajectory_redundancy: list[float] = field(default_factory=list)
    recommendations: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``ToolUsageMetrics`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "total_calls": self.total_calls,
            "calls_by_tool": dict(self.calls_by_tool),
            "success_rate_by_tool": {k: round(v, 4) for k, v in self.success_rate_by_tool.items()},
            "overall_success_rate": round(self.overall_success_rate, 4),
            "redundant_calls": self.redundant_calls,
            "redundancy_rate": round(self.redundancy_rate, 4),
            "redundant_by_tool": dict(self.redundant_by_tool),
            "avg_latency_by_tool": {k: round(v, 3) for k, v in self.avg_latency_by_tool.items()},
            "latency_percentiles_by_tool": {
                k: {pk: round(pv, 3) for pk, pv in stats.items()}
                for k, stats in self.latency_percentiles_by_tool.items()
            },
            "success_rate_by_context": {
                k: round(v, 4) for k, v in list(self.success_rate_by_context.items())[:25]
            },
            "optimal_sequences": list(self.optimal_sequences[:10]),
            "optimal_selection_score": round(self.optimal_selection_score, 4),
            "per_trajectory_redundancy": downsample_floats(self.per_trajectory_redundancy),
            "recommendations": list(self.recommendations[:10]),
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> ToolUsageMetrics:
        """Construct a ``ToolUsageMetrics`` instance from a serialized dictionary.

        Args:
            raw: Input value for raw.

        Returns:
            ToolUsageMetrics: Computed result of ``from_dict``.
        """
        return cls(
            total_calls=int(raw.get("total_calls", 0)),
            calls_by_tool={str(k): int(v) for k, v in (raw.get("calls_by_tool") or {}).items()},
            success_rate_by_tool={
                str(k): float(v) for k, v in (raw.get("success_rate_by_tool") or {}).items()
            },
            overall_success_rate=float(raw.get("overall_success_rate", 1.0)),
            redundant_calls=int(raw.get("redundant_calls", 0)),
            redundancy_rate=float(raw.get("redundancy_rate", 0.0)),
            redundant_by_tool={
                str(k): int(v) for k, v in (raw.get("redundant_by_tool") or {}).items()
            },
            avg_latency_by_tool={
                str(k): float(v) for k, v in (raw.get("avg_latency_by_tool") or {}).items()
            },
            latency_percentiles_by_tool={
                str(k): {str(pk): float(pv) for pk, pv in pv_map.items()}
                for k, pv_map in (raw.get("latency_percentiles_by_tool") or {}).items()
            },
            success_rate_by_context={
                str(k): float(v) for k, v in (raw.get("success_rate_by_context") or {}).items()
            },
            optimal_sequences=list(raw.get("optimal_sequences") or ()),
            optimal_selection_score=float(raw.get("optimal_selection_score", 1.0)),
            per_trajectory_redundancy=[
                float(x) for x in (raw.get("per_trajectory_redundancy") or ())
            ],
            recommendations=[str(x) for x in (raw.get("recommendations") or ())],
        )


@dataclass(slots=True)
class ReasoningPatternMetrics:
    """Distribution, stability, correlations, and anti-patterns of agent reasoning styles."""

    primary_pattern: str = "hybrid"
    pattern_distribution: dict[str, float] = field(default_factory=dict)
    pattern_frequency: dict[str, int] = field(default_factory=dict)
    pattern_stability_score: float = 1.0
    success_by_pattern: dict[str, float] = field(default_factory=dict)
    success_correlation: dict[str, float] = field(default_factory=dict)
    reasoning_structures: dict[str, int] = field(default_factory=dict)
    detected_antipatterns: list[str] = field(default_factory=list)
    antipattern_counts: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``ReasoningPatternMetrics`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "primary_pattern": self.primary_pattern,
            "pattern_distribution": {k: round(v, 4) for k, v in self.pattern_distribution.items()},
            "pattern_frequency": dict(self.pattern_frequency),
            "pattern_stability_score": round(self.pattern_stability_score, 4),
            "success_by_pattern": {k: round(v, 4) for k, v in self.success_by_pattern.items()},
            "success_correlation": {k: round(v, 4) for k, v in self.success_correlation.items()},
            "reasoning_structures": dict(self.reasoning_structures),
            "detected_antipatterns": list(self.detected_antipatterns),
            "antipattern_counts": dict(self.antipattern_counts),
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> ReasoningPatternMetrics:
        """Construct a ``ReasoningPatternMetrics`` instance from a serialized dictionary.

        Args:
            raw: Input value for raw.

        Returns:
            ReasoningPatternMetrics: Computed result of ``from_dict``.
        """
        return cls(
            primary_pattern=str(raw.get("primary_pattern", "hybrid")),
            pattern_distribution={
                str(k): float(v) for k, v in (raw.get("pattern_distribution") or {}).items()
            },
            pattern_frequency={
                str(k): int(v) for k, v in (raw.get("pattern_frequency") or {}).items()
            },
            pattern_stability_score=float(raw.get("pattern_stability_score", 1.0)),
            success_by_pattern={
                str(k): float(v) for k, v in (raw.get("success_by_pattern") or {}).items()
            },
            success_correlation={
                str(k): float(v) for k, v in (raw.get("success_correlation") or {}).items()
            },
            reasoning_structures={
                str(k): int(v) for k, v in (raw.get("reasoning_structures") or {}).items()
            },
            detected_antipatterns=[str(x) for x in (raw.get("detected_antipatterns") or ())],
            antipattern_counts={
                str(k): int(v) for k, v in (raw.get("antipattern_counts") or {}).items()
            },
        )


@dataclass(slots=True)
class ErrorRecoveryMetrics:
    """Quantifies error prevalence, recovery strategies, speed, and resilience."""

    total_errors: int = 0
    error_rate: float = 0.0
    recovered_errors: int = 0
    recovery_rate: float = 1.0
    recovery_time_ms: float = 0.0
    avg_recovery_steps: float = 0.0
    strategy_distribution: dict[str, float] = field(default_factory=dict)
    resilience_score: float = 1.0
    recovery_trend: float = 0.0
    per_trajectory_recovery: list[float] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``ErrorRecoveryMetrics`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "total_errors": self.total_errors,
            "error_rate": round(self.error_rate, 4),
            "recovered_errors": self.recovered_errors,
            "recovery_rate": round(self.recovery_rate, 4),
            "recovery_time_ms": round(self.recovery_time_ms, 3),
            "avg_recovery_steps": round(self.avg_recovery_steps, 3),
            "strategy_distribution": {
                k: round(v, 4) for k, v in self.strategy_distribution.items()
            },
            "resilience_score": round(self.resilience_score, 4),
            "recovery_trend": round(self.recovery_trend, 4),
            "per_trajectory_recovery": downsample_floats(self.per_trajectory_recovery),
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> ErrorRecoveryMetrics:
        """Construct a ``ErrorRecoveryMetrics`` instance from a serialized dictionary.

        Args:
            raw: Input value for raw.

        Returns:
            ErrorRecoveryMetrics: Computed result of ``from_dict``.
        """
        return cls(
            total_errors=int(raw.get("total_errors", 0)),
            error_rate=float(raw.get("error_rate", 0.0)),
            recovered_errors=int(raw.get("recovered_errors", 0)),
            recovery_rate=float(raw.get("recovery_rate", 1.0)),
            recovery_time_ms=float(raw.get("recovery_time_ms", 0.0)),
            avg_recovery_steps=float(raw.get("avg_recovery_steps", 0.0)),
            strategy_distribution={
                str(k): float(v) for k, v in (raw.get("strategy_distribution") or {}).items()
            },
            resilience_score=float(raw.get("resilience_score", 1.0)),
            recovery_trend=float(raw.get("recovery_trend", 0.0)),
            per_trajectory_recovery=[float(x) for x in (raw.get("per_trajectory_recovery") or ())],
        )


@dataclass(slots=True)
class ConsistencyMetrics:
    """Measures decision stability across similar states and temperature sensitivity."""

    decision_consistency_score: float = 1.0
    state_consistency_score: float = 1.0
    similar_state_groups: int = 0
    consistent_decisions: int = 0
    total_comparable_decisions: int = 0
    contradictions_count: int = 0
    contradictions: list[dict[str, Any]] = field(default_factory=list)
    temperature_sensitivity: float = 0.0
    consistency_by_temperature: dict[str, float] = field(default_factory=dict)
    per_group_consistency: list[float] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``ConsistencyMetrics`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "decision_consistency_score": round(self.decision_consistency_score, 4),
            "state_consistency_score": round(self.state_consistency_score, 4),
            "similar_state_groups": self.similar_state_groups,
            "consistent_decisions": self.consistent_decisions,
            "total_comparable_decisions": self.total_comparable_decisions,
            "contradictions_count": self.contradictions_count,
            "contradictions": list(self.contradictions[:15]),
            "temperature_sensitivity": round(self.temperature_sensitivity, 4),
            "consistency_by_temperature": {
                str(k): round(v, 4) for k, v in self.consistency_by_temperature.items()
            },
            "per_group_consistency": downsample_floats(self.per_group_consistency),
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> ConsistencyMetrics:
        """Construct a ``ConsistencyMetrics`` instance from a serialized dictionary.

        Args:
            raw: Input value for raw.

        Returns:
            ConsistencyMetrics: Computed result of ``from_dict``.
        """
        return cls(
            decision_consistency_score=float(raw.get("decision_consistency_score", 1.0)),
            state_consistency_score=float(raw.get("state_consistency_score", 1.0)),
            similar_state_groups=int(raw.get("similar_state_groups", 0)),
            consistent_decisions=int(raw.get("consistent_decisions", 0)),
            total_comparable_decisions=int(raw.get("total_comparable_decisions", 0)),
            contradictions_count=int(raw.get("contradictions_count", 0)),
            contradictions=list(raw.get("contradictions") or ()),
            temperature_sensitivity=float(raw.get("temperature_sensitivity", 0.0)),
            consistency_by_temperature={
                str(k): float(v) for k, v in (raw.get("consistency_by_temperature") or {}).items()
            },
            per_group_consistency=[float(x) for x in (raw.get("per_group_consistency") or ())],
        )


@dataclass(slots=True)
class BehavioralProfile:
    """Aggregated multi-trajectory behavioral snapshot for a single agent type (<50 KiB JSON)."""

    agent_type: str = "unknown"
    trajectory_count: int = 0
    tool_usage: ToolUsageMetrics = field(default_factory=ToolUsageMetrics)
    reasoning_patterns: ReasoningPatternMetrics = field(default_factory=ReasoningPatternMetrics)
    error_recovery: ErrorRecoveryMetrics = field(default_factory=ErrorRecoveryMetrics)
    consistency: ConsistencyMetrics = field(default_factory=ConsistencyMetrics)
    overall_score: float = 0.0
    recommendations: list[str] = field(default_factory=list)
    ranked_optimizations: list[OptimizationRecommendation] = field(default_factory=list)
    created_at: str = field(
        default_factory=lambda: datetime.now(UTC).isoformat().replace("+00:00", "Z")
    )
    insufficient_data: bool = False
    failed_analyzers: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``BehavioralProfile`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "schema_version": "1.0",
            "agent_type": self.agent_type,
            "trajectory_count": self.trajectory_count,
            "created_at": self.created_at,
            "overall_score": round(self.overall_score, 2),
            "insufficient_data": self.insufficient_data,
            "tool_usage": self.tool_usage.to_dict(),
            "reasoning_patterns": self.reasoning_patterns.to_dict(),
            "error_recovery": self.error_recovery.to_dict(),
            "consistency": self.consistency.to_dict(),
            "recommendations": list(self.recommendations[:15]),
            "ranked_optimizations": [r.to_dict() for r in self.ranked_optimizations[:5]],
            "failed_analyzers": dict(self.failed_analyzers),
            "warnings": list(self.warnings),
            "metadata": dict(self.metadata),
        }

    def to_json(self, *, indent: int | None = None) -> str:
        """Execute to json for ``BehavioralProfile``.

        Args:
            indent: Input value for indent.

        Returns:
            str: Computed result of ``to_json``.
        """
        return json.dumps(self.to_dict(), indent=indent, separators=None if indent else (",", ":"))

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> BehavioralProfile:
        """Construct a ``BehavioralProfile`` instance from a serialized dictionary.

        Args:
            raw: Input value for raw.

        Returns:
            BehavioralProfile: Computed result of ``from_dict``.
        """
        return cls(
            agent_type=str(raw.get("agent_type", "unknown")),
            trajectory_count=int(raw.get("trajectory_count", 0)),
            tool_usage=ToolUsageMetrics.from_dict(raw.get("tool_usage") or {}),
            reasoning_patterns=ReasoningPatternMetrics.from_dict(
                raw.get("reasoning_patterns") or {}
            ),
            error_recovery=ErrorRecoveryMetrics.from_dict(raw.get("error_recovery") or {}),
            consistency=ConsistencyMetrics.from_dict(raw.get("consistency") or {}),
            overall_score=float(raw.get("overall_score", 0.0)),
            recommendations=[str(x) for x in (raw.get("recommendations") or ())],
            ranked_optimizations=[
                OptimizationRecommendation.from_dict(item)
                for item in (raw.get("ranked_optimizations") or ())
            ],
            created_at=str(
                raw.get("created_at") or datetime.now(UTC).isoformat().replace("+00:00", "Z")
            ),
            insufficient_data=bool(raw.get("insufficient_data", False)),
            failed_analyzers={
                str(k): str(v) for k, v in (raw.get("failed_analyzers") or {}).items()
            },
            warnings=[str(x) for x in (raw.get("warnings") or ())],
            metadata=dict(raw.get("metadata") or {}),
        )

    @classmethod
    def from_json(cls, payload: str) -> BehavioralProfile:
        """Execute from json for ``BehavioralProfile``.

        Args:
            payload: Input value for payload.

        Returns:
            BehavioralProfile: Computed result of ``from_json``.
        """
        return cls.from_dict(json.loads(payload))

    def save(self, path: str | Path) -> Path:
        """Execute save for ``BehavioralProfile``.

        Args:
            path: Input value for path.

        Returns:
            Path: Computed result of ``save``.
        """
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(self.to_json(indent=2) + "\n", encoding="utf-8")
        return target

    @classmethod
    def load(cls, path: str | Path) -> BehavioralProfile:
        """Execute load for ``BehavioralProfile``.

        Args:
            path: Input value for path.

        Returns:
            BehavioralProfile: Computed result of ``load``.
        """
        return cls.from_json(Path(path).read_text(encoding="utf-8"))


@dataclass(slots=True)
class BehavioralRegression:
    """Outcome of comparing a current :class:`BehavioralProfile` against a baseline."""

    detected: bool
    changed_metrics: list[str] = field(default_factory=list)
    severity: str = "none"  # "none" | "warning" | "critical"
    before_values: dict[str, float] = field(default_factory=dict)
    after_values: dict[str, float] = field(default_factory=dict)
    deltas: dict[str, float] = field(default_factory=dict)
    statistical_tests: dict[str, float] = field(default_factory=dict)
    test_method: str = "mann_whitney"
    explanation: str = ""
    bootstrapped: bool = False
    stale_baseline: bool = False
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``BehavioralRegression`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "detected": self.detected,
            "changed_metrics": list(self.changed_metrics),
            "severity": self.severity,
            "before_values": {k: round(v, 4) for k, v in self.before_values.items()},
            "after_values": {k: round(v, 4) for k, v in self.after_values.items()},
            "deltas": {k: round(v, 4) for k, v in self.deltas.items()},
            "statistical_tests": {k: round(v, 6) for k, v in self.statistical_tests.items()},
            "test_method": self.test_method,
            "explanation": self.explanation,
            "bootstrapped": self.bootstrapped,
            "stale_baseline": self.stale_baseline,
            "warnings": list(self.warnings),
        }


@dataclass(slots=True)
class BehavioralComparison:
    """High-level diff combining composite delta and regression detection output."""

    baseline_agent: str
    current_agent: str
    overall_score_delta: float
    metric_deltas: dict[str, float]
    regression: BehavioralRegression
    summary: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``BehavioralComparison`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "baseline_agent": self.baseline_agent,
            "current_agent": self.current_agent,
            "overall_score_delta": round(self.overall_score_delta, 2),
            "metric_deltas": {k: round(v, 4) for k, v in self.metric_deltas.items()},
            "regression": self.regression.to_dict(),
            "summary": self.summary,
        }


__all__ = [
    "BehavioralComparison",
    "BehavioralProfile",
    "BehavioralRegression",
    "ConsistencyMetrics",
    "DEFAULT_BEHAVIORAL_WEIGHTS",
    "ErrorRecoveryMetrics",
    "MAX_EMBEDDED_SAMPLES",
    "MAX_PROFILE_BYTES_TARGET",
    "OptimizationRecommendation",
    "ReasoningPatternMetrics",
    "ToolUsageMetrics",
    "downsample_floats",
]
