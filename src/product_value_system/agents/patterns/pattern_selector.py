"""Heuristic pattern selector routing tasks to ReAct, Reflexion, or Tree-of-Thoughts."""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

PATTERN_ALIASES: dict[str, str] = {
    "react": "react",
    "reflexion": "reflexion",
    "tree_of_thoughts": "tree_of_thoughts",
    "tot": "tree_of_thoughts",
}

CANONICAL_PATTERNS: frozenset[str] = frozenset({"react", "reflexion", "tree_of_thoughts"})

_TOKEN_RE = re.compile(r"[a-zA-Z0-9_/-]+")

_QUESTION_STARTERS: tuple[str, ...] = (
    "what",
    "who",
    "where",
    "when",
    "how many",
    "how much",
    "is ",
    "are ",
    "does ",
    "did ",
    "which ",
    "list ",
    "show ",
    "get ",
    "fetch ",
    "lookup ",
    "look up ",
    "calculate ",
    "compute ",
    "check ",
    "find ",
    "summarize ",
    "convert ",
    "retrieve ",
    "query ",
    "count ",
)

_CRITICAL_RECOVERY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(previous|prior|last)\s+(attempt|run|plan|output|response|build|deploy)\s+(failed|errored|timed\s+out|broke|was\s+rejected)\b",
        re.I,
    ),
    re.compile(r"\b(retry|re-run|rerun|recover\s+from|self-correct|self\s+correct)\b", re.I),
    re.compile(
        r"\b(post-?mortem|root\s+cause|regression|flaky\s+failure|incident\s+recovery|rollback\s+and\s+fix)\b",
        re.I,
    ),
    re.compile(
        r"\b(failed\s+validation|failed\s+tests?|failing\s+tests?|audit\s+rejection|rejected\s+submission)\b",
        re.I,
    ),
    re.compile(
        r"\b(fix\s+the\s+(broken|failed|failing|buggy|incorrect|wrong)|debug\s+(this|the)\s+(failure|error|crash|exception|timeout|outage))\b",
        re.I,
    ),
    re.compile(r"\b(why\s+did\s+.*\s+(fail|crash|error|regress|break))\b", re.I),
    re.compile(
        r"\b(learn\s+from\s+(the\s+)?(mistake|error|failure)|correct\s+the\s+(previous|prior)\s+(error|mistake|output))\b",
        re.I,
    ),
    re.compile(
        r"\b(after\s+(repeated\s+)?failures?|keeps?\s+failing|still\s+failing|traceback|stack\s*trace)\b",
        re.I,
    ),
)

_EXPLORATION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(explore|brainstorm|ideate|invent|propose\s+multiple|generate\s+(multiple|several|\d+)\s+(options|alternatives|strategies|designs|ideas))\b",
        re.I,
    ),
    re.compile(
        r"\b(optimi[sz]e|maximi[sz]e|minimi[sz]e|pareto|multi-objective|rebalance|allocate\s+budget)\b",
        re.I,
    ),
    re.compile(
        r"\b(trade-?offs?|compare\s+(multiple|several|\d+|alternative|competing)\s+(approaches|architectures|strategies|options|designs|roadmaps))\b",
        re.I,
    ),
    re.compile(
        r"\b(design\s+(a|an|the)\s+(new|scalable|novel|optimal|end-to-end|multi-region|comprehensive|pricing|go-to-market|migration)\b)",
        re.I,
    ),
    re.compile(
        r"\b(architect|architecture\s+strategy|strategic\s+roadmap|long-term\s+strategy|expansion\s+strategy|portfolio\s+strategy)\b",
        re.I,
    ),
    re.compile(
        r"\b(what\s+is\s+the\s+best\s+(way|strategy|architecture|approach|combination|mix)\s+to)\b",
        re.I,
    ),
    re.compile(
        r"\b(scenario\s+(planning|analysis)|what-if\s+scenarios|evaluate\s+alternative\s+paths|branching\s+plan)\b",
        re.I,
    ),
    re.compile(
        r"\b(creative\s+(ways|concepts|solutions|angles)|novel\s+approach|open-ended)\b", re.I
    ),
    re.compile(r"\b(under\s+competing\s+constraints|balancing\s+.*?\s+and\s+)\b", re.I),
)

