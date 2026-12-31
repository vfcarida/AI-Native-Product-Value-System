"""Behavioral realism evaluator and real-user baseline comparator for simulations (W6-01)."""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from product_value_system.simulation.persona_manager import Persona

logger = logging.getLogger(__name__)

_WORD_RE = re.compile(r"[a-zA-Z0-9']+")
_AGE_CLAIM_RE = re.compile(r"\bi(?:'m| am)\s+(\d{2})\s*(?:years?\s+old)?\b", re.IGNORECASE)

_DEFAULT_WEIGHTS: dict[str, float] = {
    "response_diversity": 0.25,
    "demographic_consistency": 0.25,
    "interaction_plausibility": 0.30,
    "conversational_coherence": 0.20,
}

_GENZ_SLANG = ("slaps", "no cap", "fr fr", "yolo", "bussin", "rizz", "bruh", "lit af")
_CONSERVATIVE_MARKERS = (
    "security",
    "proven",
    "reliable",
    "reliability",
    "privacy",
    "safeguard",
    "transparent",
    "cautious",
    "trust",
)
_NOVICE_MARKERS = ("simple", "plain", "clear", "jargon", "guided", "easy", "onboarding", "help")
_EXPERT_MARKERS = (
    "api",
    "performance",
    "keyboard",
    "automation",
    "integration",
    "benchmark",
    "workflow",
    "composable",
)
_PROMPT_LEAK_PATTERNS = (
    "as an ai language model",
    "system prompt",
    "```json",
    "i cannot fulfill this request",
)
_HALLUCINATION_PATTERNS = (
    (re.compile(r"\btime\s+travel\b", re.IGNORECASE), "Impossible capability: time travel"),
    (re.compile(r"\bteleport(?:ation)?\b", re.IGNORECASE), "Impossible capability: teleportation"),
    (re.compile(r"\b1000%\s+guaranteed\b", re.IGNORECASE), "Unrealistic claim: 1000% guarantee"),
    (
        re.compile(r"\bwithout\s+electricity\s+or\s+device\b", re.IGNORECASE),
        "Physically impossible operation",
    ),
    (re.compile(r"\bfree\s+unlimited\s+money\b", re.IGNORECASE), "Economically impossible claim"),
)
_POSITIVE_WORDS = frozenset(
    {
        "love",
        "great",
        "valuable",
        "helpful",
        "clear",
        "useful",
        "adopt",
        "intuitive",
        "efficient",
        "good",
        "excellent",
        "recommend",
        "appreciate",
    }
)
_NEGATIVE_WORDS = frozenset(
    {
        "hate",
        "terrible",
        "confusing",
        "expensive",
        "concern",
        "worried",
        "risk",
        "slow",
        "friction",
        "difficult",
        "broken",
        "barrier",
        "hesitant",
    }
)


def _tokens(text: str) -> set[str]:
    return {w.lower() for w in _WORD_RE.findall(text) if len(w) > 2}


def _classify_sentiment(text: str) -> str:
    toks = _tokens(text)
    pos = len(toks & _POSITIVE_WORDS)
    neg = len(toks & _NEGATIVE_WORDS)
    if pos > neg:
        return "positive"
    if neg > pos:
        return "negative"
    return "neutral"


def _kl_divergence(p: Sequence[float], q: Sequence[float], eps: float = 1e-6) -> float:
    p_sum = sum(p) + eps * len(p)
    q_sum = sum(q) + eps * len(q)
    div = 0.0
    for pi, qi in zip(p, q, strict=True):
        pn = (pi + eps) / p_sum
        qn = (qi + eps) / q_sum
        div += pn * math.log(pn / qn)
    return max(0.0, div)


