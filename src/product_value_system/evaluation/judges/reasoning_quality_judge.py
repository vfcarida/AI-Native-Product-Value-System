"""
Rubric-based judge assessing agent thought clarity, grounding, and reasoning logic (W4-01).
"""

from __future__ import annotations

from product_value_system.evaluation.judges.base_judge import (
    BaseJudge,
    JudgeResult,
    clamp,
    jaccard_similarity,
    quote_excerpt,
    stringify_value,
    tokenize,
)
from product_value_system.evaluation.trajectory import Trajectory

REASONING_MARKERS: frozenset[str] = frozenset(
    {
        "analyze",
        "analysis",
        "based",
        "because",
        "check",
        "compare",
        "conclude",
        "confirm",
        "determine",
        "due",
        "evaluate",
        "evidence",
        "first",
        "gather",
        "given",
        "however",
        "identify",
        "instead",
        "need",
        "next",
        "now",
        "plan",
        "prioritize",
        "recommend",
        "requires",
        "requirement",
        "requirements",
        "retry",
        "review",
        "should",
        "since",
        "step",
        "summarize",
        "synthesize",
        "therefore",
        "thus",
        "validate",
        "verify",
        "will",
    }
)

CIRCULAR_PHRASES: tuple[str, ...] = (
    "because it is",
    "because i said",
    "for the same reason as before",
    "as i just proved by assuming",
    "repeating the same thought",
    "which proves itself",
    "therefore it must be true because",
    "same conclusion as my assumption",
    "re-check what i just checked for the same reason",
)

VAGUE_THOUGHTS: frozenset[str] = frozenset(
    {"", "ok", "okay", "hmm", "idk", "try", "test", "do it", "next", "continue", "dunno", "..."}
)


