"""
Rubric-based judge assessing step-to-step continuity, goal consistency, and context loss (W4-01).
"""

from __future__ import annotations

from product_value_system.evaluation.judges.base_judge import (
    BaseJudge,
    JudgeResult,
    clamp,
    has_error_signal,
    is_read_action,
    quote_excerpt,
    step_text,
    stringify_value,
    tokenize,
)
from product_value_system.evaluation.trajectory import Trajectory

TRANSITION_MARKERS: tuple[str, ...] = (
    "next",
    "now that",
    "having",
    "finally",
    "based on",
    "with these",
    "using the",
    "from the",
    "therefore",
    "moving on",
    "second",
    "third",
    "after",
    "combining",
    "synthesizing",
    "summarizing",
    "complete",
)

AMNESIA_PHRASES: tuple[str, ...] = (
    "i forgot",
    "forgot what",
    "lost track",
    "don't remember",
    "do not remember",
    "cannot recall",
    "can't recall",
    "what did i find",
    "forgot the previous",
    "start over from scratch",
    "where was i",
)


class CoherenceJudge(BaseJudge):
    """Evaluate narrative continuity, goal consistency, and context retention (1–5 scale)."""

    def name(self) -> str:
        """Execute name for ``CoherenceJudge``.

        Returns:
            str: Computed result of ``name``.
        """
        return "coherence"

    async def judge(self, trajectory: Trajectory) -> JudgeResult:
        """Execute judge for ``CoherenceJudge``.

        Args:
            trajectory: Input value for trajectory.

        Returns:
            JudgeResult: Computed result of ``judge``.
        """
        if not trajectory.steps:
            return JudgeResult(
                score=1.0,
                confidence=0.95,
                explanation="Empty trajectory has no narrative sequence to assess coherence.",
                issues=["Empty trajectory"],
                max_score=self.scale_max,
            )

        if len(trajectory.steps) == 1:
            step = trajectory.steps[0]
            task_tokens = tokenize(trajectory.task)
            s_tokens = tokenize(step_text(step))
            aligned = (not task_tokens) or bool(task_tokens & s_tokens)
            score = 4.2 if aligned and step.thought.strip() else 2.6
            return JudgeResult(
                score=score,
                confidence=0.72,
                explanation=(
                    "Single-step coherent trajectory aligned with task goal."
                    if aligned
                    else "Single-step trajectory lacks clear connection to task goal."
                ),
                evidence=[quote_excerpt(step.thought or step.action, step_number=step.step_number)],
                issues=[] if aligned else ["Step 1 disconnected from stated task"],
                max_score=self.scale_max,
                metadata={"continuity": 1.0 if aligned else 0.3, "context_loss_events": 0},
            )

        issues: list[str] = []
        evidence: list[str] = []
        task_tokens = tokenize(trajectory.task)

        transition_scores: list[float] = []
        discontinuities = 0
        context_loss_events = 0
        succeeded_reads: dict[str, int] = {}
        accumulated_tokens: set[str] = set(task_tokens)
        goal_aligned_steps = 0

        for idx, step in enumerate(trajectory.steps):
            lowered_thought = step.thought.lower()
            curr_tokens = tokenize(step_text(step))
            if not task_tokens or (curr_tokens & task_tokens) or (curr_tokens & accumulated_tokens):
                goal_aligned_steps += 1

            # Context loss: explicit amnesia language
            if any(phrase in lowered_thought for phrase in AMNESIA_PHRASES):
                context_loss_events += 1
                issues.append(
                    f"Step {step.step_number}: context loss indicator — agent forgot prior state"
                )
                evidence.append(quote_excerpt(step.thought, step_number=step.step_number))

            # Context loss: repeating an already-succeeded information-retrieval call
            if step.uses_tool and is_read_action(step.action):
                sig = step.action_signature()
                if sig in succeeded_reads:
                    prev_step_num = succeeded_reads[sig]
                    context_loss_events += 1
                    issues.append(
                        f"Step {step.step_number}: context loss — repeated succeeded lookup "
                        f"'{step.action}' already retrieved at step {prev_step_num}"
                    )
                    if len(evidence) < 5:
                        evidence.append(
                            quote_excerpt(
                                f"{step.action}({step.action_input})",
                                step_number=step.step_number,
                            )
                        )
                elif not has_error_signal(step):
                    succeeded_reads[sig] = step.step_number

            # Adjacent step-to-step continuity
            if idx > 0:
                prev = trajectory.steps[idx - 1]
                prev_tokens = tokenize(step_text(prev))
                curr_intro_tokens = tokenize(
                    " ".join(
                        (
                            step.observation,
                            step.thought,
                            step.action.replace("_", " "),
                            stringify_value(step.action_input),
                        )
                    )
                )
                has_transition_cue = any(m in lowered_thought for m in TRANSITION_MARKERS)
                prev_failed = has_error_signal(prev)
                overlap_prev = len(prev_tokens & curr_intro_tokens)
                overlap_hist = len(accumulated_tokens & curr_intro_tokens)

                if overlap_prev >= 2:
                    t_score = 1.0
                elif overlap_prev == 1 or (has_transition_cue and overlap_hist >= 1) or prev_failed:
                    t_score = 0.82
                elif overlap_hist >= 1:
                    t_score = 0.65
                elif has_transition_cue:
                    t_score = 0.55
                else:
                    t_score = 0.15
                    discontinuities += 1
                    issues.append(
                        f"Step {step.step_number}: abrupt discontinuity / sudden shift "
                        f"from step {prev.step_number}"
                    )
                    if len(evidence) < 5:
                        evidence.append(
                            quote_excerpt(step.thought or step.action, step_number=step.step_number)
                        )
                transition_scores.append(t_score)

            accumulated_tokens |= curr_tokens

        continuity = sum(transition_scores) / len(transition_scores)
        goal_consistency = goal_aligned_steps / len(trajectory.steps)

        context_penalty = min(0.75, context_loss_events * 0.34)
        discontinuity_penalty = min(0.5, discontinuities * 0.22)
        base_ratio = 0.60 * continuity + 0.40 * goal_consistency
        adjusted = clamp(base_ratio - context_penalty - discontinuity_penalty, 0.0, 1.0)
        score = round(1.0 + adjusted * 4.0, 2)

        if score >= 4.0:
            lead = "Coherent trajectory with smooth step continuity and retained context."
            if not evidence:
                evidence.append(
                    quote_excerpt(
                        trajectory.steps[0].thought or trajectory.steps[0].action,
                        step_number=trajectory.steps[0].step_number,
                    )
                )
        elif context_loss_events > 0:
            lead = (
                f"Coherence degraded by context loss: agent forgot or re-fetched prior findings "
                f"({context_loss_events} event(s))."
            )
        elif discontinuities > 0:
            lead = f"Coherence weakened by {discontinuities} abrupt transition discontinuity(ies)."
        else:
            lead = "Moderately coherent trajectory with minor narrative drift."

        explanation = (
            f"{lead} (continuity={continuity:.2f}, goal_consistency={goal_consistency:.2f}, "
            f"context_loss={context_loss_events}, discontinuities={discontinuities})."
        )
        confidence = round(clamp(0.76 + min(len(trajectory.steps), 10) * 0.018, 0.75, 0.94), 3)
        return JudgeResult(
            score=score,
            confidence=confidence,
            explanation=explanation,
            evidence=evidence[:5],
            issues=issues,
            max_score=self.scale_max,
            metadata={
                "continuity": round(continuity, 3),
                "goal_consistency": round(goal_consistency, 3),
                "context_loss_events": context_loss_events,
                "discontinuities": discontinuities,
            },
        )


__all__ = ["AMNESIA_PHRASES", "CoherenceJudge"]
