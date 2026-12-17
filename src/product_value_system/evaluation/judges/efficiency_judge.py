"""
Rubric-based judge measuring tool usage efficiency, redundancy, and step economy (W4-01).
"""

from __future__ import annotations

from collections import Counter

from product_value_system.evaluation.judges.base_judge import (
    BaseJudge,
    JudgeResult,
    clamp,
    has_error_signal,
    quote_excerpt,
)
from product_value_system.evaluation.trajectory import Trajectory

UTILITY_ACTIONS: frozenset[str] = frozenset(
    {"final_answer", "finish", "respond", "summarize", "verify", "validate", "format", "synthesize"}
)


class EfficiencyJudge(BaseJudge):
    """Evaluate tool success rate, redundant calls, thrashing, and step economy (1–5 scale)."""

    def __init__(self, *, default_ideal_steps: int = 8) -> None:
        self.default_ideal_steps = max(1, int(default_ideal_steps))

    def name(self) -> str:
        """Execute name for ``EfficiencyJudge``.

        Returns:
            str: Computed result of ``name``.
        """
        return "efficiency"

    async def judge(self, trajectory: Trajectory) -> JudgeResult:
        """Execute judge for ``EfficiencyJudge``.

        Args:
            trajectory: Input value for trajectory.

        Returns:
            JudgeResult: Computed result of ``judge``.
        """
        if not trajectory.steps:
            return JudgeResult(
                score=1.0,
                confidence=0.95,
                explanation="Empty trajectory has no executed actions to measure efficiency.",
                issues=["Empty trajectory"],
                max_score=self.scale_max,
                metadata={"efficiency_pct": 0.0},
            )

        issues: list[str] = []
        evidence: list[str] = []

        tool_steps = [s for s in trajectory.steps if s.uses_tool]
        total_tools = len(tool_steps)
        successful_tools = sum(1 for s in tool_steps if not has_error_signal(s))
        tool_efficiency = (
            (successful_tools / total_tools)
            if total_tools > 0
            else (1.0 if trajectory.success else 0.3)
        )

        # Redundant identical (action, action_input) calls
        sig_counts: Counter[str] = Counter()
        redundant_calls = 0
        for step in tool_steps:
            sig = step.action_signature()
            sig_counts[sig] += 1
            if sig_counts[sig] >= 2:
                redundant_calls += 1
                if len(issues) < 10:
                    issues.append(
                        f"Step {step.step_number}: redundant call to '{step.action}' "
                        f"with identical input (occurrence #{sig_counts[sig]})"
                    )
                if len(evidence) < 4:
                    evidence.append(
                        quote_excerpt(
                            f"{step.action}({step.action_input})",
                            step_number=step.step_number,
                        )
                    )

        # Thrashing detection: alternating A -> B -> A -> B tool pattern
        tool_names = [s.action.strip().lower() for s in tool_steps]
        thrashing_count = 0
        for idx in range(len(tool_names) - 3):
            a, b, c, d = tool_names[idx : idx + 4]
            if a == c and b == d and a != b:
                thrashing_count += 1
        if thrashing_count > 0:
            issues.append(
                f"Action thrashing detected ({thrashing_count} alternating loop window(s))"
            )

        # Step economy (actual vs expected minimum or ideal envelope)
        expected_min = trajectory.expected_min_steps
        if expected_min is not None:
            if trajectory.total_steps <= expected_min:
                step_economy = 1.0
            else:
                step_economy = clamp(expected_min / trajectory.total_steps, 0.1, 1.0)
                if trajectory.total_steps > expected_min * 1.5:
                    issues.append(
                        f"Excess step count: {trajectory.total_steps} actual vs "
                        f"{expected_min} expected minimum"
                    )
        else:
            if trajectory.total_steps <= self.default_ideal_steps:
                step_economy = 1.0
            else:
                overflow = trajectory.total_steps - self.default_ideal_steps
                step_economy = clamp(1.0 - (overflow / (self.default_ideal_steps * 2.0)), 0.05, 1.0)
                issues.append(
                    f"Long trajectory: {trajectory.total_steps} steps exceeds ideal "
                    f"bound of {self.default_ideal_steps}"
                )

        # Empty/no-op tool steps
        unnecessary_steps = sum(
            1
            for s in tool_steps
            if not has_error_signal(s)
            and s.action.strip().lower() not in UTILITY_ACTIONS
            and (s.result is None or s.result == "" or s.result == {} or s.result == [])
        )
        if unnecessary_steps >= 2:
            issues.append(f"{unnecessary_steps} tool step(s) produced empty results without gain")

        retries = trajectory.retries
        if retries > 5:
            issues.append(f"Excessive retries detected ({retries} retry transitions)")

        redundancy_penalty = min(0.7, redundant_calls * 0.22)
        thrash_penalty = min(0.35, thrashing_count * 0.2)
        retry_penalty = min(0.3, max(0, retries - 1) * 0.08)
        noop_penalty = min(0.2, max(0, unnecessary_steps - 1) * 0.08)

        base_ratio = 0.50 * tool_efficiency + 0.50 * step_economy
        adjusted = clamp(
            base_ratio - redundancy_penalty - thrash_penalty - retry_penalty - noop_penalty,
            0.0,
            1.0,
        )
        score = round(1.0 + adjusted * 4.0, 2)
        efficiency_pct = round(adjusted * 100.0, 2)

        if redundant_calls == 0 and thrashing_count == 0 and adjusted >= 0.9:
            lead = "Optimal and efficient tool execution with no redundant calls."
        elif redundant_calls > 0:
            lead = f"Reduced efficiency: detected {redundant_calls} redundant action(s)."
        elif thrashing_count > 0:
            lead = "Inefficient trajectory exhibiting alternating action thrashing."
        elif score >= 3.5:
            lead = "Efficient overall execution with acceptable step economy."
        else:
            lead = "Low execution efficiency due to failures, retries, or excessive steps."

        explanation = (
            f"{lead} (tool_efficiency={tool_efficiency:.0%}, step_economy={step_economy:.2f}, "
            f"redundant={redundant_calls}, retries={retries}, steps={trajectory.total_steps})."
        )
        confidence = round(clamp(0.82 + min(total_tools, 8) * 0.018, 0.8, 0.96), 3)
        return JudgeResult(
            score=score,
            confidence=confidence,
            explanation=explanation,
            evidence=evidence,
            issues=issues,
            max_score=self.scale_max,
            metadata={
                "tool_calls": total_tools,
                "successful_tool_calls": successful_tools,
                "tool_efficiency": round(tool_efficiency, 4),
                "step_economy": round(step_economy, 4),
                "redundant_calls": redundant_calls,
                "thrashing_count": thrashing_count,
                "unnecessary_steps": unnecessary_steps,
                "retries": retries,
                "efficiency_pct": efficiency_pct,
            },
        )


__all__ = ["EfficiencyJudge"]
