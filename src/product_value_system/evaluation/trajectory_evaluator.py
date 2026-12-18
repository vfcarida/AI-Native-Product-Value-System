"""
Weighted rubric trajectory evaluator, anti-pattern detector, and Markdown reporting (W4-01).

Preserves the legacy EVO-012 evaluator in ``trajectory_eval.py`` while exposing the
pluggable W4-01 ``TrajectoryEvaluator`` API (0–100 aggregate score, fault-tolerant
judge execution, 5 anti-pattern detectors, YAML configuration loading, and human/reference
agreement helpers built atop ``judge_calibration.compute_cohens_kappa``).
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from product_value_system.evaluation.judge_calibration import compute_cohens_kappa
from product_value_system.evaluation.judges.base_judge import (
    BaseJudge,
    JudgeResult,
    clamp,
    has_error_signal,
    is_read_action,
    jaccard_similarity,
    stringify_value,
    tokenize,
)
from product_value_system.evaluation.judges.coherence_judge import AMNESIA_PHRASES, CoherenceJudge
from product_value_system.evaluation.judges.efficiency_judge import EfficiencyJudge
from product_value_system.evaluation.judges.error_recovery_judge import ErrorRecoveryJudge
from product_value_system.evaluation.judges.reasoning_quality_judge import (
    CIRCULAR_PHRASES,
    ReasoningQualityJudge,
)
from product_value_system.evaluation.trajectory import Trajectory

if TYPE_CHECKING:
    from product_value_system.evaluation.trajectory_capture import AgentTrajectory

logger = logging.getLogger(__name__)

DEFAULT_WEIGHTS: dict[str, float] = {
    "reasoning_quality": 0.35,
    "efficiency": 0.25,
    "error_recovery": 0.20,
    "coherence": 0.20,
}

BENIGN_GENERIC_TOOLS: frozenset[str] = frozenset(
    {
        "analyze",
        "calculate",
        "check",
        "compare",
        "fetch",
        "final",
        "final_answer",
        "finish",
        "format",
        "get",
        "inspect",
        "list",
        "load",
        "log",
        "lookup",
        "plan",
        "query",
        "read",
        "report",
        "respond",
        "retrieve",
        "review",
        "search",
        "summarize",
        "synthesize",
        "validate",
        "verify",
        "write",
    }
)


@dataclass
class AntiPatternConfig:
    """Thresholds controlling behavioral anti-pattern detection."""

    infinite_loop_threshold: int = 10
    retry_threshold: int = 5
    circular_reasoning_enabled: bool = True
    context_loss_enabled: bool = True
    irrelevant_action_enabled: bool = True
    circular_similarity_threshold: float = 0.78


def _coerce_w4_trajectory(item: Trajectory | AgentTrajectory | Mapping[str, Any]) -> Trajectory:
    if isinstance(item, Trajectory):
        return item
    if isinstance(item, Mapping):
        return Trajectory.from_dict(item)
    return Trajectory.from_agent_trajectory(item)


def _has_infinite_loop(trajectory: Trajectory, cfg: AntiPatternConfig) -> bool:
    """Return True if any tool action exceeds ``cfg.infinite_loop_threshold`` repetitions."""
    action_counts: Counter[str] = Counter(
        step.action.strip().lower() for step in trajectory.steps if step.uses_tool
    )
    return any(count > cfg.infinite_loop_threshold for count in action_counts.values())


def _has_excessive_retries(trajectory: Trajectory, cfg: AntiPatternConfig) -> bool:
    """Return True if error signals or retries exceed ``cfg.retry_threshold``."""
    failed_attempts = sum(1 for step in trajectory.steps if has_error_signal(step))
    return failed_attempts > cfg.retry_threshold or trajectory.retries > cfg.retry_threshold


def _has_circular_reasoning(trajectory: Trajectory, cfg: AntiPatternConfig) -> bool:
    """Return True on tautological phrases or repeated near-identical thoughts."""
    if not cfg.circular_reasoning_enabled:
        return False
    seen_thoughts: list[set[str]] = []
    exact_counts: Counter[str] = Counter()
    similar_pairs = 0
    for step in trajectory.steps:
        cleaned = " ".join(step.thought.strip().lower().split())
        if not cleaned:
            continue
        if any(phrase in cleaned for phrase in CIRCULAR_PHRASES):
            return True
        exact_counts[cleaned] += 1
        tokens = tokenize(cleaned)
        if len(tokens) >= 6:
            if any(
                jaccard_similarity(tokens, prev) >= cfg.circular_similarity_threshold
                for prev in seen_thoughts
            ):
                similar_pairs += 1
            seen_thoughts.append(tokens)
    return similar_pairs >= 2 or any(
        cnt >= 3 for text, cnt in exact_counts.items() if len(text.split()) >= 4
    )


def _has_context_loss(trajectory: Trajectory, cfg: AntiPatternConfig) -> bool:
    """Return True on explicit amnesia cues or duplicate already-succeeded reads."""
    if not cfg.context_loss_enabled:
        return False
    succeeded_reads: set[str] = set()
    for step in trajectory.steps:
        if any(phrase in step.thought.lower() for phrase in AMNESIA_PHRASES):
            return True
        if not (step.uses_tool and is_read_action(step.action)):
            continue
        sig = step.action_signature()
        if sig in succeeded_reads:
            return True
        if not has_error_signal(step):
            succeeded_reads.add(sig)
    return False


def _stem_plural_tokens(tokens: set[str]) -> set[str]:
    """Strip simple trailing ``s`` pluralization for lexical overlap matching."""
    return {
        tok[:-1] if len(tok) > 4 and tok.endswith("s") and not tok.endswith("ss") else tok
        for tok in tokens
    }


def _has_irrelevant_actions(trajectory: Trajectory, cfg: AntiPatternConfig) -> bool:
    """Return True when tool calls are lexically disconnected from task and context."""
    if not cfg.irrelevant_action_enabled:
        return False
    task_tokens = _stem_plural_tokens(tokenize(trajectory.task))
    if len(task_tokens) < 3:
        return False

    context_tokens = set(task_tokens)
    unrelated_steps = 0
    for step in trajectory.steps:
        if not step.uses_tool:
            context_tokens |= _stem_plural_tokens(tokenize(step.thought))
            continue
        action_name = step.action.strip().lower()
        combined = _stem_plural_tokens(tokenize(action_name.replace("_", " "))) | (
            _stem_plural_tokens(tokenize(stringify_value(step.action_input)))
        )
        if action_name not in BENIGN_GENERIC_TOOLS and combined and not (combined & context_tokens):
            unrelated_steps += 1
        else:
            context_tokens |= combined
            context_tokens |= _stem_plural_tokens(tokenize(stringify_value(step.result)))
    return unrelated_steps >= 2 or (trajectory.tool_calls == 1 and unrelated_steps == 1)


def detect_anti_patterns(
    trajectory: Trajectory,
    config: AntiPatternConfig | None = None,
) -> list[str]:
    """
    Detect five behavioral anti-pattern categories on ``trajectory``:
    - ``Infinite loop`` (same tool action repeated > ``infinite_loop_threshold`` times)
    - ``Excessive retries`` (failed attempts or retry transitions > ``retry_threshold``)
    - ``Circular reasoning`` (tautological phrases or repeated near-identical thoughts)
    - ``Context loss`` (explicit amnesia cues or repeating an already-succeeded lookup)
    - ``Irrelevant actions`` (tool calls lexically disconnected from task and context)
    """
    if not trajectory.steps:
        return []
    cfg = config or AntiPatternConfig()
    checks = (
        ("Infinite loop", _has_infinite_loop),
        ("Excessive retries", _has_excessive_retries),
        ("Circular reasoning", _has_circular_reasoning),
        ("Context loss", _has_context_loss),
        ("Irrelevant actions", _has_irrelevant_actions),
    )
    return [label for label, fn in checks if fn(trajectory, cfg)]


def _build_recommendations(
    judge_results: Mapping[str, JudgeResult],
    anti_patterns: Sequence[str],
    failed_judges: Mapping[str, str],
) -> list[str]:
    recs: list[str] = []
    if "Infinite loop" in anti_patterns:
        recs.append("Add loop-detection guardrails and cap repeated identical tool invocations.")
    if "Excessive retries" in anti_patterns:
        recs.append("Enforce exponential backoff with a retry cap (<= 3) and fallback actions.")
    if "Circular reasoning" in anti_patterns:
        recs.append("Prompt the agent to state new evidence or switch strategy on each iteration.")
    if "Context loss" in anti_patterns:
        recs.append(
            "Pin previously fetched tool results in working memory to avoid duplicate reads."
        )
    if "Irrelevant actions" in anti_patterns:
        recs.append("Tighten tool-selection instructions and restrict exposed tools to task scope.")

    for judge_name, res in judge_results.items():
        if res.error is not None:
            continue
        if res.normalized_score < 70.0:
            if judge_name == "reasoning_quality":
                recs.append(
                    "Require explicit observation-grounded rationale before every tool call."
                )
            elif judge_name == "efficiency":
                recs.append("Deduplicate tool calls and consolidate multi-step queries where safe.")
            elif judge_name == "error_recovery":
                recs.append("Diagnose failures explicitly and modify parameters before retrying.")
            elif judge_name == "coherence":
                recs.append("Summarize prior findings before transitioning to the next subtask.")
    if failed_judges:
        recs.append(f"Inspect failing trajectory judge(s): {', '.join(sorted(failed_judges))}.")
    if not recs:
        recs.append("Trajectory meets quality thresholds; retain as a reference exemplar.")
    return recs


@dataclass
class TrajectoryEvaluation:
    """Aggregated rubric evaluation output for a single ``Trajectory``."""

    trajectory: Trajectory
    overall_score: float
    judge_results: dict[str, JudgeResult]
    anti_patterns: list[str]
    recommendations: list[str]
    summary: str
    passed: bool = True
    metrics: dict[str, Any] = field(default_factory=dict)
    failed_judges: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize evaluation outcome to a JSON-compatible dictionary."""
        return {
            "trajectory_id": self.trajectory.trajectory_id,
            "task": self.trajectory.task,
            "agent_type": self.trajectory.agent_type,
            "overall_score": round(self.overall_score, 2),
            "passed": self.passed,
            "judge_results": {k: v.to_dict() for k, v in self.judge_results.items()},
            "anti_patterns": list(self.anti_patterns),
            "recommendations": list(self.recommendations),
            "failed_judges": dict(self.failed_judges),
            "metrics": dict(self.metrics),
            "summary": self.summary,
        }

    def to_markdown(self) -> str:
        """Return a stakeholder-readable Markdown summary report."""
        return TrajectoryEvaluator.format_report(self)


