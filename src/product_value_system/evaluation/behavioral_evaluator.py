"""Unified behavioral evaluator aggregating all cross-trajectory analyzers (W4-04 / ADR-008)."""

from __future__ import annotations

import inspect
import json
import logging
import os
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Literal, cast

from product_value_system.evaluation.behavioral_metrics import (
    DEFAULT_BEHAVIORAL_WEIGHTS,
    BehavioralComparison,
    BehavioralProfile,
    ConsistencyMetrics,
    ErrorRecoveryMetrics,
    OptimizationRecommendation,
    ReasoningPatternMetrics,
    ToolUsageMetrics,
)
from product_value_system.evaluation.behavioral_regression_detector import (
    BehavioralRegressionDetector,
    StatisticalTestName,
)
from product_value_system.evaluation.decision_consistency_checker import (
    DecisionConsistencyChecker,
)
from product_value_system.evaluation.error_recovery_evaluator import ErrorRecoveryEvaluator
from product_value_system.evaluation.reasoning_pattern_detector import ReasoningPatternDetector
from product_value_system.evaluation.tool_usage_analyzer import ToolUsageAnalyzer
from product_value_system.evaluation.trajectory import Trajectory

logger = logging.getLogger(__name__)

BEHAVIORAL_EVAL_ENV_VAR = "ENABLE_BEHAVIORAL_EVALUATION"
MIN_ANALYZER_SUCCESS_RATIO = 0.60


def is_behavioral_evaluation_enabled(explicit: bool | None = None) -> bool:
    """Return effective opt-in behavioral evaluation flag (default ``False`` for Wave 4)."""
    if explicit is not None:
        return bool(explicit)
    raw = os.getenv(BEHAVIORAL_EVAL_ENV_VAR, "false").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def load_trajectories_from_jsonl(path: str | Path) -> list[Trajectory]:
    """Load W4-01 trajectories from raw JSONL rows or reference-wrapped ``{'trajectory': ...}``."""
    trajectories: list[Trajectory] = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for line in handle:
            raw = line.strip()
            if not raw:
                continue
            parsed = json.loads(raw)
            body = (
                parsed["trajectory"]
                if isinstance(parsed, dict) and "trajectory" in parsed
                else parsed
            )
            trajectories.append(Trajectory.from_dict(body))
    return trajectories


def _score_tool_usage(m: ToolUsageMetrics) -> float:
    return max(0.0, min(100.0, m.optimal_selection_score * 100.0))


def _score_reasoning(m: ReasoningPatternMetrics, trajectory_count: int) -> float:
    base = 70.0 + 30.0 * m.pattern_stability_score
    total_ap = sum(m.antipattern_counts.values())
    penalty = (total_ap / max(1, trajectory_count)) * 45.0
    return max(0.0, min(100.0, base - penalty))


def _score_error_recovery(m: ErrorRecoveryMetrics) -> float:
    return max(0.0, min(100.0, (0.50 * m.recovery_rate + 0.50 * m.resilience_score) * 100.0))


def _score_consistency(m: ConsistencyMetrics) -> float:
    contradiction_penalty = min(35.0, m.contradictions_count * 10.0)
    raw = (0.75 * m.decision_consistency_score + 0.25 * m.state_consistency_score) * 100.0
    return max(0.0, min(100.0, raw - contradiction_penalty))


