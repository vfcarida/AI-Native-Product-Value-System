"""Task-Typed Cost-Completion Pareto Frontier & Two-Step Packaging (Wave 25 / EverydayBench).

Captures two empirical findings from EverydayBench (``arXiv:2611.25146v2``, Sections 5.2 & 5.4):
1. **Cost-Completion Pareto Frontier**: No single model dominates every task category
   (``lookup``, ``compare``, ``plan``, ``analysis``, ``build``), harness choice can swing
   strict pass rate by >2x on the same backbone, and reasoning effort is non-monotonic
   (e.g. ``xhigh`` can cost more while scoring lower than ``high``).
2. **Two-Step ``resume_trajectory`` Outcome Packaging**: Separating free-form execution
   from schema-validated packaging with one deterministic repair turn prevents format
   violations that otherwise zero out low-cost runs (7.1% vs 0.3% frontier).
"""

from __future__ import annotations

import inspect
import json
from collections import defaultdict
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

TaskCategory = Literal["lookup", "compare", "plan", "analysis", "build"]
ReasoningEffort = Literal["low", "medium", "high", "xhigh", "max"]

EFFORT_ORDER: dict[str, int] = {
    "low": 0,
    "medium": 1,
    "high": 2,
    "xhigh": 3,
    "max": 4,
}


@dataclass(frozen=True)
class RunTelemetrySample:
    """Single observed (harness, model, effort, task_category) completion & cost sample."""

    harness: str
    model: str
    effort: str
    task_category: str
    strict_passed: bool
    overall_score: float
    api_equivalent_cost_usd: float
    runtime_seconds: float
    format_valid: bool = True

    @property
    def config_id(self) -> str:
        """Canonical identifier for a ``(harness, model, effort)`` configuration."""
        return f"{self.harness}/{self.model}@{self.effort}"


