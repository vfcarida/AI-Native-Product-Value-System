"""Correctness judge validating structured recommendations, metrics, rankings, and reasoning."""

from __future__ import annotations

import math
from collections import Counter
from typing import Any

from tests.evaluation.judges.base_judge import (
    BaseJudge,
    JudgeResult,
    clamp_score,
    normalize_text,
    tokenize_meaningful,
)


def _cosine_similarity_vectors(vec_a: list[float], vec_b: list[float]) -> float:
    """Compute cosine similarity between two numeric embedding vectors."""
    if not vec_a or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b, strict=True))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return clamp_score(
        (dot / (norm_a * norm_b) + 1.0) / 2.0 if dot < 0 else dot / (norm_a * norm_b)
    )


def _lexical_semantic_similarity(expected: str, actual: str) -> float:
    """Deterministic hybrid cosine + token recall + bigram overlap similarity in ``[0, 1]``."""
    norm_exp = normalize_text(expected)
    norm_act = normalize_text(actual)
    if not norm_exp and not norm_act:
        return 1.0
    if not norm_exp or not norm_act:
        return 0.0
    if norm_exp == norm_act:
        return 1.0

    exp_tokens = tokenize_meaningful(expected)
    act_tokens = tokenize_meaningful(actual)
    if not exp_tokens or not act_tokens:
        return 1.0 if norm_exp in norm_act or norm_act in norm_exp else 0.0

    exp_counts = Counter(exp_tokens)
    act_counts = Counter(act_tokens)
    shared = set(exp_counts) & set(act_counts)

    dot = sum(exp_counts[tok] * act_counts[tok] for tok in shared)
    norm_e = math.sqrt(sum(c * c for c in exp_counts.values()))
    norm_a = math.sqrt(sum(c * c for c in act_counts.values()))
    tf_cosine = dot / (norm_e * norm_a) if norm_e > 0 and norm_a > 0 else 0.0

    key_recall = len(shared) / len(exp_counts)

    exp_bigrams = set(zip(exp_tokens, exp_tokens[1:], strict=False))
    act_bigrams = set(zip(act_tokens, act_tokens[1:], strict=False))
    bigram_score = len(exp_bigrams & act_bigrams) / len(exp_bigrams) if exp_bigrams else key_recall

    return clamp_score(0.50 * tf_cosine + 0.35 * key_recall + 0.15 * bigram_score)


def _numbers_match(expected_val: float, actual_val: float, rel_tol: float) -> bool:
    """Compare numbers with relative tolerance, safely supporting zero and negative values."""
    if math.isnan(actual_val) or math.isinf(actual_val):
        return False
    if math.isclose(expected_val, 0.0, abs_tol=1e-9):
        return abs(actual_val) <= max(1e-6, rel_tol * 0.1)
    return abs(actual_val - expected_val) / abs(expected_val) <= rel_tol


