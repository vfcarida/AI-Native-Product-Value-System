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

    @staticmethod
    def _score_clarity(
        step_number: int, raw_thought: str, issues: list[str], evidence: list[str]
    ) -> float:
        lowered = raw_thought.lower()
        words = raw_thought.split()
        if not raw_thought or lowered in VAGUE_THOUGHTS:
            issues.append(f"Step {step_number}: missing or vague thought annotation")
            return 0.05
        all_words = tokenize(raw_thought, remove_stopwords=False)
        length_component = clamp(len(words) / 10.0, 0.25, 1.0)
        marker_component = clamp(len(all_words & REASONING_MARKERS) / 2.0, 0.2, 1.0)
        if len(words) < 4:
            issues.append(f"Step {step_number}: overly terse thought ({len(words)} words)")
        elif len(evidence) < 4:
            evidence.append(quote_excerpt(raw_thought, step_number=step_number))
        return 0.55 * length_component + 0.45 * marker_component

    @staticmethod
    def _score_grounding(
        step_number: int,
        action: str,
        t_tokens: set[str],
        obs_tokens: set[str],
        prior_context_tokens: set[str],
        issues: list[str],
    ) -> tuple[float, int]:
        anchor_tokens = obs_tokens | prior_context_tokens
        if not t_tokens:
            return 0.0, 0
        if not anchor_tokens:
            return 0.75, 0
        overlap = len(t_tokens & anchor_tokens)
        action_alignment = len(t_tokens & tokenize(action.replace("_", " ")))
        if overlap >= 2:
            return 1.0, 0
        if overlap == 1 or action_alignment >= 1:
            return 0.8, 0
        if len(obs_tokens) >= 4:
            issues.append(
                f"Step {step_number}: non-sequitur thought disconnected from prior observation"
            )
            return 0.2, 1
        return 0.2, 0

    def _detect_circular_thought(
        self,
        step_number: int,
        raw_thought: str,
        t_tokens: set[str],
        prior_thoughts: list[tuple[int, str, set[str]]],
        issues: list[str],
        evidence: list[str],
    ) -> int:
        if any(phrase in raw_thought.lower() for phrase in CIRCULAR_PHRASES):
            issues.append(f"Step {step_number}: circular reasoning phrase detected")
            evidence.append(quote_excerpt(raw_thought, step_number=step_number))
            return 1
        if len(t_tokens) < 5:
            return 0
        for prev_num, _prev_raw, prev_tokens in prior_thoughts:
            if len(prev_tokens) >= 5:
                sim = jaccard_similarity(t_tokens, prev_tokens)
                if sim >= self.circular_similarity_threshold:
                    issues.append(
                        f"Step {step_number}: circular reasoning — nearly identical "
                        f"to step {prev_num} (similarity={sim:.2f})"
                    )
                    evidence.append(quote_excerpt(raw_thought, step_number=step_number))
                    return 1
        return 0

    @staticmethod
    def _compute_task_relevance(
        task_tokens: set[str],
        thought_token_sets: list[tuple[int, str, set[str]]],
        issues: list[str],
    ) -> float:
        if not task_tokens:
            return 0.85
        combined = set().union(*(tokens for _, _, tokens in thought_token_sets))
        if not combined:
            return 0.0
        recall = len(combined & task_tokens) / len(task_tokens)
        if recall < 0.2:
            issues.append("Reasoning rarely references the stated task goal")
        return clamp(recall * 1.45, 0.0, 1.0)

    @staticmethod
    def _summarize_reasoning(
        score: float,
        *,
        circular_hits: int,
        non_sequiturs: int,
        avg_clarity: float,
        relevance: float,
    ) -> str:
        if score >= 4.0:
            return "Clear, grounded, and goal-directed reasoning across trajectory steps."
        if score >= 3.0:
            return "Adequate reasoning with minor clarity or grounding gaps."
        checks = (
            (bool(circular_hits), "circular logic"),
            (bool(non_sequiturs), "non-sequiturs"),
            (avg_clarity < 0.5, "vague thoughts"),
            (relevance < 0.4, "low task relevance"),
        )
        detail = ", ".join(label for flag, label in checks if flag) or "weak logical progression"
        return f"Weak reasoning quality due to {detail}."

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
            t_tokens = tokenize(raw_thought)
            obs_tokens = tokenize(step.observation)
            clarity_scores.append(
                self._score_clarity(step.step_number, raw_thought, issues, evidence)
            )
            grounding, ns_hit = self._score_grounding(
                step.step_number, step.action, t_tokens, obs_tokens, prior_context_tokens, issues
            )
            grounding_scores.append(grounding)
            non_sequiturs += ns_hit
            circular_hits += self._detect_circular_thought(
                step.step_number, raw_thought, t_tokens, thought_token_sets, issues, evidence
            )
            thought_token_sets.append((step.step_number, raw_thought, t_tokens))
            prior_context_tokens |= obs_tokens | tokenize(stringify_value(step.result))

        relevance = self._compute_task_relevance(task_tokens, thought_token_sets, issues)
        avg_clarity = sum(clarity_scores) / len(clarity_scores)
        avg_grounding = sum(grounding_scores) / len(grounding_scores)
        raw_ratio = 0.45 * avg_clarity + 0.30 * avg_grounding + 0.25 * relevance
        penalty = min(0.75, circular_hits * 0.28 + non_sequiturs * 0.18)
        score = round(1.0 + clamp(raw_ratio - penalty, 0.0, 1.0) * 4.0, 2)
        summary_label = self._summarize_reasoning(
            score,
            circular_hits=circular_hits,
            non_sequiturs=non_sequiturs,
            avg_clarity=avg_clarity,
            relevance=relevance,
        )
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
