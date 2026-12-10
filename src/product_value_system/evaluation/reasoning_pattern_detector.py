"""Rule-based reasoning pattern classifier and anti-pattern detector (W4-04 / Q2-ENH)."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict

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

    def classify_pattern(self, trajectory: Trajectory) -> str:
        """Classify a trajectory as ``'exploratory'``, ``'exploitative'``, or ``'hybrid'``."""
        tool_steps = [s for s in trajectory.steps if s.uses_tool]
        total = len(tool_steps)
        if total == 0:
            return "exploitative"

        exp_count = sum(1 for s in tool_steps if _EXPLORATORY_ACTIONS_RE.search(s.action))
        act_count = sum(1 for s in tool_steps if _EXPLOITATIVE_ACTIONS_RE.search(s.action))
        exp_ratio = exp_count / total
        act_ratio = act_count / total

        if total >= self.exploratory_min_tools and exp_ratio >= 0.60:
            return "exploratory"
        if total >= self.exploratory_min_tools + 2 and act_ratio < 0.30:
            return "exploratory"
        if total <= self.exploitative_max_tools and exp_ratio < 0.75:
            return "exploitative"
        if act_ratio >= 0.70 and exp_count <= 1:
            return "exploitative"
        return "hybrid"

    def detect_structures(self, trajectory: Trajectory) -> list[str]:
        """Identify recurring cognitive reasoning structures expressed across thoughts."""
        combined = "\n".join(s.thought for s in trajectory.steps if s.thought)
        if not combined:
            return []
        return sorted(name for name, pat in _STRUCTURE_PATTERNS.items() if pat.search(combined))

    def detect_antipatterns(self, trajectory: Trajectory) -> list[str]:
        """Detect five reasoning anti-patterns inside a single trajectory.

        Returns sorted canonical identifiers drawn from: ``hasty_generalization``,
        ``circular_reasoning``, ``analysis_paralysis``, ``blind_retry``, and
        ``ungrounded_conclusion``.
        """
        found: set[str] = set()
        steps = trajectory.steps
        if not steps:
            return []

        tool_steps = [s for s in steps if s.uses_tool]

        # 1. Hasty generalization: drawing sweeping conclusions with minimal evidence
        for step in steps:
            if step.thought and _HASTY_RE.search(step.thought) and len(tool_steps) <= 2:
                found.add("hasty_generalization")
                break

        # 2. Circular reasoning: repeated substantive thoughts or A -> B -> A tool oscillation
        seen_thoughts: Counter[str] = Counter()
        for step in steps:
            norm = _normalized_thought(step.thought)
            if len(norm) >= 16:
                seen_thoughts[norm] += 1
        if any(cnt >= 2 for cnt in seen_thoughts.values()):
            found.add("circular_reasoning")
        elif len(tool_steps) >= 3:
            sigs = [s.action_signature() for s in tool_steps]
            for i in range(len(sigs) - 2):
                if sigs[i] == sigs[i + 2] and sigs[i] != sigs[i + 1]:
                    found.add("circular_reasoning")
                    break

        # 3. Analysis paralysis: prolonged pure exploration without executive action or conclusion
        if len(tool_steps) >= self.analysis_paralysis_min_steps:
            exp_hits = sum(1 for s in tool_steps if _EXPLORATORY_ACTIONS_RE.search(s.action))
            act_hits = sum(1 for s in tool_steps if _EXPLOITATIVE_ACTIONS_RE.search(s.action))
            has_final = any(not s.uses_tool for s in steps)
            if exp_hits / len(tool_steps) >= 0.80 and act_hits == 0 and not has_final:
                found.add("analysis_paralysis")

        # 4. Blind retry: consecutive identical failed tool calls with no reflective thought
        for i in range(len(steps) - 1):
            curr, nxt = steps[i], steps[i + 1]
            if (
                curr.error is not None
                and curr.uses_tool
                and curr.action_signature() == nxt.action_signature()
                and not _STRUCTURE_PATTERNS["reflection"].search(nxt.thought)
            ):
                found.add("blind_retry")
                break

        # 5. Ungrounded conclusion: concluding without reasoning text or after unrecovered error
        last = steps[-1]
        if not last.uses_tool:
            prev_failed = len(steps) >= 2 and steps[-2].error is not None
            if not last.thought.strip() or (
                prev_failed and not _STRUCTURE_PATTERNS["reflection"].search(last.thought)
            ):
                found.add("ungrounded_conclusion")

        return sorted(found)

    def analyze_sync(self, trajectories: list[Trajectory]) -> ReasoningPatternMetrics:
        """Synchronously classify patterns and anti-patterns across ``trajectories``."""
        if not trajectories:
            return ReasoningPatternMetrics(
                primary_pattern="hybrid",
                pattern_distribution={lbl: 0.0 for lbl in _PATTERN_LABELS},
                pattern_frequency={lbl: 0 for lbl in _PATTERN_LABELS},
                pattern_stability_score=1.0,
            )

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
            for struct in self.detect_structures(traj):
                structure_counts[struct] += 1
            for ap in self.detect_antipatterns(traj):
                antipattern_counts[ap] += 1

        total = len(trajectories)
        distribution = {lbl: round(freq[lbl] / total, 4) for lbl in _PATTERN_LABELS}
        primary = max(_PATTERN_LABELS, key=lambda lbl: (freq[lbl], -_PATTERN_LABELS.index(lbl)))

        # Stability = 1 - normalized Shannon entropy over the 3 canonical pattern classes.
        entropy = 0.0
        for count in freq.values():
            if count > 0:
                p = count / total
                entropy -= p * math.log(p)
        stability = max(0.0, min(1.0, 1.0 - (entropy / math.log(len(_PATTERN_LABELS)))))

        success_by_pattern = {
            lbl: round(success_counts[lbl] / freq[lbl], 4) for lbl in _PATTERN_LABELS if freq[lbl]
        }
        correlations = {
            lbl: _safe_binary_correlation([1.0 if a == lbl else 0.0 for a in assigned], outcomes)
            for lbl in _PATTERN_LABELS
            if freq[lbl]
        }

        return ReasoningPatternMetrics(
            primary_pattern=primary,
            pattern_distribution=distribution,
            pattern_frequency={lbl: freq[lbl] for lbl in _PATTERN_LABELS},
            pattern_stability_score=round(stability, 4),
            success_by_pattern=success_by_pattern,
            success_correlation=correlations,
            reasoning_structures=dict(sorted(structure_counts.items())),
            detected_antipatterns=sorted(antipattern_counts.keys()),
            antipattern_counts=dict(sorted(antipattern_counts.items())),
        )

    async def analyze(self, trajectories: list[Trajectory]) -> ReasoningPatternMetrics:
        """Asynchronously analyze reasoning patterns across ``trajectories``."""
        return self.analyze_sync(trajectories)


__all__ = ["ReasoningPatternDetector"]
