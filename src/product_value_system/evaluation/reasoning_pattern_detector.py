"""Rule-based reasoning pattern classifier and anti-pattern detector (W4-04 / Q2-ENH)."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from typing import Any

import numpy as np

from product_value_system.evaluation.behavioral_metrics import ReasoningPatternMetrics
from product_value_system.evaluation.trajectory import Trajectory

_EXPLORATORY_ACTIONS_RE = re.compile(
    r"(search|explore|investigate|browse|discover|list|scan|inspect|survey|query|fetch|read|lookup|find)",
    re.I,
)
_EXPLOITATIVE_ACTIONS_RE = re.compile(
    r"(execute|apply|compute|calculate|submit|write|update|deploy|verify|validate|solve|decide|approve|finalize|run)",
    re.I,
)
_HASTY_RE = re.compile(
    r"\b(one\s+example|single\s+(case|sample|data\s+point)|drawing\s+conclusion|jump(ing)?\s+to\s+(a\s+)?conclusion|immediately\s+conclude|without\s+(checking|verifying)|assume\s+(all|every)|must\s+always\s+be)\b",
    re.I,
)
_STRUCTURE_PATTERNS: dict[str, re.Pattern[str]] = {
    "hypothesis_testing": re.compile(
        r"\b(hypothes[ie]s|assume|test\s+whether|expect|predict)\b", re.I
    ),
    "decomposition": re.compile(r"\b(first|second|step\s+\d|break\s+down|sub-?task|plan)\b", re.I),
    "verification": re.compile(
        r"\b(verify|validate|cross-?check|confirm|double-?check|audit)\b", re.I
    ),
    "comparison": re.compile(r"\b(compare|versus|vs\.?|trade-?off|alternative|option)\b", re.I),
    "reflection": re.compile(
        r"\b(reflect|mistake|earlier\s+error|adjust|lesson|re-?evaluate|fallback)\b", re.I
    ),
    "direct_execution": re.compile(
        r"\b(know\s+exactly|directly|straightforward|execute\s+now)\b", re.I
    ),
}
_PATTERN_LABELS: tuple[str, ...] = ("exploratory", "exploitative", "hybrid")


def _normalized_thought(text: str) -> str:
    return " ".join(text.strip().lower().split())


def _safe_binary_correlation(indicators: list[float], outcomes: list[float]) -> float:
    if len(indicators) < 2:
        return 0.0
    x = np.asarray(indicators, dtype=float)
    y = np.asarray(outcomes, dtype=float)
    if np.std(x) == 0.0 or np.std(y) == 0.0:
        return 0.0
    val = float(np.corrcoef(x, y)[0, 1])
    return 0.0 if math.isnan(val) else round(val, 4)


class ReasoningPatternDetector:
    """Stateless detector classifying exploratory, exploitative, and hybrid reasoning."""

    def __init__(
        self,
        *,
        exploratory_min_tools: int = 4,
        exploitative_max_tools: int = 2,
        analysis_paralysis_min_steps: int = 5,
    ) -> None:
        self.exploratory_min_tools = exploratory_min_tools
        self.exploitative_max_tools = exploitative_max_tools
        self.analysis_paralysis_min_steps = analysis_paralysis_min_steps

    def _classify_ratios(
        self, total: int, exp_count: int, exp_ratio: float, act_ratio: float
    ) -> str:
        is_exp = (total >= self.exploratory_min_tools and exp_ratio >= 0.60) or (
            total >= self.exploratory_min_tools + 2 and act_ratio < 0.30
        )
        if is_exp:
            return "exploratory"
        is_exploit = (total <= self.exploitative_max_tools and exp_ratio < 0.75) or (
            act_ratio >= 0.70 and exp_count <= 1
        )
        return "exploitative" if is_exploit else "hybrid"

    def classify_pattern(self, trajectory: Trajectory) -> str:
        """Classify a trajectory as ``'exploratory'``, ``'exploitative'``, or ``'hybrid'``."""
        tool_steps = [s for s in trajectory.steps if s.uses_tool]
        total = len(tool_steps)
        if total == 0:
            return "exploitative"
        exp_count = sum(1 for s in tool_steps if _EXPLORATORY_ACTIONS_RE.search(s.action))
        act_count = sum(1 for s in tool_steps if _EXPLOITATIVE_ACTIONS_RE.search(s.action))
        return self._classify_ratios(total, exp_count, exp_count / total, act_count / total)

    def detect_structures(self, trajectory: Trajectory) -> list[str]:
        """Identify recurring cognitive reasoning structures expressed across thoughts."""
        combined = "\n".join(s.thought for s in trajectory.steps if s.thought)
        if not combined:
            return []
        return sorted(name for name, pat in _STRUCTURE_PATTERNS.items() if pat.search(combined))

    @staticmethod
    def _has_circular_reasoning(steps: list[Any], tool_steps: list[Any]) -> bool:
        seen_thoughts: Counter[str] = Counter()
        for step in steps:
            norm = _normalized_thought(step.thought)
            if len(norm) >= 16:
                seen_thoughts[norm] += 1
        if any(cnt >= 2 for cnt in seen_thoughts.values()):
            return True
        if len(tool_steps) >= 3:
            sigs = [s.action_signature() for s in tool_steps]
            return any(
                sigs[i] == sigs[i + 2] and sigs[i] != sigs[i + 1]
                for i in range(len(sigs) - 2)
            )
        return False

    def _has_analysis_paralysis(self, steps: list[Any], tool_steps: list[Any]) -> bool:
        if len(tool_steps) < self.analysis_paralysis_min_steps:
            return False
        exp_hits = sum(1 for s in tool_steps if _EXPLORATORY_ACTIONS_RE.search(s.action))
        act_hits = sum(1 for s in tool_steps if _EXPLOITATIVE_ACTIONS_RE.search(s.action))
        has_final = any(not s.uses_tool for s in steps)
        return exp_hits / len(tool_steps) >= 0.80 and act_hits == 0 and not has_final

    @staticmethod
    def _has_blind_retry(steps: list[Any]) -> bool:
        for i in range(len(steps) - 1):
            curr, nxt = steps[i], steps[i + 1]
            if (
                curr.error is not None
                and curr.uses_tool
                and curr.action_signature() == nxt.action_signature()
                and not _STRUCTURE_PATTERNS["reflection"].search(nxt.thought)
            ):
                return True
        return False

    @staticmethod
    def _has_ungrounded_conclusion(steps: list[Any]) -> bool:
        last = steps[-1]
        if last.uses_tool:
            return False
        prev_failed = len(steps) >= 2 and steps[-2].error is not None
        return not last.thought.strip() or (
            prev_failed and not _STRUCTURE_PATTERNS["reflection"].search(last.thought)
        )

    def detect_antipatterns(self, trajectory: Trajectory) -> list[str]:
        """Detect five reasoning anti-patterns inside a single trajectory.

        Returns sorted canonical identifiers drawn from: ``hasty_generalization``,
        ``circular_reasoning``, ``analysis_paralysis``, ``blind_retry``, and
        ``ungrounded_conclusion``.
        """
        steps = trajectory.steps
        if not steps:
            return []

        tool_steps = [s for s in steps if s.uses_tool]
        found: set[str] = set()
        if len(tool_steps) <= 2 and any(s.thought and _HASTY_RE.search(s.thought) for s in steps):
            found.add("hasty_generalization")
        if self._has_circular_reasoning(steps, tool_steps):
            found.add("circular_reasoning")
        if self._has_analysis_paralysis(steps, tool_steps):
            found.add("analysis_paralysis")
        if self._has_blind_retry(steps):
            found.add("blind_retry")
        if self._has_ungrounded_conclusion(steps):
            found.add("ungrounded_conclusion")
        return sorted(found)

    @staticmethod
    def _compute_pattern_stability(freq: Counter[str], total: int) -> float:
        entropy = -sum((c / total) * math.log(c / total) for c in freq.values() if c > 0)
        return max(0.0, min(1.0, 1.0 - (entropy / math.log(len(_PATTERN_LABELS)))))

    def _collect_trajectory_tallies(
        self, trajectories: list[Trajectory]
    ) -> tuple[Counter[str], dict[str, int], Counter[str], Counter[str], list[str], list[float]]:
        freq: Counter[str] = Counter()
        success_counts: dict[str, int] = defaultdict(int)
        structure_counts: Counter[str] = Counter()
        antipattern_counts: Counter[str] = Counter()
        assigned: list[str] = []
        outcomes: list[float] = []
        for traj in trajectories:
            label = self.classify_pattern(traj)
            assigned.append(label)
            freq[label] += 1
            ok = traj.success is not False
            outcomes.append(1.0 if ok else 0.0)
            if ok:
                success_counts[label] += 1
            structure_counts.update(self.detect_structures(traj))
            antipattern_counts.update(self.detect_antipatterns(traj))
        return freq, success_counts, structure_counts, antipattern_counts, assigned, outcomes

    def analyze_sync(self, trajectories: list[Trajectory]) -> ReasoningPatternMetrics:
        """Synchronously classify patterns and anti-patterns across ``trajectories``."""
        if not trajectories:
            return ReasoningPatternMetrics(
                primary_pattern="hybrid",
                pattern_distribution={lbl: 0.0 for lbl in _PATTERN_LABELS},
                pattern_frequency={lbl: 0 for lbl in _PATTERN_LABELS},
                pattern_stability_score=1.0,
            )

        (
            freq,
            success_counts,
            structure_counts,
            antipattern_counts,
            assigned,
            outcomes,
        ) = self._collect_trajectory_tallies(trajectories)
        total = len(trajectories)
        primary = max(_PATTERN_LABELS, key=lambda lbl: (freq[lbl], -_PATTERN_LABELS.index(lbl)))
        stability = self._compute_pattern_stability(freq, total)

        return ReasoningPatternMetrics(
            primary_pattern=primary,
            pattern_distribution={lbl: round(freq[lbl] / total, 4) for lbl in _PATTERN_LABELS},
            pattern_frequency={lbl: freq[lbl] for lbl in _PATTERN_LABELS},
            pattern_stability_score=round(stability, 4),
            success_by_pattern={
                lbl: round(success_counts[lbl] / freq[lbl], 4)
                for lbl in _PATTERN_LABELS
                if freq[lbl]
            },
            success_correlation={
                lbl: _safe_binary_correlation(
                    [1.0 if a == lbl else 0.0 for a in assigned],
                    outcomes,
                )
                for lbl in _PATTERN_LABELS
                if freq[lbl]
            },
            reasoning_structures=dict(sorted(structure_counts.items())),
            detected_antipatterns=sorted(antipattern_counts.keys()),
            antipattern_counts=dict(sorted(antipattern_counts.items())),
        )

    async def analyze(self, trajectories: list[Trajectory]) -> ReasoningPatternMetrics:
        """Asynchronously analyze reasoning patterns across ``trajectories``."""
        return self.analyze_sync(trajectories)


__all__ = ["ReasoningPatternDetector"]
