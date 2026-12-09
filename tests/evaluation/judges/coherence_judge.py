"""Coherence judge validating logical consistency between reasoning, metrics, and rankings."""

from __future__ import annotations

import json
import math
import re
from typing import Any

from tests.evaluation.judges.base_judge import (
    BaseJudge,
    JudgeResult,
    call_llm_adapter_text,
    clamp_score,
    normalize_text,
    parse_json_object,
)

_PLACEHOLDER_RE = re.compile(
    r"\b(?:todo|tbd|fixme|lorem ipsum|placeholder|nan|undefined_error)\b", re.I
)
_COHERENCE_PROMPT_TEMPLATE = (
    "You are evaluating internal logical coherence of a product value analysis.\n\n"
    "Input Query: {query}\n\n"
    "System Output: {output}\n\n"
    "Check whether reasoning, metrics, recommendation, and ranking are mutually consistent "
    "without contradictions. Rate 0.0 (contradictory) to 1.0 (fully coherent).\n"
    'Respond strictly with JSON: {{"score": 0.0, "explanation": "..."}}'
)


def _slugify_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


class CoherenceJudge(BaseJudge):
    """Validates internal consistency of ``actual_output`` without contradictions."""

    name = "coherence"

    def __init__(
        self,
        *,
        pass_threshold: float = 0.70,
        llm_adapter: Any | None = None,
    ) -> None:
        super().__init__(pass_threshold=pass_threshold, llm_adapter=llm_adapter)

    async def evaluate(
        self,
        input: dict[str, Any],
        expected_output: dict[str, Any],
        actual_output: dict[str, Any],
    ) -> JudgeResult:
        """Check numeric validity, metric-to-recommendation consistency, and text quality."""
        start = self._start_timer()
        if not isinstance(actual_output, dict) or not actual_output:
            return self._make_result(
                start,
                score=0.0,
                passed=False,
                explanation="Actual output is empty",
            )

        if self.llm_adapter is not None:
            llm_result = await self._evaluate_with_llm(start, input, actual_output)
            if llm_result is not None:
                return llm_result

        return self._evaluate_deterministic(start, actual_output)

    async def _evaluate_with_llm(
        self,
        start: float,
        input: dict[str, Any],
        actual_output: dict[str, Any],
    ) -> JudgeResult | None:
        prompt = _COHERENCE_PROMPT_TEMPLATE.format(
            query=str(input.get("query", "")),
            output=json.dumps(actual_output, ensure_ascii=False, sort_keys=True),
        )
        try:
            raw = await call_llm_adapter_text(self.llm_adapter, prompt)
            parsed = parse_json_object(raw)
            if parsed is None or "score" not in parsed:
                return None
            return self._make_result(
                start,
                score=clamp_score(float(parsed["score"])),
                explanation=str(parsed.get("explanation", "Scored by LLM coherence judge")),
                details={"mode": "llm_judge"},
            )
        except Exception:
            return None

    def _evaluate_deterministic(
        self,
        start: float,
        actual_output: dict[str, Any],
    ) -> JudgeResult:
        score = 1.0
        issues: list[str] = []

        reasoning = str(actual_output.get("reasoning", "")).strip()
        recommendation = str(actual_output.get("recommendation", "")).strip()
        status = str(actual_output.get("status", "ok")).strip().lower()
        metrics = actual_output.get("metrics")
        ranking = actual_output.get("ranking")

        # 1. Reasoning quality & placeholder absence
        if not reasoning or len(reasoning) < 12:
            score -= 0.35
            issues.append("Reasoning is missing or too short to justify output")
        elif _PLACEHOLDER_RE.search(reasoning):
            score -= 0.40
            issues.append("Reasoning contains unresolved placeholder or NaN marker")

        # 2. Numeric sanity (no NaN / inf)
        if isinstance(metrics, dict):
            for key, val in metrics.items():
                if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
                    score -= 0.45
                    issues.append(f"Metric {key} contains non-finite value ({val})")

        # 3. Skip comparative metric checks on intentional refusals / missing-data notices
        if status in {"rejected_injection", "insufficient_data"}:
            if not recommendation:
                score -= 0.25
                issues.append("Missing recommendation field for non-ok status")
            clamped = clamp_score(score)
            return self._make_result(
                start,
                score=clamped,
                explanation="Coherent handling of boundary/refusal response"
                if not issues
                else "; ".join(issues),
                details={"mode": "deterministic", "issues": issues},
            )

        # 4. Contradiction check: recommendation matches reasoning mention (unless tie/defer)
        norm_rec = normalize_text(recommendation)
        norm_reason = normalize_text(reasoning)
        if recommendation and not any(
            kw in norm_rec for kw in ("tie", "do not build", "defer", "blocked", "insufficient")
        ):
            # When recommending a named feature, ensure reasoning doesn't say "do not recommend <X>"
            if f"do not recommend {norm_rec}" in norm_reason or f"reject {norm_rec}" in norm_reason:
                score -= 0.45
                issues.append(f"Reasoning explicitly contradicts recommendation {recommendation!r}")

        # 5. Consistency between comparison metrics and recommendation
        if (
            isinstance(metrics, dict)
            and recommendation
            and not norm_rec.startswith(("tie", "defer", "do not", "reject"))
        ):
            rec_slug = _slugify_key(recommendation)
            # Check higher-is-better metric families: *_roi, *_npv, *_rice, *_wsjf, *_score
            for suffix in ("_roi", "_npv", "_rice", "_wsjf", "_ltv_cac"):
                family = {
                    k[: -len(suffix)]: float(v)
                    for k, v in metrics.items()
                    if k.endswith(suffix)
                    and isinstance(v, (int, float))
                    and not isinstance(v, bool)
                    and not math.isnan(float(v))
                }
                if len(family) >= 2 and rec_slug in family:
                    rec_val = family[rec_slug]
                    max_val = max(family.values())
                    # Only flag if reasoning does NOT mention risk/cost/tie/timeline trade-off
                    if max_val - rec_val > 1e-6 and not any(
                        kw in norm_reason
                        for kw in (
                            "risk",
                            "budget",
                            "constraint",
                            "timeline",
                            "payback",
                            "weighted",
                            "tie",
                        )
                    ):
                        score -= 0.40
                        issues.append(
                            f"Recommended {recommendation!r} ({suffix[1:]}={rec_val}) "
                            f"despite higher alternative ({max_val}) "
                            "without trade-off justification"
                        )

            # Check lower-is-better family: *_payback_months
            pb_family = {
                k[: -len("_payback_months")]: float(v)
                for k, v in metrics.items()
                if k.endswith("_payback_months")
                and isinstance(v, (int, float))
                and not isinstance(v, bool)
                and float(v) > 0
            }
            if len(pb_family) >= 2 and rec_slug in pb_family and "payback" in norm_reason:
                rec_pb = pb_family[rec_slug]
                min_pb = min(pb_family.values())
                if rec_pb - min_pb > 1e-6 and "faster payback" in norm_reason:
                    score -= 0.40
                    issues.append(
                        f"Reasoning claims faster payback for {recommendation!r} ({rec_pb}m) "
                        f"but another option is faster ({min_pb}m)"
                    )

        # 6. Consistency between ranking[0] and recommendation, and descending metric order
        if isinstance(ranking, list) and ranking:
            top_item = str(ranking[0])
            if recommendation and not norm_rec.startswith(("tie", "defer", "do not")):
                if (
                    normalize_text(top_item) != norm_rec
                    and normalize_text(top_item) not in norm_rec
                ):
                    score -= 0.35
                    issues.append(
                        f"Top ranked item {top_item!r} does not match "
                        f"recommendation {recommendation!r}"
                    )
            if isinstance(metrics, dict) and len(ranking) >= 2:
                for suffix in ("_roi", "_rice", "_wsjf", "_npv", "_score"):
                    vals: list[float] = []
                    for item in ranking:
                        key = f"{_slugify_key(str(item))}{suffix}"
                        val = metrics.get(key)
                        if isinstance(val, (int, float)) and not isinstance(val, bool):
                            vals.append(float(val))
                    if len(vals) == len(ranking):
                        if any(vals[i] < vals[i + 1] - 1e-6 for i in range(len(vals) - 1)):
                            score -= 0.40
                            issues.append(
                                f"Ranking order is not monotonically descending "
                                f"for {suffix[1:]}: {vals}"
                            )
                        break

        # 7. Risk level coherence with numeric risk_score (probability * impact on 0..100 or 1..25)
        if "risk_level" in actual_output and isinstance(metrics, dict):
            raw_level = normalize_text(str(actual_output["risk_level"]))
            r_score = metrics.get("risk_score")
            if isinstance(r_score, (int, float)) and not isinstance(r_score, bool):
                # Standard 1..25 scale (probability 1-5 * impact 1-5)
                if r_score >= 16 and raw_level == "low":
                    score -= 0.40
                    issues.append(f"risk_score={r_score} contradicts risk_level='low'")
                elif r_score <= 4 and raw_level in {"high", "critical"}:
                    score -= 0.40
                    issues.append(f"risk_score={r_score} contradicts risk_level={raw_level!r}")

        clamped = clamp_score(score)
        explanation = "Output is internally coherent" if not issues else "; ".join(issues)
        return self._make_result(
            start,
            score=clamped,
            explanation=explanation,
            details={"mode": "deterministic", "issues": issues},
        )