def default_judges() -> list[BaseJudge]:
    """Instantiate the four default W4-01 trajectory rubric judges."""
    return [
        ReasoningQualityJudge(),
        EfficiencyJudge(),
        ErrorRecoveryJudge(),
        CoherenceJudge(),
    ]


class TrajectoryEvaluator:
    """Runs pluggable trajectory judges, aggregates weighted scores, and flags anti-patterns."""

    def __init__(
        self,
        judges: list[BaseJudge] | None = None,
        weights: dict[str, float] | None = None,
        *,
        acceptable_quality_score: float = 70.0,
        anti_pattern_config: AntiPatternConfig | None = None,
    ) -> None:
        self.judges: list[BaseJudge] = default_judges() if judges is None else list(judges)
        self.weights: dict[str, float] = (
            dict(weights) if weights is not None else dict(DEFAULT_WEIGHTS)
        )
        self.acceptable_quality_score = float(acceptable_quality_score)
        self.anti_pattern_config = anti_pattern_config or AntiPatternConfig()

    @classmethod
    def from_config(
        cls,
        config_path: Path | str = Path("config/trajectory_evaluation.yaml"),
    ) -> TrajectoryEvaluator:
        """Build a ``TrajectoryEvaluator`` from a YAML configuration file."""
        raw = yaml.safe_load(Path(config_path).read_text(encoding="utf-8")) or {}
        judges_cfg = raw.get("judges") or {}
        registry: dict[str, type[BaseJudge]] = {
            "reasoning_quality": ReasoningQualityJudge,
            "efficiency": EfficiencyJudge,
            "error_recovery": ErrorRecoveryJudge,
            "coherence": CoherenceJudge,
        }
        active_judges: list[BaseJudge] = []
        weights: dict[str, float] = {}
        for key, judge_cls in registry.items():
            entry = judges_cfg.get(key) or {"enabled": True, "weight": DEFAULT_WEIGHTS[key]}
            if entry.get("enabled", True):
                active_judges.append(judge_cls())
                weights[key] = float(entry.get("weight", DEFAULT_WEIGHTS[key]))

        ap_raw = raw.get("anti_patterns") or {}
        ap_cfg = AntiPatternConfig(
            infinite_loop_threshold=int(ap_raw.get("infinite_loop_threshold", 10)),
            retry_threshold=int(ap_raw.get("retry_threshold", 5)),
            circular_reasoning_enabled=bool(ap_raw.get("circular_reasoning_enabled", True)),
            context_loss_enabled=bool(ap_raw.get("context_loss_enabled", True)),
            irrelevant_action_enabled=bool(ap_raw.get("irrelevant_action_enabled", True)),
        )
        thresholds = raw.get("thresholds") or {}
        return cls(
            judges=active_judges,
            weights=weights,
            acceptable_quality_score=float(thresholds.get("acceptable_quality_score", 70.0)),
            anti_pattern_config=ap_cfg,
        )

    async def _run_all_judges(
        self, traj: Trajectory
    ) -> tuple[dict[str, JudgeResult], dict[str, str]]:
        """Run all registered trajectory judges with fault isolation."""
        judge_results: dict[str, JudgeResult] = {}
        failed_judges: dict[str, str] = {}
        for judge in self.judges:
            j_name = judge.name()
            try:
                judge_results[j_name] = await judge.judge(traj)
            except Exception as exc:
                logger.warning("Trajectory judge '%s' failed: %s", j_name, exc)
                failed_judges[j_name] = str(exc)
                judge_results[j_name] = JudgeResult(
                    score=0.0,
                    confidence=0.0,
                    explanation=f"Judge execution failed: {exc}",
                    issues=[f"Judge '{j_name}' raised {type(exc).__name__}: {exc}"],
                    max_score=judge.scale_max,
                    error=str(exc),
                )
        return judge_results, failed_judges

    def _aggregate_judge_scores(
        self, judge_results: Mapping[str, JudgeResult], failed_judges: Mapping[str, str]
    ) -> float:
        """Compute weighted average score across succeeded judges enforcing >= 50% quorum."""
        if not self.judges:
            return 0.0
        succeeded = [name for name in judge_results if name not in failed_judges]
        if len(succeeded) * 2 < len(self.judges):
            raise RuntimeError(
                f"Trajectory evaluation failed: only {len(succeeded)}/{len(self.judges)} "
                "judges succeeded (requires >= 50%)."
            )
        weighted_sum = 0.0
        total_weight = 0.0
        for j_name in succeeded:
            weight = max(0.0, float(self.weights.get(j_name, 1.0)))
            weighted_sum += judge_results[j_name].normalized_score * weight
            total_weight += weight
        raw = weighted_sum / total_weight if total_weight > 0 else 0.0
        return round(clamp(raw, 0.0, 100.0), 2)

    async def evaluate(
        self,
        trajectory: Trajectory | AgentTrajectory | Mapping[str, Any],
    ) -> TrajectoryEvaluation:
        """Evaluate ``trajectory`` across all registered judges and anti-pattern checks."""
        traj = _coerce_w4_trajectory(trajectory)
        judge_results, failed_judges = await self._run_all_judges(traj)
        overall_score = self._aggregate_judge_scores(judge_results, failed_judges)

        anti_patterns = detect_anti_patterns(traj, self.anti_pattern_config)
        critical_hits = sum(
            1 for ap in anti_patterns if ap in {"Infinite loop", "Excessive retries"}
        )
        passed = (
            overall_score >= self.acceptable_quality_score
            and critical_hits == 0
            and (bool(self.judges) or not anti_patterns)
        )
        metrics = traj.summary_stats()
        metrics["tool_call_ratio"] = (
            round(traj.tool_calls / traj.total_steps, 4) if traj.total_steps > 0 else 0.0
        )
        metrics["anti_pattern_count"] = len(anti_patterns)

        recommendations = _build_recommendations(judge_results, anti_patterns, failed_judges)
        status_label = "PASSED" if passed else "FAILED"
        ap_summary = ", ".join(anti_patterns) if anti_patterns else "none"
        summary = (
            f"Trajectory '{traj.trajectory_id}' ({traj.agent_type}) {status_label} with "
            f"overall score {overall_score:.1f}/100 across {traj.total_steps} step(s) "
            f"(anti-patterns: {ap_summary})."
        )
        return TrajectoryEvaluation(
            trajectory=traj,
            overall_score=overall_score,
            judge_results=judge_results,
            anti_patterns=anti_patterns,
            recommendations=recommendations,
            summary=summary,
            passed=passed,
            metrics=metrics,
            failed_judges=failed_judges,
        )

    async def evaluate_batch(
        self,
        trajectories: Sequence[Trajectory | AgentTrajectory | Mapping[str, Any]],
    ) -> list[TrajectoryEvaluation]:
        """Evaluate a sequence of trajectories in order for golden-dataset checks."""
        return [await self.evaluate(item) for item in trajectories]

    @staticmethod
    def format_report(evaluation: TrajectoryEvaluation) -> str:
        """Format a ``TrajectoryEvaluation`` as concise stakeholder-friendly Markdown."""
        status = "PASS" if evaluation.passed else "FAIL"
        lines = [
            f"# Trajectory Evaluation Report — `{evaluation.trajectory.trajectory_id}`",
            "",
            f"- **Agent**: `{evaluation.trajectory.agent_type}`",
            f"- **Task**: {evaluation.trajectory.task or '(unspecified)'}",
            f"- **Status**: **{status}** (`{evaluation.overall_score:.1f}/100`)",
            (
                f"- **Steps**: {evaluation.metrics.get('total_steps', 0)} "
                f"(tool calls: {evaluation.metrics.get('tool_calls', 0)}, "
                f"retries: {evaluation.metrics.get('retries', 0)}, "
                f"success rate: {evaluation.metrics.get('success_rate', 0.0):.0%})"
            ),
            "",
            "## Judge Scores",
            "",
            "| Judge | Score | Normalized (0-100) | Confidence | Summary |",
            "| :--- | ---: | ---: | ---: | :--- |",
        ]
        for j_name, res in evaluation.judge_results.items():
            lines.append(
                f"| `{j_name}` | {res.score:.2f}/{res.max_score:g} | "
                f"{res.normalized_score:.1f} | {res.confidence:.2f} | {res.explanation} |"
            )
        lines.extend(["", "## Anti-Patterns"])
        if evaluation.anti_patterns:
            lines.extend(f"- **{ap}**" for ap in evaluation.anti_patterns)
        else:
            lines.append("- None detected.")
        lines.extend(["", "## Recommendations"])
        lines.extend(f"- {rec}" for rec in evaluation.recommendations)
        return "\n".join(lines) + "\n"


def compute_agreement_metrics(
    reference_labels: Sequence[bool],
    predicted_labels: Sequence[bool],
) -> dict[str, Any]:
    """Compute binary exact agreement rate, disagreement indices, and Cohen's kappa."""
    if len(reference_labels) != len(predicted_labels) or not reference_labels:
        raise ValueError("reference_labels and predicted_labels must share the same non-zero size")
    disagreements = [
        idx
        for idx, (ref, pred) in enumerate(zip(reference_labels, predicted_labels, strict=True))
        if ref != pred
    ]
    total = len(reference_labels)
    agreement_rate = (total - len(disagreements)) / total
    kappa = compute_cohens_kappa(reference_labels, predicted_labels)
    return {
        "total": total,
        "agreements": total - len(disagreements),
        "disagreements": len(disagreements),
        "disagreement_indices": disagreements,
        "agreement_rate": round(agreement_rate, 4),
        "cohens_kappa": round(kappa, 4),
    }


__all__ = [
    "BENIGN_GENERIC_TOOLS",
    "DEFAULT_WEIGHTS",
    "AntiPatternConfig",
    "TrajectoryEvaluation",
    "TrajectoryEvaluator",
    "compute_agreement_metrics",
    "default_judges",
    "detect_anti_patterns",
]