@dataclass(frozen=True)
class FrontierPoint:
    """Aggregated Cost-Completion Pareto point for one ``(harness, model, effort)``."""

    config_id: str
    harness: str
    model: str
    effort: str
    runs: int
    strict_pass_rate: float
    mean_score: float
    mean_cost_usd: float
    mean_runtime_seconds: float
    format_failure_rate: float
    is_pareto_optimal: bool
    by_category_pass_rate: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize Pareto point for API responses and log-cost scatter plots."""
        return {
            "config_id": self.config_id,
            "harness": self.harness,
            "model": self.model,
            "effort": self.effort,
            "runs": self.runs,
            "strict_pass_rate": round(self.strict_pass_rate, 4),
            "strict_pass_pct": round(self.strict_pass_rate * 100.0, 2),
            "mean_score": round(self.mean_score, 4),
            "mean_cost_usd": round(self.mean_cost_usd, 6),
            "mean_runtime_seconds": round(self.mean_runtime_seconds, 2),
            "format_failure_rate": round(self.format_failure_rate, 4),
            "is_pareto_optimal": self.is_pareto_optimal,
            "by_category_pass_rate": {
                k: round(v, 4) for k, v in self.by_category_pass_rate.items()
            },
        }


@dataclass(frozen=True)
class EffortAnomaly:
    """Non-monotonic reasoning-effort alert (higher effort cost more yet passed less)."""

    harness: str
    model: str
    lower_effort: str
    higher_effort: str
    lower_pass_rate: float
    higher_pass_rate: float
    cost_increase_pct: float

    def to_dict(self) -> dict[str, Any]:
        """Serialize effort anomaly alert."""
        return {
            "harness": self.harness,
            "model": self.model,
            "lower_effort": self.lower_effort,
            "higher_effort": self.higher_effort,
            "lower_pass_rate": round(self.lower_pass_rate, 4),
            "higher_pass_rate": round(self.higher_pass_rate, 4),
            "cost_increase_pct": round(self.cost_increase_pct, 2),
        }


class CostCompletionFrontierTracker:
    """Tracks Cost x Strict-Completion Pareto frontier across models, harnesses, and task types."""

    def __init__(self, samples: Sequence[RunTelemetrySample] | None = None) -> None:
        self._samples: list[RunTelemetrySample] = list(samples or ())

    def record(self, sample: RunTelemetrySample) -> None:
        """Append one observed run sample."""
        self._samples.append(sample)

    @staticmethod
    def _aggregate_config_stats(
        cfg_id: str,
        items: Sequence[RunTelemetrySample],
    ) -> dict[str, Any]:
        n = len(items)
        first = items[0]
        cat_groups: dict[str, list[RunTelemetrySample]] = defaultdict(list)
        passed = fmt_fail = 0
        total_score = total_cost = total_runtime = 0.0
        for it in items:
            cat_groups[it.task_category].append(it)
            passed += int(it.strict_passed)
            fmt_fail += int(not it.format_valid)
            total_score += it.overall_score
            total_cost += it.api_equivalent_cost_usd
            total_runtime += it.runtime_seconds
        by_cat = {
            cat: sum(int(x.strict_passed) for x in rows) / len(rows)
            for cat, rows in cat_groups.items()
        }
        return {
            "config_id": cfg_id,
            "harness": first.harness,
            "model": first.model,
            "effort": first.effort,
            "runs": n,
            "pass_rate": passed / n,
            "mean_score": total_score / n,
            "mean_cost": total_cost / n,
            "mean_runtime": total_runtime / n,
            "fmt_fail_rate": fmt_fail / n,
            "by_cat": by_cat,
        }

    @staticmethod
    def _is_dominated(cur: Mapping[str, Any], all_stats: Sequence[Mapping[str, Any]]) -> bool:
        for other in all_stats:
            if other["config_id"] == cur["config_id"]:
                continue
            cheaper_or_equal = other["mean_cost"] <= cur["mean_cost"]
            better_or_equal = other["pass_rate"] >= cur["pass_rate"]
            strictly_better = (
                other["mean_cost"] < cur["mean_cost"]
                or other["pass_rate"] > cur["pass_rate"]
            )
            if cheaper_or_equal and better_or_equal and strictly_better:
                return True
        return False

    def _compute_points(
        self,
        *,
        task_category: str | None = None,
    ) -> list[FrontierPoint]:
        grouped: dict[str, list[RunTelemetrySample]] = defaultdict(list)
        for sample in self._samples:
            if task_category is None or sample.task_category == task_category:
                grouped[sample.config_id].append(sample)

        raw_stats = [
            self._aggregate_config_stats(cfg_id, items) for cfg_id, items in grouped.items()
        ]
        points = [
            FrontierPoint(
                config_id=cur["config_id"],
                harness=cur["harness"],
                model=cur["model"],
                effort=cur["effort"],
                runs=cur["runs"],
                strict_pass_rate=cur["pass_rate"],
                mean_score=cur["mean_score"],
                mean_cost_usd=cur["mean_cost"],
                mean_runtime_seconds=cur["mean_runtime"],
                format_failure_rate=cur["fmt_fail_rate"],
                is_pareto_optimal=not self._is_dominated(cur, raw_stats),
                by_category_pass_rate=cur["by_cat"],
            )
            for cur in raw_stats
        ]
        points.sort(key=lambda p: (-p.strict_pass_rate, p.mean_cost_usd, p.config_id))
        return points

    def recommend_for_task(
        self,
        task_category: str,
        *,
        max_cost_usd: float | None = None,
    ) -> FrontierPoint | None:
        """Select the highest strict-pass Pareto-optimal config for ``task_category``."""
        points = self._compute_points(task_category=task_category)
        if not points:
            points = self._compute_points(task_category=None)
        if max_cost_usd is not None:
            within = [p for p in points if p.mean_cost_usd <= max_cost_usd]
            if within:
                points = within
        if not points:
            return None
        pareto = [p for p in points if p.is_pareto_optimal]
        return pareto[0] if pareto else points[0]

    def detect_non_monotonic_effort(self) -> list[EffortAnomaly]:
        """Flag cases where increasing reasoning effort raised cost while lowering pass rate."""
        points = self._compute_points()
        by_hm: dict[tuple[str, str], list[FrontierPoint]] = defaultdict(list)
        for pt in points:
            if pt.effort in EFFORT_ORDER:
                by_hm[(pt.harness, pt.model)].append(pt)

        anomalies: list[EffortAnomaly] = []
        for (harness, model), pts in by_hm.items():
            ordered = sorted(pts, key=lambda p: EFFORT_ORDER[p.effort])
            for lo, hi in zip(ordered, ordered[1:], strict=False):
                if (
                    hi.mean_cost_usd > lo.mean_cost_usd
                    and hi.strict_pass_rate < lo.strict_pass_rate
                ):
                    inc_pct = (
                        ((hi.mean_cost_usd - lo.mean_cost_usd) / max(1e-9, lo.mean_cost_usd))
                        * 100.0
                    )
                    anomalies.append(
                        EffortAnomaly(
                            harness=harness,
                            model=model,
                            lower_effort=lo.effort,
                            higher_effort=hi.effort,
                            lower_pass_rate=lo.strict_pass_rate,
                            higher_pass_rate=hi.strict_pass_rate,
                            cost_increase_pct=inc_pct,
                        )
                    )
        return anomalies

    def export_dashboard(self) -> dict[str, Any]:
        """Export complete Cost-Completion frontier, leaders per task category, and anomalies."""
        points = self._compute_points()
        leaders: dict[str, dict[str, Any] | None] = {}
        for cat in ("lookup", "compare", "plan", "analysis", "build"):
            best = self.recommend_for_task(cat)
            leaders[cat] = best.to_dict() if best is not None else None
        return {
            "total_samples": len(self._samples),
            "points": [p.to_dict() for p in points],
            "pareto_frontier": [p.to_dict() for p in points if p.is_pareto_optimal],
            "category_leaders": leaders,
            "effort_anomalies": [a.to_dict() for a in self.detect_non_monotonic_effort()],
        }


@dataclass(frozen=True)
class TwoStepPackagingResult:
    """Result of two-step ``resume_trajectory`` outcome packaging with schema repair."""

    valid: bool
    attempts: int
    packaged_output: dict[str, Any]
    validation_errors: tuple[str, ...] = ()
    repaired: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Serialize packaging result."""
        return {
            "valid": self.valid,
            "attempts": self.attempts,
            "repaired": self.repaired,
            "validation_errors": list(self.validation_errors),
            "packaged_output": dict(self.packaged_output),
        }