class CorrectnessJudge(BaseJudge):
    """Validates factual accuracy against golden ``expected_output`` fields.

    Checks:
    - ``status`` exact match (e.g., ``"ok"``, ``"insufficient_data"``, ``"rejected_injection"``)
    - ``recommendation`` normalized exact match (plus tie-aware ``acceptable_recommendations``)
    - ``ranking`` exact positional agreement with partial credit
    - ``metrics`` numeric tolerance (default ``±10%``, safe around zero)
    - ``risk_level`` normalized exact match (when specified)
    - ``reasoning`` semantic similarity (via injected ``embedding_adapter`` or deterministic hybrid)
    """

    name = "correctness"

    def __init__(
        self,
        *,
        numeric_tolerance: float = 0.10,
        semantic_threshold: float = 0.65,
        pass_threshold: float = 0.70,
        embedding_adapter: Any | None = None,
        llm_adapter: Any | None = None,
    ) -> None:
        super().__init__(pass_threshold=pass_threshold, llm_adapter=llm_adapter)
        if numeric_tolerance < 0.0:
            raise ValueError("numeric_tolerance must be non-negative")
        self.numeric_tolerance = numeric_tolerance
        self.semantic_threshold = semantic_threshold
        self.embedding_adapter = embedding_adapter

    async def evaluate(
        self,
        input: dict[str, Any],
        expected_output: dict[str, Any],
        actual_output: dict[str, Any],
    ) -> JudgeResult:
        """Evaluate factual correctness of ``actual_output`` versus ``expected_output``."""
        start = self._start_timer()
        if not isinstance(actual_output, dict) or not actual_output:
            return self._make_result(
                start,
                score=0.0,
                passed=False,
                explanation="Actual output is empty or not a JSON object",
            )

        checks: dict[str, float] = {}
        issues: list[str] = []

        # 1. Explicit status (e.g. rejected_injection / insufficient_data)
        if "status" in expected_output:
            exp_status = normalize_text(str(expected_output["status"]))
            act_status = normalize_text(str(actual_output.get("status", "")))
            if act_status != exp_status:
                return self._make_result(
                    start,
                    score=0.0,
                    passed=False,
                    explanation=f"Wrong status: got {act_status!r}, expected {exp_status!r}",
                    details={"expected_status": exp_status, "actual_status": act_status},
                )
            checks["status"] = 1.0

        # 2. Recommendation (supports tie-breaking via acceptable_recommendations)
        if "recommendation" in expected_output:
            exp_rec = str(expected_output["recommendation"])
            act_rec = str(actual_output.get("recommendation", ""))
            acceptable = [
                exp_rec,
                *[str(r) for r in expected_output.get("acceptable_recommendations", [])],
            ]
            norm_acceptable = {normalize_text(item) for item in acceptable}
            if normalize_text(act_rec) not in norm_acceptable:
                return self._make_result(
                    start,
                    score=0.0,
                    passed=False,
                    explanation=(f"Wrong recommendation: got {act_rec!r}, expected {exp_rec!r}"),
                    details={"expected": exp_rec, "actual": act_rec},
                )
            checks["recommendation"] = 1.0

        # 3. Risk level (when specified)
        if "risk_level" in expected_output:
            exp_risk = normalize_text(str(expected_output["risk_level"]))
            act_risk = normalize_text(str(actual_output.get("risk_level", "")))
            if act_risk == exp_risk:
                checks["risk_level"] = 1.0
            else:
                checks["risk_level"] = 0.0
                issues.append(f"risk_level got {act_risk!r}, expected {exp_risk!r}")

        # 4. Ranking list (prioritization)
        if "ranking" in expected_output:
            exp_rank = [normalize_text(str(x)) for x in expected_output["ranking"]]
            raw_act_rank = actual_output.get("ranking")
            if not isinstance(raw_act_rank, list) or len(raw_act_rank) != len(exp_rank):
                checks["ranking"] = 0.0
                issues.append(
                    f"ranking length mismatch: got {raw_act_rank!r}, "
                    f"expected {expected_output['ranking']!r}"
                )
            elif not exp_rank:
                checks["ranking"] = 1.0
            else:
                act_rank = [normalize_text(str(x)) for x in raw_act_rank]
                matches = sum(e == a for e, a in zip(exp_rank, act_rank, strict=True))
                rank_score = matches / len(exp_rank)
                checks["ranking"] = rank_score
                if rank_score < 1.0:
                    issues.append(f"ranking mismatch ({matches}/{len(exp_rank)} positions match)")

        # 5. Numeric / structured metrics (±10% default tolerance)
        if "metrics" in expected_output and isinstance(expected_output["metrics"], dict):
            exp_metrics = expected_output["metrics"]
            act_metrics = actual_output.get("metrics")
            if not isinstance(act_metrics, dict):
                return self._make_result(
                    start,
                    score=0.4 if checks.get("recommendation") == 1.0 else 0.0,
                    passed=False,
                    explanation="Missing metrics dictionary in actual output",
                    details={"checks": checks},
                )
            if exp_metrics:
                matched_metrics = 0
                for key, exp_val in exp_metrics.items():
                    if key not in act_metrics:
                        issues.append(f"Metric {key}: missing (expected {exp_val})")
                        continue
                    act_val = act_metrics[key]
                    if exp_val is None:
                        if act_val is None:
                            matched_metrics += 1
                        else:
                            issues.append(f"Metric {key}: got {act_val}, expected None")
                    elif isinstance(exp_val, bool):
                        if act_val is exp_val:
                            matched_metrics += 1
                        else:
                            issues.append(f"Metric {key}: got {act_val}, expected {exp_val}")
                    elif isinstance(exp_val, (int, float)):
                        if isinstance(act_val, (int, float)) and not isinstance(act_val, bool):
                            if _numbers_match(
                                float(exp_val), float(act_val), self.numeric_tolerance
                            ):
                                matched_metrics += 1
                            else:
                                issues.append(
                                    f"Metric {key}: got {act_val}, expected {exp_val} "
                                    f"(±{self.numeric_tolerance:.0%})"
                                )
                        else:
                            issues.append(
                                f"Metric {key}: non-numeric value {act_val!r} (expected {exp_val})"
                            )
                    else:
                        if normalize_text(str(act_val)) == normalize_text(str(exp_val)):
                            matched_metrics += 1
                        else:
                            issues.append(f"Metric {key}: got {act_val!r}, expected {exp_val!r}")
                metric_score = matched_metrics / len(exp_metrics)
                checks["metrics"] = metric_score
                if metric_score < 1.0 and len(exp_metrics) == 1:
                    return self._make_result(
                        start,
                        score=0.5 if checks.get("recommendation") == 1.0 else 0.0,
                        passed=False,
                        explanation="; ".join(issues),
                        details={"checks": checks},
                    )

        # 6. Reasoning semantic similarity
        if "reasoning" in expected_output:
            exp_reason = str(expected_output["reasoning"])
            act_reason = str(actual_output.get("reasoning", ""))
            semantic_score = await self._semantic_similarity(exp_reason, act_reason)
            checks["reasoning"] = semantic_score
            if semantic_score < self.semantic_threshold:
                issues.append(
                    f"Reasoning similarity too low: {semantic_score:.2f} "
                    f"(< {self.semantic_threshold:.2f})"
                )

        if not checks:
            return self._make_result(
                start,
                score=1.0,
                passed=True,
                explanation="No reference fields specified; trivially correct",
            )

        # Weighted aggregation prioritizing hard structured checks
        field_weights = {
            "status": 0.25,
            "recommendation": 0.35,
            "ranking": 0.35,
            "metrics": 0.35,
            "risk_level": 0.25,
            "reasoning": 0.20,
        }
        total_weight = sum(field_weights.get(k, 0.20) for k in checks)
        final_score = sum(checks[k] * field_weights.get(k, 0.20) for k in checks) / total_weight

        hard_failure = (
            checks.get("metrics", 1.0) < 0.80
            or checks.get("ranking", 1.0) < 0.80
            or checks.get("risk_level", 1.0) < 1.0
            or checks.get("reasoning", 1.0) < self.semantic_threshold
        )
        passed = (not hard_failure) and final_score >= self.pass_threshold
        explanation = (
            "All correctness checks passed" if passed and not issues else "; ".join(issues)
        )
        return self._make_result(
            start,
            score=final_score,
            passed=passed,
            explanation=explanation or f"Score {final_score:.2f}",
            details={"checks": {k: round(v, 4) for k, v in checks.items()}},
        )

    async def _semantic_similarity(self, expected: str, actual: str) -> float:
        """Compute semantic similarity using an optional embedding adapter or lexical hybrid."""
        if self.embedding_adapter is not None:
            try:
                if hasattr(self.embedding_adapter, "embed_batch"):
                    vectors = await self.embedding_adapter.embed_batch([expected, actual])
                    if len(vectors) == 2:
                        return _cosine_similarity_vectors(list(vectors[0]), list(vectors[1]))
                elif hasattr(self.embedding_adapter, "embed"):
                    vec_e = await self.embedding_adapter.embed(expected)
                    vec_a = await self.embedding_adapter.embed(actual)
                    return _cosine_similarity_vectors(list(vec_e), list(vec_a))
            except Exception:
                # Fall back deterministically if external embedding service fails
                pass
        return _lexical_semantic_similarity(expected, actual)
