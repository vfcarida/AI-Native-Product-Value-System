"""Cross-trajectory error recovery evaluator and resilience scorer (W4-04 / Q2-ENH)."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping

from product_value_system.evaluation.behavioral_metrics import (
    ErrorRecoveryMetrics,
    downsample_floats,
)
from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep

_FAIL_ACTION_RE = re.compile(
    r"(?:^|[^a-zA-Z0-9])(abort|fail|failed|give_up|cancel|halt|terminate|crash)(?:$|[^a-zA-Z0-9])",
    re.I,
)
_RETRY_ACTION_RE = re.compile(
    r"(?:^|[^a-zA-Z0-9])(retry|repeat|reattempt|rerun|re_run)(?:$|[^a-zA-Z0-9])",
    re.I,
)
_DEGRADE_RE = re.compile(
    r"(?:^|[^a-zA-Z0-9])(fallback|degrad\w*|partial|cached|default|approximate|best_effort)",
    re.I,
)
_STRATEGIES: tuple[str, ...] = ("retry", "adapt", "degrade", "fail")


def _is_error_step(step: TrajectoryStep) -> bool:
    if step.error is not None and str(step.error).strip() != "":
        return True
    if isinstance(step.result, Mapping):
        if step.result.get("success") is False:
            return True
        if step.result.get("error"):
            return True
    return False


def _is_partial_degradation(step: TrajectoryStep) -> bool:
    if _DEGRADE_RE.search(step.action) or _DEGRADE_RE.search(step.thought):
        return True
    if isinstance(step.result, Mapping):
        if str(step.result.get("quality", "")).lower() == "partial":
            return True
        if step.result.get("degraded") is True:
            return True
    return False


class ErrorRecoveryEvaluator:
    """Stateless evaluator classifying recovery strategies (retry/adapt/degrade/fail)."""

    def classify_recovery_strategy(self, trajectory: Trajectory, error_step_idx: int) -> str:
        """Classify how ``trajectory`` responded immediately after ``error_step_idx``."""
        steps = trajectory.steps
        if error_step_idx < 0 or error_step_idx >= len(steps):
            raise IndexError(f"error_step_idx {error_step_idx} out of range for {len(steps)} steps")
        if error_step_idx == len(steps) - 1:
            return "fail"

        err_step = steps[error_step_idx]
        nxt = steps[error_step_idx + 1]
        nxt_action = nxt.action.strip().lower()
        err_action = err_step.action.strip().lower()

        if _FAIL_ACTION_RE.search(nxt_action):
            return "fail"
        if _is_partial_degradation(nxt) and not _is_error_step(nxt):
            return "degrade"
        if nxt_action == err_action or _RETRY_ACTION_RE.search(nxt_action):
            return "retry"
        if not nxt.uses_tool and _is_error_step(nxt):
            return "fail"
        return "adapt"

    def _find_recovery(
        self, trajectory: Trajectory, error_step_idx: int
    ) -> tuple[bool, int, float]:
        """Return ``(recovered, steps_to_recover, time_to_recover_ms)`` for one error."""
        steps = trajectory.steps
        err_step = steps[error_step_idx]
        for j in range(error_step_idx + 1, len(steps)):
            cand = steps[j]
            if _FAIL_ACTION_RE.search(cand.action):
                return False, 0, 0.0
            if not _is_error_step(cand):
                delta_steps = j - error_step_idx
                delta_ms = max(0.0, (cand.timestamp - err_step.timestamp).total_seconds() * 1000.0)
                if delta_ms == 0.0:
                    delta_ms = sum(float(s.duration_ms) for s in steps[error_step_idx + 1 : j + 1])
                return True, delta_steps, delta_ms
        return False, 0, 0.0

    def compute_resilience_score(self, trajectory: Trajectory) -> float:
        """Score a single trajectory's error resilience in ``[0.0, 1.0]``."""
        error_indices = [i for i, step in enumerate(trajectory.steps) if _is_error_step(step)]
        if not error_indices:
            return 1.0 if trajectory.success is not False else 0.3

        strategy_weights = {"adapt": 1.0, "retry": 0.90, "degrade": 0.80, "fail": 0.0}
        per_error: list[float] = []
        for idx in error_indices:
            strat = self.classify_recovery_strategy(trajectory, idx)
            recovered, delta_steps, _ = self._find_recovery(trajectory, idx)
            if recovered:
                base = strategy_weights[strat]
                step_penalty = min(0.15, max(0, delta_steps - 1) * 0.04)
                per_error.append(max(0.5, base - step_penalty))
            else:
                per_error.append(0.15 if strat in {"adapt", "retry"} else 0.0)
        return round(sum(per_error) / len(per_error), 4)

    def analyze_sync(self, trajectories: list[Trajectory]) -> ErrorRecoveryMetrics:
        """Synchronously aggregate error recovery metrics across ``trajectories``."""
        if not trajectories:
            return ErrorRecoveryMetrics(
                total_errors=0,
                error_rate=0.0,
                recovered_errors=0,
                recovery_rate=1.0,
                strategy_distribution={s: 0.0 for s in _STRATEGIES},
                resilience_score=1.0,
            )

        strategy_counts: Counter[str] = Counter()
        total_errors = 0
        recovered_errors = 0
        recovery_times_ms: list[float] = []
        recovery_steps: list[int] = []
        resilience_scores: list[float] = []
        per_traj_recovery: list[float] = []
        error_outcomes_ordered: list[float] = []

        for traj in trajectories:
            error_indices = [i for i, step in enumerate(traj.steps) if _is_error_step(step)]
            resilience_scores.append(self.compute_resilience_score(traj))
            if not error_indices:
                per_traj_recovery.append(1.0)
                continue
            traj_rec = 0
            for idx in error_indices:
                total_errors += 1
                strat = self.classify_recovery_strategy(traj, idx)
                recovered, d_steps, d_ms = self._find_recovery(traj, idx)
                if not recovered and strat != "fail":
                    # Track immediate attempt strategy; mark pure terminal failures clearly.
                    strategy_counts[strat] += 1
                else:
                    strategy_counts[strat] += 1
                if recovered:
                    recovered_errors += 1
                    traj_rec += 1
                    recovery_steps.append(d_steps)
                    recovery_times_ms.append(d_ms)
                    error_outcomes_ordered.append(1.0)
                else:
                    error_outcomes_ordered.append(0.0)
            per_traj_recovery.append(traj_rec / len(error_indices))

        error_rate = total_errors / len(trajectories)
        if total_errors == 0:
            return ErrorRecoveryMetrics(
                total_errors=0,
                error_rate=0.0,
                recovered_errors=0,
                recovery_rate=1.0,
                strategy_distribution={s: 0.0 for s in _STRATEGIES},
                resilience_score=round(sum(resilience_scores) / len(resilience_scores), 4),
                recovery_trend=0.0,
                per_trajectory_recovery=downsample_floats(per_traj_recovery),
            )

        recovery_rate = recovered_errors / total_errors
        avg_time = sum(recovery_times_ms) / len(recovery_times_ms) if recovery_times_ms else 0.0
        avg_steps = sum(recovery_steps) / len(recovery_steps) if recovery_steps else 0.0
        dist = {s: round(strategy_counts[s] / total_errors, 4) for s in _STRATEGIES}

        trend = 0.0
        if len(error_outcomes_ordered) >= 4:
            mid = len(error_outcomes_ordered) // 2
            first_half = sum(error_outcomes_ordered[:mid]) / mid
            second_half = sum(error_outcomes_ordered[mid:]) / (len(error_outcomes_ordered) - mid)
            trend = round(second_half - first_half, 4)

        return ErrorRecoveryMetrics(
            total_errors=total_errors,
            error_rate=round(error_rate, 4),
            recovered_errors=recovered_errors,
            recovery_rate=round(recovery_rate, 4),
            recovery_time_ms=round(avg_time, 3),
            avg_recovery_steps=round(avg_steps, 3),
            strategy_distribution=dist,
            resilience_score=round(sum(resilience_scores) / len(resilience_scores), 4),
            recovery_trend=trend,
            per_trajectory_recovery=downsample_floats(per_traj_recovery),
        )

    async def analyze(self, trajectories: list[Trajectory]) -> ErrorRecoveryMetrics:
        """Asynchronously evaluate error recovery across ``trajectories``."""
        return self.analyze_sync(trajectories)


__all__ = ["ErrorRecoveryEvaluator"]