def _build_ranked_optimizations(
    tool_m: ToolUsageMetrics,
    reason_m: ReasoningPatternMetrics,
    err_m: ErrorRecoveryMetrics,
    cons_m: ConsistencyMetrics,
) -> list[OptimizationRecommendation]:
    items: list[OptimizationRecommendation] = []

    if tool_m.total_calls > 0 and tool_m.redundant_calls > 0:
        pct = round(tool_m.redundancy_rate * 100.0, 1)
        items.append(
            OptimizationRecommendation(
                category="tool_usage",
                title="Cache redundant identical tool calls",
                description=(
                    f"{tool_m.redundant_calls} of {tool_m.total_calls} tool calls ({pct}%) "
                    "repeated identical inputs inside the deduplication window."
                ),
                estimated_impact=f"~{pct}% reduction in tool call cost and latency",
                priority_score=min(100.0, 40.0 + pct * 1.5),
            )
        )

    for tool, rate in sorted(tool_m.success_rate_by_tool.items(), key=lambda kv: kv[1]):
        if rate < 0.85:
            fail_pct = round((1.0 - rate) * 100.0, 1)
            items.append(
                OptimizationRecommendation(
                    category="tool_usage",
                    title=f"Harden tool schema and validation for '{tool}'",
                    description=f"Tool '{tool}' failed {fail_pct}% of invocations.",
                    estimated_impact=f"Recover up to {fail_pct}% failing '{tool}' executions",
                    priority_score=min(98.0, 35.0 + fail_pct),
                )
            )
            break

    for tool, avg_ms in sorted(
        tool_m.avg_latency_by_tool.items(), key=lambda kv: kv[1], reverse=True
    ):
        if avg_ms >= 800.0:
            items.append(
                OptimizationRecommendation(
                    category="latency",
                    title=f"Reduce execution latency for '{tool}'",
                    description=f"Tool '{tool}' averages {avg_ms:.0f}ms per call.",
                    estimated_impact="20–40% faster end-to-end turn latency via batching/caching",
                    priority_score=min(90.0, 30.0 + avg_ms / 40.0),
                )
            )
            break

    if err_m.total_errors > 0 and err_m.recovery_rate < 0.85:
        gap = round((1.0 - err_m.recovery_rate) * 100.0, 1)
        items.append(
            OptimizationRecommendation(
                category="error_recovery",
                title="Strengthen fallback and adaptation prompts on tool errors",
                description=(
                    f"Only {round(err_m.recovery_rate * 100.0, 1)}% of {err_m.total_errors} "
                    "errors recovered cleanly."
                ),
                estimated_impact=f"Close up to {gap} pp of unrecovered execution failures",
                priority_score=min(96.0, 38.0 + gap),
            )
        )

    if cons_m.contradictions_count > 0 or cons_m.decision_consistency_score < 0.85:
        gap = round((1.0 - cons_m.decision_consistency_score) * 100.0, 1)
        cons_pct = round(cons_m.decision_consistency_score * 100.0, 1)
        items.append(
            OptimizationRecommendation(
                category="consistency",
                title="Clarify decision criteria and lower sampling temperature",
                description=(
                    f"Decision consistency is {cons_pct}% "
                    f"with {cons_m.contradictions_count} contradictory state group(s)."
                ),
                estimated_impact=f"Improve repeatability by up to +{gap} pp",
                priority_score=min(95.0, 32.0 + gap + cons_m.contradictions_count * 8.0),
            )
        )

    if reason_m.detected_antipatterns:
        names = ", ".join(reason_m.detected_antipatterns[:3])
        items.append(
            OptimizationRecommendation(
                category="reasoning_patterns",
                title=f"Eliminate reasoning anti-patterns ({names})",
                description=(
                    "Add explicit evidence-check and reflection guardrails to prevent "
                    f"{names} before issuing final answers."
                ),
                estimated_impact="10–25% fewer wasted reasoning turns and higher reliability",
                priority_score=min(92.0, 35.0 + len(reason_m.detected_antipatterns) * 12.0),
            )
        )

    items.sort(key=lambda r: r.priority_score, reverse=True)
    return items[:5]