_RETRIEVAL_OR_STEP_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(then|step\s+by\s+step|and\s+then|cross-?check|verify\s+against|look\s+up|fetch|query|retrieve|pull\s+from|inspect|compute|calculate|ratio|percentage|roi|npv|arr|mrr|churn|cac|ltv)\b",
        re.I,
    ),
    re.compile(
        r"\b(current|latest|today|q[1-4]\s*20\d{2}|20\d{2}|last\s+(week|month|quarter|year)|yesterday|total|average|sum|count|status\s+of|definition\s+of|who\s+owns|owner\s+of|sla\s+for|price\s+of)\b",
        re.I,
    ),
    re.compile(
        r"\b(database|catalog|ledger|dashboard|ticket|report|invoice|metric|kpi|endpoint|document|schema|policy|runbook|record)\b",
        re.I,
    ),
)

_VAGUE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"^\s*(help|thoughts|ideas|update|review|look\s+at\s+this|handle\s+it|take\s+a\s+look|check\s+it|anything|stuff|things|hmm+|tbd|todo|ok|ping|test)\s*[.?!]*\s*$",
        re.I,
    ),
    re.compile(
        r"\b(something\s+about|maybe\s+we\s+should|not\s+sure\s+(what|how)|figure\s+something\s+out|do\s+whatever\s+makes\s+sense|handle\s+the\s+thing|sort\s+this\s+out|deal\s+with\s+it|make\s+it\s+better\s+somehow)\b",
        re.I,
    ),
)


def normalize_pattern_name(name: str) -> str:
    """Normalize a pattern name or supported alias (e.g. ``'tot'`` -> ``'tree_of_thoughts'``)."""
    cleaned = name.strip().lower()
    return PATTERN_ALIASES.get(cleaned, cleaned)