PackagerFn = Callable[
    [str, Sequence[str], Sequence[str]],
    Awaitable[Mapping[str, Any] | str] | Mapping[str, Any] | str,
]


async def package_outcome_two_step(
    raw_trajectory_summary: str,
    required_fields: Sequence[str],
    packager_fn: PackagerFn,
    *,
    max_repair_turns: int = 1,
) -> TwoStepPackagingResult:
    """Execute EverydayBench's two-step ``resume_trajectory`` packaging with repair loop.

    Step 1: Resume trajectory to package findings into the agent-visible ``outcome_schema``.
    Step 2: Validate deterministically; if fields are missing/malformed, run up to
    ``max_repair_turns`` targeted repair turns citing the exact schema errors.
    """
    errors: list[str] = []
    parsed: dict[str, Any] = {}
    max_attempts = 1 + max(0, int(max_repair_turns))

    for attempt in range(1, max_attempts + 1):
        out = packager_fn(raw_trajectory_summary, required_fields, errors)
        resolved = await out if inspect.isawaitable(out) else out
        errors = []

        if isinstance(resolved, str):
            try:
                loaded = json.loads(resolved)
                if not isinstance(loaded, dict):
                    errors.append("Packaged JSON must be a top-level object")
                    parsed = {}
                else:
                    parsed = loaded
            except json.JSONDecodeError as exc:
                errors.append(f"Invalid JSON syntax: {exc.msg}")
                parsed = {}
        elif isinstance(resolved, Mapping):
            parsed = dict(resolved)
        else:
            errors.append(f"Expected JSON object, got {type(resolved).__name__}")
            parsed = {}

        if not errors:
            for req in required_fields:
                if req not in parsed or parsed[req] in (None, "", []):
                    errors.append(f"Missing required field: {req!r}")

        if not errors:
            return TwoStepPackagingResult(
                valid=True,
                attempts=attempt,
                packaged_output=parsed,
                validation_errors=(),
                repaired=attempt > 1,
            )

    return TwoStepPackagingResult(
        valid=False,
        attempts=max_attempts,
        packaged_output=parsed,
        validation_errors=tuple(errors),
        repaired=False,
    )


__all__ = [
    "EFFORT_ORDER",
    "CostCompletionFrontierTracker",
    "EffortAnomaly",
    "FrontierPoint",
    "PackagerFn",
    "ReasoningEffort",
    "RunTelemetrySample",
    "TaskCategory",
    "TwoStepPackagingResult",
    "package_outcome_two_step",
]