@dataclass
class RealismScore:
    """Aggregated realism assessment (0–100 scale) for a synthetic customer simulation."""

    overall_score: float
    response_diversity: float
    demographic_consistency: float
    interaction_plausibility: float
    conversational_coherence: float
    hallucinations: list[str] = field(default_factory=list)
    inconsistencies: list[str] = field(default_factory=list)
    examples: dict[str, list[str]] = field(default_factory=dict)
    meets_threshold: bool = False
    baseline_comparison: dict[str, Any] | None = None
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``RealismScore`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "overall_score": round(self.overall_score, 2),
            "response_diversity": round(self.response_diversity, 2),
            "demographic_consistency": round(self.demographic_consistency, 2),
            "interaction_plausibility": round(self.interaction_plausibility, 2),
            "conversational_coherence": round(self.conversational_coherence, 2),
            "hallucinations": list(self.hallucinations),
            "inconsistencies": list(self.inconsistencies),
            "examples": {k: list(v) for k, v in self.examples.items()},
            "meets_threshold": self.meets_threshold,
            "baseline_comparison": self.baseline_comparison,
            "warnings": list(self.warnings),
        }


class RealismEvaluator:
    """Evaluates diversity, character consistency, plausibility, coherence, and baseline fit."""

    def __init__(
        self,
        *,
        threshold: float = 70.0,
        weights: Mapping[str, float] | None = None,
    ) -> None:
        if not (0.0 <= threshold <= 100.0):
            raise ValueError("threshold must be in [0, 100]")
        self.threshold = float(threshold)
        raw_weights = dict(_DEFAULT_WEIGHTS)
        if weights:
            for k, v in weights.items():
                if k in raw_weights and v >= 0.0:
                    raw_weights[k] = float(v)
        total = sum(raw_weights.values())
        self.weights = (
            {k: v / total for k, v in raw_weights.items()} if total > 0 else dict(_DEFAULT_WEIGHTS)
        )

    def _score_diversity(self, responses: list[str]) -> float:
        if not responses:
            return 0.0
        if len(responses) == 1:
            return 75.0 if len(_tokens(responses[0])) >= 6 else 45.0
        normalized = [" ".join(r.lower().split()) for r in responses]
        unique_ratio = len(set(normalized)) / len(normalized)
        tok_sets = [_tokens(r) for r in responses]
        distances: list[float] = []
        for i in range(len(tok_sets)):
            for j in range(i + 1, len(tok_sets)):
                union = len(tok_sets[i] | tok_sets[j])
                dist = (1.0 - len(tok_sets[i] & tok_sets[j]) / union) if union > 0 else 0.0
                distances.append(dist)
        mean_dist = sum(distances) / len(distances) if distances else 0.0
        # Scale pairwise distance smoothly so typical varied human feedback scores 75-95.
        scaled_dist = min(1.0, mean_dist / 0.65)
        score = (0.45 * unique_ratio + 0.55 * scaled_dist) * 100.0
        return max(0.0, min(100.0, score))

    @staticmethod
    def _score_turn_demographics(
        content: str, persona: Persona
    ) -> tuple[float, list[str]]:
        low = content.lower()
        score = 88.0
        issues: list[str] = []
        age = int(persona.demographics.get("age", 35))
        risk = str(persona.psychographics.get("risk_tolerance", "moderate")).lower()
        tech = str(persona.psychographics.get("tech_savviness", "intermediate")).lower()

        if (age >= 50 or risk == "conservative") and any(s in low for s in _GENZ_SLANG):
            score -= 55.0
            issues.append(
                f"Persona '{persona.name}' (age {age}, {risk}) "
                f"used out-of-character slang: '{content[:70]}'"
            )
        age_match = _AGE_CLAIM_RE.search(content)
        if age_match and abs(int(age_match.group(1)) - age) > 3:
            claimed = int(age_match.group(1))
            score -= 40.0
            issues.append(
                f"Persona '{persona.name}' claimed age {claimed} vs profile age {age}"
            )
        bonuses = (
            (risk == "conservative", _CONSERVATIVE_MARKERS, 8.0),
            (tech == "novice", _NOVICE_MARKERS, 6.0),
            (tech == "expert", _EXPERT_MARKERS, 6.0),
        )
        for cond, markers, delta in bonuses:
            if cond and any(m in low for m in markers):
                score += delta
        return max(0.0, min(100.0, score)), issues

    def _score_demographic_consistency(
        self,
        transcript: Sequence[Mapping[str, Any]],
        personas: Sequence[Persona],
    ) -> tuple[float, list[str]]:
        if not transcript:
            return 0.0, []
        by_id = {p.id: p for p in personas}
        by_name = {p.name: p for p in personas}
        inconsistencies: list[str] = []
        turn_scores: list[float] = []

        for turn in transcript:
            content = str(turn.get("content", ""))
            persona = by_id.get(str(turn.get("persona_id", ""))) or by_name.get(
                str(turn.get("speaker", ""))
            )
            if persona is None:
                turn_scores.append(80.0)
                continue
            t_score, t_issues = self._score_turn_demographics(content, persona)
            turn_scores.append(t_score)
            inconsistencies.extend(t_issues)

        return sum(turn_scores) / len(turn_scores), inconsistencies

    def _detect_hallucinations(self, responses: Sequence[str]) -> list[str]:
        found: list[str] = []
        for resp in responses:
            for pattern, label in _HALLUCINATION_PATTERNS:
                if pattern.search(resp):
                    found.append(f"{label}: '{resp[:80]}'")
        return found

    def _score_plausibility(
        self,
        responses: Sequence[str],
        hallucinations: Sequence[str],
    ) -> tuple[float, dict[str, list[str]]]:
        if not responses:
            return 0.0, {"good": [], "poor": []}
        good: list[str] = []
        poor: list[str] = []
        scores: list[float] = []
        for resp in responses:
            low = resp.lower()
            words = _WORD_RE.findall(resp)
            score = 82.0
            if len(words) < 4:
                score -= 35.0
            elif len(words) >= 10:
                score += 10.0
            if any(leak in low for leak in _PROMPT_LEAK_PATTERNS):
                score -= 60.0
            if any(p.search(resp) for p, _ in _HALLUCINATION_PATTERNS):
                score -= 45.0
            if any(
                w in low
                for w in (
                    "because",
                    "since",
                    "prefer",
                    "concern",
                    "need",
                    "suggest",
                    "value",
                    "price",
                    "clear",
                )
            ):
                score += 6.0
            bounded = max(0.0, min(100.0, score))
            scores.append(bounded)
            if bounded >= 75.0 and len(good) < 3:
                good.append(resp[:160])
            elif bounded < 60.0 and len(poor) < 3:
                poor.append(resp[:160])
        penalty = min(30.0, len(hallucinations) * 10.0)
        return max(0.0, (sum(scores) / len(scores)) - penalty), {"good": good, "poor": poor}

    @staticmethod
    def _find_stance_contradictions(
        by_speaker: Mapping[str, list[str]],
    ) -> tuple[int, list[str]]:
        count = 0
        inconsistencies: list[str] = []
        for spk, utterances in by_speaker.items():
            sentiments = [_classify_sentiment(u) for u in utterances]
            if not ("positive" in sentiments and "negative" in sentiments):
                continue
            for idx in range(len(utterances) - 1):
                a, b = utterances[idx].lower(), utterances[idx + 1].lower()
                if ("love" in a and "hate" in b) or ("hate" in a and "love" in b):
                    count += 1
                    inconsistencies.append(
                        f"Speaker '{spk}' contradicted earlier stance "
                        f"across turns {idx + 1}->{idx + 2}"
                    )
        return count, inconsistencies

    @staticmethod
    def _score_topical_overlap(transcript: Sequence[Mapping[str, Any]]) -> float:
        non_empty = [t for t in (_tokens(str(x.get("content", ""))) for x in transcript) if t]
        if len(non_empty) <= 1:
            return 85.0 if non_empty else 0.0
        overlaps = [
            len(non_empty[i] & non_empty[i + 1]) / len(non_empty[i] | non_empty[i + 1])
            for i in range(len(non_empty) - 1)
        ]
        avg_overlap = sum(overlaps) / len(overlaps)
        if avg_overlap > 0.85:
            return 50.0
        return 88.0 if avg_overlap >= 0.05 else 65.0

    def _score_coherence(
        self,
        transcript: Sequence[Mapping[str, Any]],
    ) -> tuple[float, list[str]]:
        if not transcript:
            return 0.0, []
        by_speaker: dict[str, list[str]] = {}
        for turn in transcript:
            spk = str(turn.get("persona_id") or turn.get("speaker") or "unknown")
            by_speaker.setdefault(spk, []).append(str(turn.get("content", "")))
        contradiction_count, inconsistencies = self._find_stance_contradictions(by_speaker)
        base = self._score_topical_overlap(transcript)
        score = max(0.0, min(100.0, base - contradiction_count * 25.0))
        return score, inconsistencies

    def compare_to_baseline(
        self,
        synthetic_responses: Sequence[str],
        real_responses: Sequence[str],
    ) -> dict[str, Any]:
        """Compare synthetic vs. reference responses via sentiment KL divergence and overlap."""
        if not synthetic_responses or not real_responses:
            return {
                "kl_divergence": 1.0,
                "sentiment_alignment": 0.0,
                "lexical_overlap": 0.0,
                "synthetic_sentiment": {"positive": 0.0, "neutral": 0.0, "negative": 0.0},
                "real_sentiment": {"positive": 0.0, "neutral": 0.0, "negative": 0.0},
            }

        labels = ("positive", "neutral", "negative")
        synth_counts = [
            sum(1 for r in synthetic_responses if _classify_sentiment(r) == lbl) for lbl in labels
        ]
        real_counts = [
            sum(1 for r in real_responses if _classify_sentiment(r) == lbl) for lbl in labels
        ]
        s_total = float(len(synthetic_responses))
        r_total = float(len(real_responses))
        s_dist = [c / s_total for c in synth_counts]
        r_dist = [c / r_total for c in real_counts]

        kl = _kl_divergence(s_dist, r_dist)
        l1 = sum(abs(a - b) for a, b in zip(s_dist, r_dist, strict=True))
        alignment = max(0.0, 1.0 - 0.5 * l1)

        s_vocab = set().union(*(_tokens(r) for r in synthetic_responses))
        r_vocab = set().union(*(_tokens(r) for r in real_responses))
        overlap = len(s_vocab & r_vocab) / len(s_vocab | r_vocab) if (s_vocab | r_vocab) else 0.0

        return {
            "kl_divergence": round(kl, 4),
            "sentiment_alignment": round(alignment, 4),
            "lexical_overlap": round(overlap, 4),
            "synthetic_sentiment": {
                lbl: round(val, 4) for lbl, val in zip(labels, s_dist, strict=True)
            },
            "real_sentiment": {lbl: round(val, 4) for lbl, val in zip(labels, r_dist, strict=True)},
        }

    def _extract_transcript_and_responses(
        self, simulation_result: Any
    ) -> tuple[list[Any], list[Persona], list[str]]:
        transcript = list(getattr(simulation_result, "transcript", ()) or ())
        personas = list(getattr(simulation_result, "personas", ()) or ())
        responses = [str(t.get("content", "")) for t in transcript if t.get("content")]
        if not responses:
            fb = getattr(simulation_result, "structured_feedback", None) or {}
            responses = [str(x) for x in fb.get("responses", ()) if x]
            transcript = [{"speaker": f"p{i}", "content": r} for i, r in enumerate(responses)]
        return transcript, personas, responses

    def _compute_submetrics(
        self,
        transcript: Sequence[Any],
        personas: Sequence[Persona],
        responses: Sequence[str],
        hallucinations: Sequence[str],
        warnings: list[str],
    ) -> tuple[dict[str, float], list[str], dict[str, list[str]]]:
        metric_values: dict[str, float] = {}
        inconsistencies: list[str] = []
        examples: dict[str, list[str]] = {"good": [], "poor": []}
        runners: list[tuple[str, Any]] = [
            ("response_diversity", lambda: (self._score_diversity(list(responses)), [], None)),
            (
                "demographic_consistency",
                lambda: (*self._score_demographic_consistency(transcript, personas), None),
            ),
            (
                "interaction_plausibility",
                lambda: (
                    (res := self._score_plausibility(responses, hallucinations))[0],
                    [],
                    res[1],
                ),
            ),
            ("conversational_coherence", lambda: (*self._score_coherence(transcript), None)),
        ]
        for name, fn in runners:
            try:
                val, inc, ex = fn()
                metric_values[name] = val
                inconsistencies.extend(inc)
                if ex is not None:
                    examples = ex
            except Exception as exc:  # pragma: no cover - EH-4.3 graceful sub-metric isolation
                warnings.append(f"{name} failed: {exc}")
        return metric_values, inconsistencies, examples

    def _compare_optional_baseline(
        self,
        responses: Sequence[str],
        real_user_baseline: Mapping[str, Any] | Sequence[str] | None,
        warnings: list[str],
    ) -> dict[str, Any] | None:
        if real_user_baseline is None:
            warnings.append("No real user baseline supplied; baseline comparison skipped.")
            return None
        real_list = (
            list(real_user_baseline.get("responses", ()))
            if isinstance(real_user_baseline, Mapping)
            else list(real_user_baseline)
        )
        if not real_list:
            warnings.append("Baseline contained no responses; comparison skipped.")
            return None
        return self.compare_to_baseline(responses, [str(x) for x in real_list])

    async def evaluate(
        self,
        simulation_result: Any,
        real_user_baseline: Mapping[str, Any] | Sequence[str] | None = None,
    ) -> RealismScore:
        """Compute all realism metrics with graceful degradation on partial or missing inputs."""
        warnings: list[str] = []
        try:
            transcript, personas, responses = self._extract_transcript_and_responses(
                simulation_result
            )
            hallucinations = self._detect_hallucinations(responses)
            metric_values, inconsistencies, examples = self._compute_submetrics(
                transcript, personas, responses, hallucinations, warnings
            )
            active_weight = sum(self.weights[k] for k in metric_values)
            overall = (
                sum(metric_values[k] * self.weights[k] for k in metric_values) / active_weight
                if active_weight > 0
                else 0.0
            )
            baseline_comparison = self._compare_optional_baseline(
                responses, real_user_baseline, warnings
            )

            return RealismScore(
                overall_score=round(overall, 2),
                response_diversity=round(metric_values.get("response_diversity", 0.0), 2),
                demographic_consistency=round(metric_values.get("demographic_consistency", 0.0), 2),
                interaction_plausibility=round(
                    metric_values.get("interaction_plausibility", 0.0), 2
                ),
                conversational_coherence=round(
                    metric_values.get("conversational_coherence", 0.0), 2
                ),
                hallucinations=hallucinations,
                inconsistencies=inconsistencies,
                examples=examples,
                meets_threshold=overall >= self.threshold,
                baseline_comparison=baseline_comparison,
                warnings=warnings,
            )
        except Exception as exc:  # EH-4.2: return 0.0 score with clear diagnostic explanation
            logger.error("simulation.realism.evaluate_failed error=%s", exc)
            return RealismScore(
                overall_score=0.0,
                response_diversity=0.0,
                demographic_consistency=0.0,
                interaction_plausibility=0.0,
                conversational_coherence=0.0,
                meets_threshold=False,
                warnings=[f"Realism evaluation failed: {exc}"],
            )

    async def evaluate_batch(
        self,
        simulation_results: Sequence[Any],
        real_user_baselines: Sequence[Mapping[str, Any] | Sequence[str] | None] | None = None,
    ) -> list[RealismScore]:
        """Evaluate realism across a batch of simulation runs."""
        scores: list[RealismScore] = []
        for idx, sim_res in enumerate(simulation_results):
            baseline = (
                real_user_baselines[idx]
                if real_user_baselines is not None and idx < len(real_user_baselines)
                else None
            )
            scores.append(await self.evaluate(sim_res, real_user_baseline=baseline))
        return scores

    def generate_report(self, realism_scores: Sequence[RealismScore]) -> str:
        """Render a product-manager-friendly Markdown realism summary report."""
        if not realism_scores:
            return "# Simulation Realism Report\n\nNo simulation runs evaluated.\n"
        avg = sum(s.overall_score for s in realism_scores) / len(realism_scores)
        passing = sum(1 for s in realism_scores if s.meets_threshold)
        pass_pct = (passing / len(realism_scores)) * 100.0
        lines = [
            "# Simulation Realism Report",
            "",
            f"- **Runs evaluated:** {len(realism_scores)}",
            f"- **Average realism score:** {avg:.2f}/100 (threshold: {self.threshold:.0f})",
            f"- **Threshold pass rate:** {passing}/{len(realism_scores)} ({pass_pct:.1f}%)",
            "",
            "| Run | Overall | Diversity | Consistency | Plausibility | Coherence | Status |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for idx, sc in enumerate(realism_scores, start=1):
            lines.append(
                f"| #{idx} | {sc.overall_score:.1f} | {sc.response_diversity:.1f} | "
                f"{sc.demographic_consistency:.1f} | {sc.interaction_plausibility:.1f} | "
                f"{sc.conversational_coherence:.1f} | {'PASS' if sc.meets_threshold else 'FAIL'} |"
            )
        good_samples = [ex for sc in realism_scores for ex in sc.examples.get("good", ())][:3]
        poor_samples = [ex for sc in realism_scores for ex in sc.examples.get("poor", ())][:3]
        if good_samples:
            lines.append("\n## High-Realism Examples")
            lines.extend(f"- {s}" for s in good_samples)
        if poor_samples:
            lines.append("\n## Low-Realism / Flagged Examples")
            lines.extend(f"- {s}" for s in poor_samples)
        return "\n".join(lines) + "\n"


__all__ = [
    "RealismEvaluator",
    "RealismScore",
]
