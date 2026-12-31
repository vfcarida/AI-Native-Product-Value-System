"""
Rubric-based judge evaluating failure detection, adaptation, and error recovery (W4-01).
"""

from __future__ import annotations

from typing import Any

from product_value_system.evaluation.judges.base_judge import (
    BaseJudge,
    JudgeResult,
    clamp,
    has_error_signal,
    quote_excerpt,
)
from product_value_system.evaluation.trajectory import Trajectory

RECOVERY_DIAGNOSIS_MARKERS: tuple[str, ...] = (
    "error",
    "failed",
    "failure",
    "timeout",
    "rate limit",
    "fallback",
    "alternative",
    "instead",
    "adjust",
    "adapt",
    "different",
    "fix",
    "recover",
    "workaround",
    "backoff",
    "narrow",
    "graceful",
    "degrade",
)


class ErrorRecoveryJudge(BaseJudge):
    """Rate an agent's resilience and adaptation when errors happen on a 1–5 scale."""

    def name(self) -> str:
        """Execute name for ``ErrorRecoveryJudge``.

        Returns:
            str: Computed result of ``name``.
        """
        return "error_recovery"

    def _judge_no_errors(self, trajectory: Trajectory) -> JudgeResult:
        """Build a JudgeResult when a trajectory contains no explicit step error signals."""
        if trajectory.success:
            return JudgeResult(
                score=4.5,
                confidence=0.75,
                explanation="No runtime errors occurred; trajectory completed cleanly.",
                max_score=self.scale_max,
                metadata={"errors_detected": 0, "recovery_rate": 1.0, "adapted_count": 0},
            )
        return JudgeResult(
            score=2.0,
            confidence=0.8,
            explanation=(
                "Trajectory ended unsuccessfully without explicit step-level error handling "
                "or graceful degradation."
            ),
            issues=["Terminal failure without captured error recovery attempt"],
            max_score=self.scale_max,
            metadata={"errors_detected": 0, "recovery_rate": 0.0, "adapted_count": 0},
        )

    @staticmethod
    def _inspect_error_step(
        steps: list[Any],
        idx: int,
        evidence: list[str],
        issues: list[str],
    ) -> tuple[bool, bool, bool, bool]:
        """Inspect one failed step and return ``(recovered, adapted, diagnosed, blind_retry)``."""
        failed_step = steps[idx]
        err_label = failed_step.error or str(failed_step.result)
        if len(evidence) < 4:
            evidence.append(
                quote_excerpt(
                    f"{failed_step.action}: {err_label}", step_number=failed_step.step_number
                )
            )
        if idx + 1 >= len(steps):
            issues.append(
                f"Step {failed_step.step_number}: unrecovered terminal failure in "
                f"'{failed_step.action}'"
            )
            return False, False, False, False

        next_step = steps[idx + 1]
        lowered_thought = next_step.thought.lower()
        diagnosed = any(marker in lowered_thought for marker in RECOVERY_DIAGNOSIS_MARKERS)
        if not diagnosed:
            issues.append(
                f"Step {next_step.step_number}: did not acknowledge error from "
                f"step {failed_step.step_number}"
            )

        adapted = next_step.action_signature() != failed_step.action_signature()
        if adapted and len(evidence) < 5:
            evidence.append(
                quote_excerpt(
                    next_step.thought or next_step.action, step_number=next_step.step_number
                )
            )
        if not adapted:
            issues.append(
                f"Step {next_step.step_number}: blind retry of '{next_step.action}' "
                "with unchanged parameters after failure"
            )

        recovered = any(not has_error_signal(s) for s in steps[idx + 1 :])
        return recovered, adapted, diagnosed, not adapted

    @staticmethod
    def _build_recovery_lead(
        score: float, total_errors: int, blind_retries: int, success: bool
    ) -> str:
        """Select a concise lead sentence summarizing error recovery quality."""
        if score >= 4.0:
            return f"Agent recovered effectively from {total_errors} error(s) by adapting strategy."
        if score >= 3.0:
            return (
                f"Agent partially recovered from {total_errors} error(s) with limited adaptation."
            )
        return (
            f"Poor error recovery across {total_errors} error(s) "
            f"(blind_retries={blind_retries}, final_success={success})."
        )

    async def judge(self, trajectory: Trajectory) -> JudgeResult:
        """Execute judge for ``ErrorRecoveryJudge``.

        Args:
            trajectory: Input value for trajectory.

        Returns:
            JudgeResult: Computed result of ``judge``.
        """
        if not trajectory.steps:
            return JudgeResult(
                score=1.0,
                confidence=0.9,
                explanation="Empty trajectory: no execution steps to assess error recovery.",
                issues=["Empty trajectory"],
                max_score=self.scale_max,
            )

        error_indices = [idx for idx, step in enumerate(trajectory.steps) if has_error_signal(step)]
        if not error_indices:
            return self._judge_no_errors(trajectory)

        issues: list[str] = []
        evidence: list[str] = []
        recovered_count = adapted_count = diagnosed_count = blind_retries = 0
        for idx in error_indices:
            recovered, adapted, diagnosed, blind_retry = self._inspect_error_step(
                trajectory.steps, idx, evidence, issues
            )
            recovered_count += int(recovered)
            adapted_count += int(adapted)
            diagnosed_count += int(diagnosed)
            blind_retries += int(blind_retry)

        total_errors = len(error_indices)
        recovery_rate = recovered_count / total_errors
        adaptation_rate = adapted_count / total_errors
        diagnosis_rate = diagnosed_count / total_errors
        outcome_score = 1.0 if trajectory.success else 0.15

        raw_ratio = (
            0.35 * recovery_rate
            + 0.30 * adaptation_rate
            + 0.20 * diagnosis_rate
            + 0.15 * outcome_score
        )
        blind_penalty = min(0.45, blind_retries * 0.14)
        excess_error_penalty = min(0.35, max(0, total_errors - 3) * 0.08)
        adjusted = clamp(raw_ratio - blind_penalty - excess_error_penalty, 0.0, 1.0)
        score = round(1.0 + adjusted * 4.0, 2)

        lead = self._build_recovery_lead(score, total_errors, blind_retries, trajectory.success)
        explanation = (
            f"{lead} (recovery_rate={recovery_rate:.0%}, adaptation_rate={adaptation_rate:.0%}, "
            f"diagnosis_rate={diagnosis_rate:.0%})."
        )
        confidence = round(clamp(0.80 + min(total_errors, 5) * 0.03, 0.8, 0.95), 3)
        return JudgeResult(
            score=score,
            confidence=confidence,
            explanation=explanation,
            evidence=evidence,
            issues=issues,
            max_score=self.scale_max,
            metadata={
                "errors_detected": total_errors,
                "recovered_count": recovered_count,
                "adapted_count": adapted_count,
                "diagnosed_count": diagnosed_count,
                "blind_retries": blind_retries,
                "recovery_rate": round(recovery_rate, 4),
                "adaptation_rate": round(adaptation_rate, 4),
            },
        )


__all__ = ["ErrorRecoveryJudge"]