def _as_dict(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if hasattr(value, "model_dump"):
        return dict(value.model_dump())
    if isinstance(value, Mapping):
        return dict(value)
    raise TypeError(f"Expected mapping or Pydantic model, got {type(value).__name__}")


class BehavioralEvaluator:
    """Fault-tolerant aggregator uniting all behavioral analyzers with ranked insights."""

    def __init__(
        self,
        tool_analyzer: ToolUsageAnalyzer | None = None,
        pattern_detector: ReasoningPatternDetector | None = None,
        error_evaluator: ErrorRecoveryEvaluator | None = None,
        consistency_checker: DecisionConsistencyChecker | None = None,
        config: Mapping[str, Any] | None = None,
        *,
        extra_analyzers: Mapping[str, Callable[[list[Trajectory]], Any]] | None = None,
    ) -> None:
        cfg = _as_dict(config)
        self.tool_analyzer = tool_analyzer or ToolUsageAnalyzer(
            redundancy_threshold_seconds=float(cfg.get("redundancy_threshold_seconds", 5.0))
        )
        self.pattern_detector = pattern_detector or ReasoningPatternDetector()
        self.error_evaluator = error_evaluator or ErrorRecoveryEvaluator()
        self.consistency_checker = consistency_checker or DecisionConsistencyChecker(
            similarity_threshold=float(cfg.get("similarity_threshold", 0.85))
        )
        self.min_trajectories = int(cfg.get("min_trajectories", 5))
        self.enabled_flags: dict[str, bool] = {
            "tool_usage": bool(cfg.get("tool_usage_enabled", True)),
            "reasoning_patterns": bool(cfg.get("reasoning_patterns_enabled", True)),
            "error_recovery": bool(cfg.get("error_recovery_enabled", True)),
            "consistency": bool(cfg.get("consistency_enabled", True)),
        }
        raw_weights = cfg.get("weights")
        self.weights = dict(DEFAULT_BEHAVIORAL_WEIGHTS)
        if isinstance(raw_weights, Mapping):
            for k, v in raw_weights.items():
                if k in self.weights:
                    self.weights[k] = max(0.0, float(v))
        self.regression_config = _as_dict(cfg.get("regression_detection"))
        self.baseline_config = _as_dict(cfg.get("baselines"))
        self.extra_analyzers: dict[str, Callable[[list[Trajectory]], Any]] = dict(
            extra_analyzers or {}
        )

    @classmethod
    def from_config(
        cls,
        config_path: str | Path = "config/behavioral_evaluation.yaml",
    ) -> BehavioralEvaluator:
        """Instantiate an evaluator validated strictly by ``BehavioralEvaluationConfigFile``."""
        from product_value_system.contracts.config_schemas import (
            BehavioralEvaluationConfigFile,
            validate_config_file,
        )

        validated = validate_config_file(config_path, BehavioralEvaluationConfigFile)
        raw = _as_dict(validated)
        be = _as_dict(raw.get("behavioral_evaluation"))
        tu = _as_dict(be.get("tool_usage"))
        rp = _as_dict(be.get("reasoning_patterns"))
        er = _as_dict(be.get("error_recovery"))
        co = _as_dict(be.get("consistency"))
        flat_cfg: dict[str, Any] = {
            "min_trajectories": int(be.get("min_trajectories", 10)),
            "redundancy_threshold_seconds": float(tu.get("redundancy_threshold_seconds", 5.0)),
            "similarity_threshold": float(co.get("similarity_threshold", 0.85)),
            "tool_usage_enabled": bool(tu.get("enabled", True)),
            "reasoning_patterns_enabled": bool(rp.get("enabled", True)),
            "error_recovery_enabled": bool(er.get("enabled", True)),
            "consistency_enabled": bool(co.get("enabled", True)),
            "weights": {
                "tool_usage": float(tu.get("weight", 0.30)),
                "reasoning_patterns": float(rp.get("weight", 0.25)),
                "error_recovery": float(er.get("weight", 0.25)),
                "consistency": float(co.get("weight", 0.20)),
            },
            "regression_detection": _as_dict(raw.get("regression_detection")),
            "baselines": _as_dict(raw.get("baselines")),
        }
        return cls(config=flat_cfg)

    def build_regression_detector(
        self,
        baseline: BehavioralProfile | None,
        *,
        baseline_path: str | Path | None = None,
    ) -> BehavioralRegressionDetector:
        """Construct a :class:`BehavioralRegressionDetector` using loaded YAML settings."""
        rc = self.regression_config
        bc = self.baseline_config
        blocking = _as_dict(rc.get("blocking"))
        test_name = cast(StatisticalTestName, str(rc.get("statistical_test", "mann_whitney")))
        return BehavioralRegressionDetector(
            baseline=baseline,
            thresholds=_as_dict(rc.get("thresholds")) or None,
            statistical_test=test_name,
            significance_level=float(rc.get("significance_level", 0.05)),
            blocking_enabled=bool(blocking.get("enabled", True)),
            severity_to_block=list(blocking.get("severity_to_block") or ("critical",)),
            max_baseline_age_days=int(bc.get("max_age_days", 30)),
            baseline_path=baseline_path,
        )

    async def analyze(
        self,
        trajectories: list[Trajectory],
        agent_type: str,
    ) -> BehavioralProfile:
        """Run all enabled behavioral analyzers concurrently-safely with >= 60% fault tolerance."""
        warnings: list[str] = []
        insufficient = len(trajectories) < max(5, self.min_trajectories)
        if insufficient:
            warnings.append(
                f"Insufficient data for high-confidence profiling: received {len(trajectories)} "
                f"trajectory(ies), recommended minimum is {max(5, self.min_trajectories)}."
            )

        tool_m = ToolUsageMetrics()
        reason_m = ReasoningPatternMetrics()
        err_m = ErrorRecoveryMetrics()
        cons_m = ConsistencyMetrics()
        failed: dict[str, str] = {}
        dim_scores: dict[str, float] = {}
        attempted = 0
        succeeded = 0

        async def _run_core(name: str, coro_fn: Callable[[], Any]) -> Any | None:
            nonlocal attempted, succeeded
            if not self.enabled_flags.get(name, True):
                return None
            attempted += 1
            try:
                res = coro_fn()
                val = await res if inspect.isawaitable(res) else res
                succeeded += 1
                return val
            except Exception as exc:
                failed[name] = f"{type(exc).__name__}: {exc}"
                warnings.append(f"Analyzer '{name}' failed: {exc}")
                logger.warning("behavioral_evaluator.analyzer_failed name=%s error=%s", name, exc)
                return None

        t_res = await _run_core("tool_usage", lambda: self.tool_analyzer.analyze(trajectories))
        if isinstance(t_res, ToolUsageMetrics):
            tool_m = t_res
            dim_scores["tool_usage"] = _score_tool_usage(tool_m)

        r_res = await _run_core(
            "reasoning_patterns", lambda: self.pattern_detector.analyze(trajectories)
        )
        if isinstance(r_res, ReasoningPatternMetrics):
            reason_m = r_res
            dim_scores["reasoning_patterns"] = _score_reasoning(reason_m, len(trajectories))

        e_res = await _run_core(
            "error_recovery", lambda: self.error_evaluator.analyze(trajectories)
        )
        if isinstance(e_res, ErrorRecoveryMetrics):
            err_m = e_res
            dim_scores["error_recovery"] = _score_error_recovery(err_m)

        c_res = await _run_core(
            "consistency", lambda: self.consistency_checker.analyze(trajectories)
        )
        if isinstance(c_res, ConsistencyMetrics):
            cons_m = c_res
            dim_scores["consistency"] = _score_consistency(cons_m)

        extra_meta: dict[str, Any] = {}
        for ext_name, ext_fn in self.extra_analyzers.items():
            attempted += 1
            try:
                raw_ext = ext_fn(trajectories)
                extra_meta[ext_name] = await raw_ext if inspect.isawaitable(raw_ext) else raw_ext
                succeeded += 1
            except Exception as exc:
                failed[ext_name] = f"{type(exc).__name__}: {exc}"
                warnings.append(f"Custom analyzer '{ext_name}' failed: {exc}")

        if attempted > 0 and (succeeded / attempted) < MIN_ANALYZER_SUCCESS_RATIO:
            raise RuntimeError(
                f"Behavioral evaluation failed: only {succeeded}/{attempted} analyzers succeeded "
                f"(minimum required ratio: {MIN_ANALYZER_SUCCESS_RATIO:.0%}). Errors: {failed}"
            )

        weight_sum = sum(self.weights[k] for k in dim_scores)
        if weight_sum > 0:
            overall = sum(dim_scores[k] * self.weights[k] for k in dim_scores) / weight_sum
        else:
            overall = 0.0

        ranked = _build_ranked_optimizations(tool_m, reason_m, err_m, cons_m)
        recommendations = list(tool_m.recommendations)
        for opt in ranked:
            summary_line = (
                f"[{opt.category}] {opt.title}: {opt.description} ({opt.estimated_impact})"
            )
            if summary_line not in recommendations:
                recommendations.append(summary_line)

        return BehavioralProfile(
            agent_type=agent_type,
            trajectory_count=len(trajectories),
            tool_usage=tool_m,
            reasoning_patterns=reason_m,
            error_recovery=err_m,
            consistency=cons_m,
            overall_score=round(overall, 2),
            recommendations=recommendations[:15],
            ranked_optimizations=ranked,
            insufficient_data=insufficient,
            failed_analyzers=failed,
            warnings=warnings,
            metadata={"extra_analyzers": extra_meta} if extra_meta else {},
        )

    async def compare_profiles(
        self,
        baseline: BehavioralProfile,
        current: BehavioralProfile,
        *,
        detector: BehavioralRegressionDetector | None = None,
    ) -> BehavioralComparison:
        """Compare two profiles and attach regression diagnostics."""
        reg_detector = detector or self.build_regression_detector(baseline)
        regression = await reg_detector.detect(current)
        overall_delta = round(current.overall_score - baseline.overall_score, 2)
        metric_deltas = {
            "overall_score": overall_delta,
            "tool_usage_redundancy": round(
                current.tool_usage.redundancy_rate - baseline.tool_usage.redundancy_rate, 4
            ),
            "tool_success_rate": round(
                current.tool_usage.overall_success_rate - baseline.tool_usage.overall_success_rate,
                4,
            ),
            "consistency_score": round(
                current.consistency.decision_consistency_score
                - baseline.consistency.decision_consistency_score,
                4,
            ),
            "error_recovery_rate": round(
                current.error_recovery.recovery_rate - baseline.error_recovery.recovery_rate, 4
            ),
            "resilience_score": round(
                current.error_recovery.resilience_score - baseline.error_recovery.resilience_score,
                4,
            ),
            "pattern_stability": round(
                current.reasoning_patterns.pattern_stability_score
                - baseline.reasoning_patterns.pattern_stability_score,
                4,
            ),
        }
        status: Literal["REGRESSION", "STABLE"] = "REGRESSION" if regression.detected else "STABLE"
        summary = (
            f"[{status}] Agent '{current.agent_type}' overall score: "
            f"{baseline.overall_score:.1f} -> {current.overall_score:.1f} ({overall_delta:+.1f}). "
            f"{regression.explanation}"
        )
        return BehavioralComparison(
            baseline_agent=baseline.agent_type,
            current_agent=current.agent_type,
            overall_score_delta=overall_delta,
            metric_deltas=metric_deltas,
            regression=regression,
            summary=summary,
        )

    @staticmethod
    def format_report(profile: BehavioralProfile) -> str:
        """Render a concise plain-language summary suitable for product managers and engineers."""
        lines = [
            f"# Behavioral Evaluation Report — {profile.agent_type}",
            f"- Trajectories analyzed: {profile.trajectory_count}"
            + (" (insufficient data warning)" if profile.insufficient_data else ""),
            f"- Composite behavioral score: {profile.overall_score:.1f} / 100",
            f"- Tool calls: {profile.tool_usage.total_calls} total, "
            f"{profile.tool_usage.overall_success_rate * 100:.1f}% succeeded, "
            f"{profile.tool_usage.redundancy_rate * 100:.1f}% redundant",
            f"- Reasoning style: {profile.reasoning_patterns.primary_pattern} "
            f"(stability {profile.reasoning_patterns.pattern_stability_score * 100:.1f}%)",
            f"- Error recovery: {profile.error_recovery.total_errors} error(s), "
            f"{profile.error_recovery.recovery_rate * 100:.1f}% recovered "
            f"(resilience {profile.error_recovery.resilience_score * 100:.1f}%)",
            f"- Decision consistency: {profile.consistency.decision_consistency_score * 100:.1f}% "
            f"({profile.consistency.contradictions_count} contradiction(s))",
        ]
        if profile.ranked_optimizations:
            lines.append("\n## Top Optimization Opportunities")
            for idx, opt in enumerate(profile.ranked_optimizations, start=1):
                lines.append(
                    f"{idx}. **{opt.title}** — {opt.description} Impact: {opt.estimated_impact}."
                )
        if profile.warnings:
            lines.append("\n## Warnings")
            for warn in profile.warnings:
                lines.append(f"- {warn}")
        return "\n".join(lines)


__all__ = [
    "BEHAVIORAL_EVAL_ENV_VAR",
    "BehavioralEvaluator",
    "MIN_ANALYZER_SUCCESS_RATIO",
    "is_behavioral_evaluation_enabled",
    "load_trajectories_from_jsonl",
]