@dataclass(slots=True)
class PatternRecommendation:
    """Result returned by :class:`PatternSelector`."""

    pattern_name: str
    confidence: float
    reasoning: str
    features: dict[str, Any] = field(default_factory=dict)
    defaulted: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Serialize recommendation metadata into a plain dictionary."""
        return {
            "pattern_name": self.pattern_name,
            "confidence": round(self.confidence, 4),
            "reasoning": self.reasoning,
            "features": dict(self.features),
            "defaulted": self.defaulted,
        }


class PatternSelector:
    """Selects the most suitable reasoning pattern based on task and context signals.

    Selection stays strictly deterministic and lightweight (sub-millisecond) so it can
    safely gate every request in front of an LLM call.
    """

    def __init__(
        self,
        *,
        default_pattern: str = "react",
        confidence_threshold: float = 0.5,
        low_confidence_warn_threshold: float = 0.3,
    ) -> None:
        normalized_default = normalize_pattern_name(default_pattern)
        if normalized_default not in CANONICAL_PATTERNS:
            raise ValueError(f"Unsupported default_pattern: {default_pattern!r}")
        if not 0.0 <= confidence_threshold <= 1.0:
            raise ValueError("confidence_threshold must be between 0.0 and 1.0")
        if not 0.0 <= low_confidence_warn_threshold <= 1.0:
            raise ValueError("low_confidence_warn_threshold must be between 0.0 and 1.0")

        self.default_pattern = normalized_default
        self.confidence_threshold = confidence_threshold
        self.low_confidence_warn_threshold = low_confidence_warn_threshold

    async def select(
        self,
        task: str,
        context: Mapping[str, Any] | None = None,
    ) -> PatternRecommendation:
        """Asynchronously recommend a reasoning pattern for ``task``."""
        return self.select_sync(task, context=context)

    def select_sync(
        self,
        task: str,
        context: Mapping[str, Any] | None = None,
    ) -> PatternRecommendation:
        """Synchronously recommend a reasoning pattern for ``task``."""
        try:
            features = self._analyze_task_complexity(task, context=context)
            recommendation = self._apply_heuristics(features)
        except Exception as exc:
            logger.warning(
                "pattern_selector.error error=%s fallback=%s",
                exc,
                self.default_pattern,
            )
            return PatternRecommendation(
                pattern_name=self.default_pattern,
                confidence=0.0,
                reasoning=f"Selector error ({exc}); defaulted to {self.default_pattern}.",
                features={},
                defaulted=True,
            )

        if recommendation.confidence < self.confidence_threshold:
            if recommendation.confidence < self.low_confidence_warn_threshold:
                logger.warning(
                    "pattern_selector.very_low_confidence confidence=%.2f fallback=%s",
                    recommendation.confidence,
                    self.default_pattern,
                )
            else:
                logger.info(
                    "pattern_selector.low_confidence confidence=%.2f fallback=%s",
                    recommendation.confidence,
                    self.default_pattern,
                )
            return PatternRecommendation(
                pattern_name=self.default_pattern,
                confidence=recommendation.confidence,
                reasoning=(
                    f"{recommendation.reasoning} Confidence {recommendation.confidence:.2f} "
                    f"below threshold {self.confidence_threshold:.2f}; "
                    f"defaulting to {self.default_pattern}."
                ),
                features=recommendation.features,
                defaulted=True,
            )

        return recommendation

    def _analyze_task_complexity(
        self,
        task: str,
        context: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Extract deterministic lexical and contextual features from ``task``."""
        if not isinstance(task, str):
            raise TypeError(f"task must be str, got {type(task).__name__}")

        ctx = dict(context) if context is not None else {}
        stripped = task.strip()
        lowered = stripped.lower()
        tokens = _TOKEN_RE.findall(lowered)

        failure_history = ctx.get("failure_history")
        prior_errors = ctx.get("prior_errors")
        retry_count_raw = ctx.get("retry_count", 0)
        try:
            retry_count = int(retry_count_raw) if retry_count_raw is not None else 0
        except (TypeError, ValueError):
            retry_count = 0

        has_failure_context = bool(
            (isinstance(failure_history, (list, tuple, set)) and len(failure_history) > 0)
            or (isinstance(failure_history, str) and failure_history.strip())
            or (isinstance(prior_errors, (list, tuple, set)) and len(prior_errors) > 0)
            or (isinstance(prior_errors, str) and prior_errors.strip())
            or bool(ctx.get("previous_attempt_failed"))
            or bool(ctx.get("critical_recovery"))
            or retry_count > 0
        )

        recovery_hits = sum(1 for pat in _CRITICAL_RECOVERY_PATTERNS if pat.search(stripped))
        exploration_hits = sum(1 for pat in _EXPLORATION_PATTERNS if pat.search(stripped))
        retrieval_hits = sum(1 for pat in _RETRIEVAL_OR_STEP_PATTERNS if pat.search(stripped))
        is_vague = any(pat.search(stripped) for pat in _VAGUE_PATTERNS)

        starts_with_question = any(lowered.startswith(prefix) for prefix in _QUESTION_STARTERS)
        has_question_mark = "?" in stripped
        preferred_raw = ctx.get("preferred_pattern")
        preferred_pattern = (
            normalize_pattern_name(preferred_raw)
            if isinstance(preferred_raw, str) and preferred_raw.strip()
            else None
        )
        require_exploration = bool(ctx.get("require_exploration"))
        tools_available = ctx.get("tools_available")
        tool_count = len(tools_available) if isinstance(tools_available, (list, tuple, set)) else 0

        return {
            "token_count": len(tokens),
            "char_count": len(stripped),
            "is_empty": len(stripped) == 0,
            "starts_with_question": starts_with_question,
            "has_question_mark": has_question_mark,
            "has_failure_context": has_failure_context,
            "critical_recovery": bool(ctx.get("critical_recovery")),
            "retry_count": retry_count,
            "recovery_hits": recovery_hits,
            "exploration_hits": exploration_hits,
            "retrieval_hits": retrieval_hits,
            "is_vague": is_vague,
            "preferred_pattern": preferred_pattern,
            "require_exploration": require_exploration,
            "tool_count": tool_count,
        }

    def _apply_heuristics(self, features: dict[str, Any]) -> PatternRecommendation:
        """Map extracted task features to a :class:`PatternRecommendation`."""
        preferred = features.get("preferred_pattern")
        if preferred and preferred != "auto":
            if preferred in CANONICAL_PATTERNS:
                return PatternRecommendation(
                    pattern_name=preferred,
                    confidence=1.0,
                    reasoning=f"Honored explicit preferred_pattern override '{preferred}'.",
                    features=features,
                )
            logger.warning("pattern_selector.unknown_override preferred=%s", preferred)

        if features["is_empty"]:
            return PatternRecommendation(
                pattern_name=self.default_pattern,
                confidence=0.2,
                reasoning="Empty task string lacks actionable reasoning cues.",
                features=features,
            )

        # Priority 1: failure history / critical recovery -> Reflexion (zero FN focus)
        if features["has_failure_context"]:
            confidence = (
                0.95 if (features["critical_recovery"] or features["recovery_hits"] > 0) else 0.90
            )
            return PatternRecommendation(
                pattern_name="reflexion",
                confidence=confidence,
                reasoning=(
                    "Prior failure or retry context detected; "
                    "self-reflection reduces repeat errors."
                ),
                features=features,
            )

        if features["recovery_hits"] > 0:
            confidence = 0.92 if features["recovery_hits"] >= 2 else 0.88
            return PatternRecommendation(
                pattern_name="reflexion",
                confidence=confidence,
                reasoning=(
                    "Task describes failure recovery, regression analysis, or self-correction."
                ),
                features=features,
            )

        # Priority 2: explicit exploration flag or open-ended optimization / branching design -> ToT
        if features["require_exploration"]:
            return PatternRecommendation(
                pattern_name="tree_of_thoughts",
                confidence=0.90,
                reasoning="Context requests multi-branch exploration via Tree-of-Thoughts.",
                features=features,
            )

        if features["exploration_hits"] > 0:
            confidence = 0.90 if features["exploration_hits"] >= 2 else 0.84
            return PatternRecommendation(
                pattern_name="tree_of_thoughts",
                confidence=confidence,
                reasoning=(
                    "Task requires exploring alternatives, weighing trade-offs, "
                    "or multi-constraint optimization."
                ),
                features=features,
            )

        # Priority 3: underspecified / ambiguous prompt -> low confidence so caller defaults safely
        if features["is_vague"]:
            return PatternRecommendation(
                pattern_name=self.default_pattern,
                confidence=0.35,
                reasoning="Prompt is underspecified or ambiguous.",
                features=features,
            )

        if (
            features["token_count"] <= 4
            and not features["starts_with_question"]
            and features["retrieval_hits"] == 0
        ):
            return PatternRecommendation(
                pattern_name=self.default_pattern,
                confidence=0.32,
                reasoning=(
                    "Very short prompt without clear retrieval, recovery, or exploration cues."
                ),
                features=features,
            )

        # Priority 4: direct QA, calculation, or scoped multi-step retrieval -> ReAct
        if features["retrieval_hits"] > 0 and (
            features["starts_with_question"]
            or features["has_question_mark"]
            or features["token_count"] >= 5
        ):
            confidence = (
                0.91 if features["retrieval_hits"] >= 2 or features["tool_count"] > 0 else 0.86
            )
            return PatternRecommendation(
                pattern_name="react",
                confidence=confidence,
                reasoning=(
                    "Task matches structured factual lookup, calculation, "
                    "or multi-step tool retrieval."
                ),
                features=features,
            )

        if features["starts_with_question"] or features["has_question_mark"]:
            confidence = 0.85 if features["token_count"] <= 28 else 0.72
            return PatternRecommendation(
                pattern_name="react",
                confidence=confidence,
                reasoning=(
                    "Task is a scoped direct question best handled with step-wise ReAct reasoning."
                ),
                features=features,
            )

        if features["retrieval_hits"] > 0:
            return PatternRecommendation(
                pattern_name="react",
                confidence=0.82,
                reasoning=(
                    "Task references concrete lookup or analytical artifacts suitable for ReAct."
                ),
                features=features,
            )

        # Fallback for genuinely ambiguous medium-length statements with no clear cue
        return PatternRecommendation(
            pattern_name=self.default_pattern,
            confidence=0.38,
            reasoning="No dominant recovery, exploration, or structured retrieval signal detected.",
            features=features,
        )
