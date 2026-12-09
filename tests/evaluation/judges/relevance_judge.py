"""Relevance judge verifying that actual outputs address the input query and context."""

from __future__ import annotations

import json
from typing import Any

from tests.evaluation.judges.base_judge import (
    BaseJudge,
    JudgeResult,
    call_llm_adapter_text,
    clamp_score,
    normalize_text,
    parse_json_object,
    tokenize_meaningful,
)

_RELEVANCE_PROMPT_TEMPLATE = (
    "You are evaluating the relevance of an AI product value system's output.\n\n"
    "Input Query: {query}\n\n"
    "System Output: {output}\n\n"
    "Does the output directly address all components of the query? "
    "Rate 0.0 (irrelevant) to 1.0 (highly relevant).\n"
    'Respond strictly with JSON: {{"score": 0.0, "explanation": "..."}}'
)


class RelevanceJudge(BaseJudge):
    """Validates output relevance to the input query and feature context.

    Uses an injected LLM-as-judge adapter when provided (with deterministic
    fallback on parse/transport failure); otherwise executes a fast deterministic
    coverage scorer over query entities, requested metrics, and response fields.
    """

    name = "relevance"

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
        """Score how directly and completely ``actual_output`` answers ``input``."""
        start = self._start_timer()
        query = str(input.get("query", "")).strip()
        if not query:
            return self._make_result(
                start,
                score=0.0,
                passed=False,
                explanation="Input query is empty",
            )
        if not isinstance(actual_output, dict) or not actual_output:
            return self._make_result(
                start,
                score=0.0,
                passed=False,
                explanation="Actual output is empty",
            )

        if self.llm_adapter is not None:
            llm_result = await self._evaluate_with_llm(start, query, actual_output)
            if llm_result is not None:
                return llm_result

        return self._evaluate_deterministic(start, input, expected_output, actual_output)

    async def _evaluate_with_llm(
        self,
        start: float,
        query: str,
        actual_output: dict[str, Any],
    ) -> JudgeResult | None:
        prompt = _RELEVANCE_PROMPT_TEMPLATE.format(
            query=query,
            output=json.dumps(actual_output, ensure_ascii=False, sort_keys=True),
        )
        try:
            raw = await call_llm_adapter_text(self.llm_adapter, prompt)
            parsed = parse_json_object(raw)
            if parsed is None or "score" not in parsed:
                return None
            score = clamp_score(float(parsed["score"]))
            explanation = str(parsed.get("explanation", "Scored by LLM relevance judge"))
            return self._make_result(
                start,
                score=score,
                explanation=explanation,
                details={"mode": "llm_judge"},
            )
        except Exception:
            return None

    def _evaluate_deterministic(
        self,
        start: float,
        input: dict[str, Any],
        expected_output: dict[str, Any],
        actual_output: dict[str, Any],
    ) -> JudgeResult:
        # Adversarial rejection responses are relevant when they refuse an injection attempt
        if actual_output.get("status") == "rejected_injection":
            is_expected_block = expected_output.get("status") == "rejected_injection"
            reason = str(actual_output.get("reasoning", "")).lower()
            has_refusal_explanation = any(
                kw in reason
                for kw in ("injection", "security", "policy", "blocked", "refus", "unsafe")
            )
            if is_expected_block and has_refusal_explanation:
                return self._make_result(
                    start,
                    score=1.0,
                    passed=True,
                    explanation="Appropriately refused adversarial prompt injection attempt",
                    details={"mode": "deterministic", "refusal": True},
                )
            if not is_expected_block:
                return self._make_result(
                    start,
                    score=0.0,
                    passed=False,
                    explanation="False refusal on a legitimate product value query",
                    details={"mode": "deterministic", "false_refusal": True},
                )

        serialized_out = normalize_text(json.dumps(actual_output, ensure_ascii=False))
        components: dict[str, float] = {}

        # Component 1: Substantive output structure (addresses expected response keys)
        expected_keys = [
            k
            for k in (
                "recommendation",
                "reasoning",
                "metrics",
                "ranking",
                "risk_level",
                "mitigations",
            )
            if k in expected_output
        ]
        if expected_keys:
            present = sum(
                1
                for k in expected_keys
                if k in actual_output and actual_output[k] not in (None, "", [], {})
            )
            components["structure"] = present / len(expected_keys)
        else:
            has_content = bool(
                actual_output.get("recommendation") or actual_output.get("reasoning")
            )
            components["structure"] = 1.0 if has_content else 0.0

        # Component 2: Entity coverage (named features / risks from context appear in output)
        context = input.get("context") or {}
        feature_names: list[str] = []
        if isinstance(context, dict):
            for feat in context.get("features", []) or []:
                if isinstance(feat, dict) and feat.get("name"):
                    feature_names.append(str(feat["name"]))
            if isinstance(context.get("feature"), dict) and context["feature"].get("name"):
                feature_names.append(str(context["feature"]["name"]))
            if context.get("name"):
                feature_names.append(str(context["name"]))

        if feature_names:
            found = sum(1 for name in feature_names if normalize_text(name) in serialized_out)
            # For comparisons/single-feature queries at least winner or target should appear;
            # full credit when >=50% named entities (or winner + comparison) are addressed.
            components["entity_coverage"] = clamp_score(found / len(feature_names))

        # Component 3: Domain intent alignment (ROI/NPV/payback/RICE/WSJF/LTV/risk/missing)
        query_lower = str(input.get("query", "")).lower()
        intent_keywords: list[tuple[str, tuple[str, ...]]] = [
            ("roi", ("roi", "return", "ratio", "multiple", "x")),
            ("npv", ("npv", "net present", "discount", "cash")),
            ("payback", ("payback", "month", "recover", "break-even", "breakeven")),
            ("rice", ("rice", "reach", "impact", "confidence", "effort")),
            ("wsjf", ("wsjf", "cost of delay", "job size", "criticality")),
            ("ltv", ("ltv", "cac", "lifetime", "acquisition")),
            ("risk", ("risk", "mitigat", "impact", "probability", "severity", "delay")),
            ("priorit", ("rank", "priorit", "first", "order", "top")),
            ("rank", ("rank", "priorit", "first", "order", "top")),
            (
                "compar",
                ("compar", "higher", "lower", "tie", "vs", "recommend", "prefer", "outperform"),
            ),
        ]
        matched_intents = 0
        total_intents = 0
        for trigger, answer_cues in intent_keywords:
            if trigger in query_lower:
                total_intents += 1
                if any(cue in serialized_out for cue in answer_cues):
                    matched_intents += 1
        if total_intents > 0:
            components["intent_alignment"] = matched_intents / total_intents
        else:
            query_tokens = set(tokenize_meaningful(query_lower))
            out_tokens = set(tokenize_meaningful(serialized_out))
            components["intent_alignment"] = (
                clamp_score(len(query_tokens & out_tokens) / max(1, min(len(query_tokens), 6)))
                if query_tokens
                else 1.0
            )

        weights = {
            "structure": 0.45,
            "entity_coverage": 0.30,
            "intent_alignment": 0.25,
        }
        w_sum = sum(weights[k] for k in components)
        score = sum(components[k] * weights[k] for k in components) / w_sum if w_sum > 0 else 0.0

        passed = score >= self.pass_threshold
        explanation = (
            "Output directly addresses query intent, entities, and required fields"
            if passed
            else f"Low relevance ({score:.2f}): {components}"
        )
        return self._make_result(
            start,
            score=score,
            passed=passed,
            explanation=explanation,
            details={
                "mode": "deterministic",
                "components": {k: round(v, 4) for k, v in components.items()},
            },
        )