class ReasoningQualityJudge(BaseJudge):
    """Score trajectory reasoning clarity, observation grounding, and logic on a 1–5 scale."""

    def __init__(self, *, circular_similarity_threshold: float = 0.78) -> None:
        self.circular_similarity_threshold = float(circular_similarity_threshold)

    def name(self) -> str:
        """Execute name for ``ReasoningQualityJudge``.

        Returns:
            str: Computed result of ``name``.
        """
        return "reasoning_quality"

    async def judge(self, trajectory: Trajectory) -> JudgeResult:
        """Execute judge for ``ReasoningQualityJudge``.

        Args:
            trajectory: Input value for trajectory.

        Returns:
            JudgeResult: Computed result of ``judge``.
        """
        if not trajectory.steps:
            return JudgeResult(
                score=1.0,
                confidence=0.95,
                explanation="Trajectory contains no reasoning steps to evaluate.",
                issues=["Empty trajectory: no thoughts recorded"],
                max_score=self.scale_max,
            )

        issues: list[str] = []
        evidence: list[str] = []
        task_tokens = tokenize(trajectory.task)

        clarity_scores: list[float] = []
        grounding_scores: list[float] = []
        thought_token_sets: list[tuple[int, str, set[str]]] = []
        non_sequiturs = 0
        circular_hits = 0
        prior_context_tokens: set[str] = set(task_tokens)

        for step in trajectory.steps:
            raw_thought = step.thought.strip()
            lowered = raw_thought.lower()
            words = raw_thought.split()
            t_tokens = tokenize(raw_thought)
            all_words = tokenize(raw_thought, remove_stopwords=False)

            # 1. Clarity score per step [0, 1]
            if not raw_thought or lowered in VAGUE_THOUGHTS:
                clarity = 0.05
                issues.append(f"Step {step.step_number}: missing or vague thought annotation")
            else:
                length_component = clamp(len(words) / 10.0, 0.25, 1.0)
                marker_hits = len(all_words & REASONING_MARKERS)
                marker_component = clamp(marker_hits / 2.0, 0.2, 1.0)
                clarity = 0.55 * length_component + 0.45 * marker_component
                if len(words) < 4:
                    issues.append(
                        f"Step {step.step_number}: overly terse thought ({len(words)} words)"
                    )
                elif len(evidence) < 4:
                    evidence.append(quote_excerpt(raw_thought, step_number=step.step_number))
            clarity_scores.append(clarity)

            # 2. Grounding in current observation / prior result / task [0, 1]
            obs_tokens = tokenize(step.observation)
            action_tokens = tokenize(step.action.replace("_", " "))
            anchor_tokens = obs_tokens | prior_context_tokens
            if anchor_tokens and t_tokens:
                overlap = len(t_tokens & anchor_tokens)
                action_alignment = len(t_tokens & action_tokens)
                if overlap >= 2:
                    grounding = 1.0
                elif overlap == 1 or action_alignment >= 1:
                    grounding = 0.8
                else:
                    grounding = 0.2
                    if len(obs_tokens) >= 4:
                        non_sequiturs += 1
                        issues.append(
                            f"Step {step.step_number}: non-sequitur thought disconnected "
                            "from prior observation"
                        )
            elif not t_tokens:
                grounding = 0.0
            else:
                grounding = 0.75
            grounding_scores.append(grounding)

            # 3. Circular reasoning checks
            if any(phrase in lowered for phrase in CIRCULAR_PHRASES):
                circular_hits += 1
                issues.append(f"Step {step.step_number}: circular reasoning phrase detected")
                evidence.append(quote_excerpt(raw_thought, step_number=step.step_number))
            else:
                for prev_num, _prev_raw, prev_tokens in thought_token_sets:
                    if len(t_tokens) >= 5 and len(prev_tokens) >= 5:
                        sim = jaccard_similarity(t_tokens, prev_tokens)
                        if sim >= self.circular_similarity_threshold:
                            circular_hits += 1
                            issues.append(
                                f"Step {step.step_number}: circular reasoning — nearly identical "
                                f"to step {prev_num} (similarity={sim:.2f})"
                            )
                            evidence.append(
                                quote_excerpt(raw_thought, step_number=step.step_number)
                            )
                            break
            thought_token_sets.append((step.step_number, raw_thought, t_tokens))

            # Enrich rolling context with current step's observation and result
            prior_context_tokens |= obs_tokens | tokenize(stringify_value(step.result))

        # 4. Overall task relevance [0, 1]
        combined_thought_tokens: set[str] = set().union(
            *(tokens for _, _, tokens in thought_token_sets)
        )
        if task_tokens:
            if not combined_thought_tokens:
                relevance = 0.0
            else:
                recall = len(combined_thought_tokens & task_tokens) / len(task_tokens)
                relevance = clamp(recall * 1.45, 0.0, 1.0)
                if recall < 0.2:
                    issues.append("Reasoning rarely references the stated task goal")
        else:
            relevance = 0.85

        avg_clarity = sum(clarity_scores) / len(clarity_scores)
        avg_grounding = sum(grounding_scores) / len(grounding_scores)
        raw_ratio = 0.45 * avg_clarity + 0.30 * avg_grounding + 0.25 * relevance

        penalty = min(0.75, circular_hits * 0.28 + non_sequiturs * 0.18)
        adjusted = clamp(raw_ratio - penalty, 0.0, 1.0)
        score = round(1.0 + adjusted * 4.0, 2)

        if score >= 4.0:
            summary_label = "Clear, grounded, and goal-directed reasoning across trajectory steps."
        elif score >= 3.0:
            summary_label = "Adequate reasoning with minor clarity or grounding gaps."
        else:
            reasons: list[str] = []
            if circular_hits:
                reasons.append("circular logic")
            if non_sequiturs:
                reasons.append("non-sequiturs")
            if avg_clarity < 0.5:
                reasons.append("vague thoughts")
            if relevance < 0.4:
                reasons.append("low task relevance")
            detail = ", ".join(reasons) or "weak logical progression"
            summary_label = f"Weak reasoning quality due to {detail}."

        explanation = (
            f"{summary_label} "
            f"(clarity={avg_clarity:.2f}, grounding={avg_grounding:.2f}, "
            f"relevance={relevance:.2f}, circular_hits={circular_hits}, "
            f"non_sequiturs={non_sequiturs})."
        )
        confidence = round(clamp(0.72 + min(len(trajectory.steps), 10) * 0.022, 0.7, 0.94), 3)
        return JudgeResult(
            score=score,
            confidence=confidence,
            explanation=explanation,
            evidence=evidence[:5],
            issues=issues,
            max_score=self.scale_max,
            metadata={
                "clarity": round(avg_clarity, 3),
                "grounding": round(avg_grounding, 3),
                "relevance": round(relevance, 3),
                "circular_hits": circular_hits,
                "non_sequiturs": non_sequiturs,
            },
        )


__all__ = ["CIRCULAR_PHRASES", "REASONING_MARKERS", "ReasoningQualityJudge"]
