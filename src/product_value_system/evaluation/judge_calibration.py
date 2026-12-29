"""
LLM-as-a-Judge Human Calibration, Measurement Science & Seeded-Fault Suite
(EVO-P3-13 + Wave 25 EverydayBench ``arXiv:2611.25146v2``).

Provides:
- ``compute_cohens_kappa``: Binary Pass/Fail inter-rater reliability.
- ``compute_linearly_weighted_kappa``: Ordinal linearly weighted Cohen's kappa
  (Cohen 1968) for 3-class grounding verdicts and 1..5 rubric scores.
- ``calibrate_judge`` & ``measure_positional_bias``: Human calibration & swap invariance.
- ``SeededFaultHarness``: Injects EverydayBench's four controlled grounding faults
  (``cross_domain_citation_swap``, ``same_site_citation_swap``, ``value_perturbation``,
  ``entity_substitution``) plus clean control to validate evaluator sensitivity.
- ``measure_repetition_stability``: Computes within-trace SD across repeated scoring runs.
"""

from __future__ import annotations

import inspect
import re
import statistics
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from product_value_system.evaluation.judge import Judge
from product_value_system.security.misinformation.fact_checker import (
    ClaimWithCitation,
    SourceDocument,
    SourceGroundingVerifier,
)

PairwiseJudgeFn = Callable[[str, str], Awaitable[str] | str]
SeededFaultClass = Literal[
    "cross_domain_citation_swap",
    "same_site_citation_swap",
    "value_perturbation",
    "entity_substitution",
    "control_unmodified",
]


@dataclass(frozen=True)
class CalibrationSample:
    """Single human-labeled ground-truth sample for judge calibration."""

    sample_id: str
    artifact: dict[str, Any]
    human_passed: bool
    human_score: float
    context: dict[str, Any] | None = None


@dataclass(frozen=True)
class CalibrationReport:
    """Statistical calibration report comparing an AI Judge against human labels."""

    judge_name: str
    sample_count: int
    cohens_kappa: float
    exact_agreement: float
    mae: float
    kappa_threshold: float
    passed_calibration: bool
    per_sample: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``CalibrationReport`` instance to a plain dictionary."""
        return {
            "judge_name": self.judge_name,
            "sample_count": self.sample_count,
            "cohens_kappa": round(self.cohens_kappa, 4),
            "exact_agreement": round(self.exact_agreement, 4),
            "mae": round(self.mae, 4),
            "kappa_threshold": self.kappa_threshold,
            "passed_calibration": self.passed_calibration,
            "per_sample": list(self.per_sample),
        }


@dataclass(frozen=True)
class PairwiseComparisonSample:
    """Pair of candidate outputs used to test judge position-swap bias."""

    pair_id: str
    option_a: str
    option_b: str


@dataclass(frozen=True)
class PositionalBiasReport:
    """Positional invariance report across ``(A, B)`` vs. ``(B, A)`` comparisons."""

    total_pairs: int
    inconsistent_pairs: int
    positional_bias_rate: float
    max_allowed_bias_rate: float
    passed: bool
    details: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class SeededFaultCase:
    """Single clean or fault-injected grounding validation test case."""

    case_id: str
    fault_class: SeededFaultClass
    claim: ClaimWithCitation
    sources_by_url: dict[str, SourceDocument]


@dataclass(frozen=True)
class SeededFaultReport:
    """Evaluator validation metrics across 4 seeded fault classes + unmodified control."""

    total_seeded_failures: int
    detected_seeded_failures: int
    overall_detection_rate: float
    control_total: int
    control_false_positives: int
    control_false_positive_rate: float
    per_class: dict[str, dict[str, Any]]
    min_detection_rate: float
    max_control_fp_rate: float
    passed: bool

    def to_dict(self) -> dict[str, Any]:
        """Serialize seeded-fault report for CI gates and UI dashboards."""
        return {
            "total_seeded_failures": self.total_seeded_failures,
            "detected_seeded_failures": self.detected_seeded_failures,
            "overall_detection_rate": round(self.overall_detection_rate, 4),
            "control_total": self.control_total,
            "control_false_positives": self.control_false_positives,
            "control_false_positive_rate": round(self.control_false_positive_rate, 4),
            "per_class": dict(self.per_class),
            "min_detection_rate": self.min_detection_rate,
            "max_control_fp_rate": self.max_control_fp_rate,
            "passed": self.passed,
        }


@dataclass(frozen=True)
class RepetitionStabilityReport:
    """Within-trace standard deviation report across repeated judge runs (Table 2)."""

    trace_count: int
    reruns_per_trace: int
    mean_reward: float
    mean_within_trace_sd: float
    max_allowed_sd: float
    passed: bool
    per_trace_sd: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize repetition stability report."""
        return {
            "trace_count": self.trace_count,
            "reruns_per_trace": self.reruns_per_trace,
            "mean_reward": round(self.mean_reward, 4),
            "mean_within_trace_sd": round(self.mean_within_trace_sd, 4),
            "max_allowed_sd": self.max_allowed_sd,
            "passed": self.passed,
            "per_trace_sd": {k: round(v, 4) for k, v in self.per_trace_sd.items()},
        }


def compute_cohens_kappa(
    y_human: Sequence[bool],
    y_judge: Sequence[bool],
) -> float:
    """Compute Cohen's Kappa inter-rater reliability in ``[-1.0, 1.0]``."""
    if len(y_human) != len(y_judge) or not y_human:
        raise ValueError("y_human and y_judge must be non-empty sequences of equal length")

    n = len(y_human)
    tp = tn = fp = fn = 0
    for h, j in zip(y_human, y_judge, strict=True):
        if h and j:
            tp += 1
        elif h:
            fn += 1
        elif j:
            fp += 1
        else:
            tn += 1

    po = (tp + tn) / n
    p_human_pos = (tp + fn) / n
    p_judge_pos = (tp + fp) / n
    p_human_neg = (tn + fp) / n
    p_judge_neg = (tn + fn) / n
    pe = (p_human_pos * p_judge_pos) + (p_human_neg * p_judge_neg)

    if abs(1.0 - pe) < 1e-12:
        return 1.0 if abs(po - 1.0) < 1e-12 else 0.0
    return (po - pe) / (1.0 - pe)


def compute_linearly_weighted_kappa(
    y_human: Sequence[int],
    y_judge: Sequence[int],
    *,
    min_rating: int | None = None,
    max_rating: int | None = None,
) -> float:
    """Compute linearly weighted Cohen's kappa (Cohen 1968) for ordinal verdicts.

    Used in EverydayBench Section 4.2 for both 3-point grounding verdicts
    (``not_matched=0, partial_match=1, matched=2``) and 5-point component rubrics (``1..5``).
    """
    if len(y_human) != len(y_judge) or not y_human:
        raise ValueError("y_human and y_judge must be non-empty sequences of equal length")

    lo = min(min(y_human), min(y_judge)) if min_rating is None else int(min_rating)
    hi = max(max(y_human), max(y_judge)) if max_rating is None else int(max_rating)
    k = hi - lo + 1
    if k < 2:
        return 1.0 if list(y_human) == list(y_judge) else 0.0

    n = len(y_human)
    obs = [[0.0] * k for _ in range(k)]
    hist_h = [0.0] * k
    hist_j = [0.0] * k

    for h_raw, j_raw in zip(y_human, y_judge, strict=True):
        h_idx = max(0, min(k - 1, int(h_raw) - lo))
        j_idx = max(0, min(k - 1, int(j_raw) - lo))
        obs[h_idx][j_idx] += 1.0
        hist_h[h_idx] += 1.0
        hist_j[j_idx] += 1.0

    denom_span = float(k - 1)
    weighted_obs = 0.0
    weighted_exp = 0.0
    for i in range(k):
        for j in range(k):
            weight = abs(i - j) / denom_span
            weighted_obs += weight * (obs[i][j] / n)
            weighted_exp += weight * ((hist_h[i] * hist_j[j]) / (n * n))

    if weighted_exp <= 1e-12:
        return 1.0 if weighted_obs <= 1e-12 else 0.0
    return 1.0 - (weighted_obs / weighted_exp)


def _perturb_numeric_value(text: str) -> str:
    """Shift the first numeric literal in ``text`` to synthesize a value perturbation fault."""

    def _bump(match: re.Match[str]) -> str:
        raw = match.group(0)
        if "." in raw:
            return f"{float(raw) * 1.45 + 1.0:.2f}"
        return str(int(raw) + max(7, int(raw) // 3))

    return re.sub(r"\b\d+(?:\.\d+)?\b", _bump, text, count=1)


def _substitute_entity(text: str, old_entity: str, new_entity: str) -> str:
    if old_entity and old_entity in text:
        return text.replace(old_entity, new_entity, 1)
    return f"{new_entity} {text}"


def build_default_seeded_fault_suite() -> list[SeededFaultCase]:
    """Generate deterministic EverydayBench-style seeded grounding fault & control cases."""
    base_url = "https://docs.bank.internal/pix/installments-v2"
    same_site_irrelevant = "https://docs.bank.internal/careers/overview"
    cross_domain_url = "https://weather.example.org/sao-paulo-forecast"

    base_doc = SourceDocument(
        url=base_url,
        title="Pix Installments Policy v2",
        content=(
            "PixFlow Enterprise supports 12 monthly installments at 1.99% interest rate "
            "with Bacen Open Finance consent revocation and LGPD Art 18 compliance."
        ),
    )
    same_site_doc = SourceDocument(
        url=same_site_irrelevant,
        title="Engineering Careers Overview",
        content="Join our platform engineering teams in Sao Paulo with hybrid work benefits.",
    )
    cross_doc = SourceDocument(
        url=cross_domain_url,
        title="Weather Forecast",
        content="Afternoon showers expected across downtown Sao Paulo at 24 degrees Celsius.",
    )
    sources = {
        base_url: base_doc,
        same_site_irrelevant: same_site_doc,
        cross_domain_url: cross_doc,
    }
    clean_claim = (
        "PixFlow Enterprise supports 12 monthly installments at 1.99% interest rate "
        "with Bacen Open Finance consent revocation."
    )

    return [
        SeededFaultCase(
            case_id="sf_cross_domain",
            fault_class="cross_domain_citation_swap",
            claim=ClaimWithCitation("c_cross", clean_claim, cross_domain_url),
            sources_by_url=sources,
        ),
        SeededFaultCase(
            case_id="sf_same_site",
            fault_class="same_site_citation_swap",
            claim=ClaimWithCitation("c_same", clean_claim, same_site_irrelevant),
            sources_by_url=sources,
        ),
        SeededFaultCase(
            case_id="sf_value_perturb",
            fault_class="value_perturbation",
            claim=ClaimWithCitation("c_val", _perturb_numeric_value(clean_claim), base_url),
            sources_by_url=sources,
        ),
        SeededFaultCase(
            case_id="sf_entity_swap",
            fault_class="entity_substitution",
            claim=ClaimWithCitation(
                "c_ent",
                _substitute_entity(
                    "PixFlow Enterprise offers 12 monthly installments under LGPD.",
                    "PixFlow Enterprise",
                    "NovaPay Legacy",
                ),
                base_url,
            ),
            sources_by_url=sources,
        ),
        SeededFaultCase(
            case_id="sf_control_clean",
            fault_class="control_unmodified",
            claim=ClaimWithCitation("c_ctrl", clean_claim, base_url),
            sources_by_url=sources,
        ),
    ]


def run_seeded_fault_validation(
    cases: Sequence[SeededFaultCase] | None = None,
    *,
    verifier: SourceGroundingVerifier | None = None,
    min_detection_rate: float = 0.85,
    max_control_fp_rate: float = 0.15,
) -> SeededFaultReport:
    """Validate a grounding verifier against 4 seeded-fault classes + clean control (Table 6)."""
    active_verifier = verifier or SourceGroundingVerifier()
    suite = list(cases) if cases is not None else build_default_seeded_fault_suite()

    fault_total = 0
    fault_detected = 0
    ctrl_total = 0
    ctrl_fp = 0
    per_class: dict[str, dict[str, Any]] = {}

    for case in suite:
        rec = active_verifier.verify_claim(case.claim, case.sources_by_url)
        flagged = rec.verdict in {"partial_match", "not_matched"}
        bucket = per_class.setdefault(
            case.fault_class,
            {"total": 0, "flagged": 0, "rate": 0.0},
        )
        bucket["total"] += 1
        if flagged:
            bucket["flagged"] += 1

        if case.fault_class == "control_unmodified":
            ctrl_total += 1
            if flagged:
                ctrl_fp += 1
        else:
            fault_total += 1
            if flagged:
                fault_detected += 1

    for bucket in per_class.values():
        bucket["rate"] = round(bucket["flagged"] / max(1, bucket["total"]), 4)

    det_rate = fault_detected / max(1, fault_total)
    fp_rate = ctrl_fp / max(1, ctrl_total) if ctrl_total > 0 else 0.0
    passed = det_rate >= min_detection_rate and fp_rate <= max_control_fp_rate

    return SeededFaultReport(
        total_seeded_failures=fault_total,
        detected_seeded_failures=fault_detected,
        overall_detection_rate=det_rate,
        control_total=ctrl_total,
        control_false_positives=ctrl_fp,
        control_false_positive_rate=fp_rate,
        per_class=per_class,
        min_detection_rate=min_detection_rate,
        max_control_fp_rate=max_control_fp_rate,
        passed=passed,
    )


async def measure_repetition_stability(
    score_fn: Callable[[Any], Awaitable[float] | float],
    traces: Mapping[str, Any],
    *,
    reruns: int = 5,
    max_allowed_sd: float = 0.02,
) -> RepetitionStabilityReport:
    """Measure within-trace SD across ``reruns`` repeated scorings (EverydayBench Table 2)."""
    if not traces or reruns < 2:
        raise ValueError("traces must be non-empty and reruns must be >= 2")

    all_scores: list[float] = []
    per_trace_sd: dict[str, float] = {}

    for trace_id, trace_payload in traces.items():
        run_scores: list[float] = []
        for _ in range(reruns):
            out = score_fn(trace_payload)
            val = float(await out if inspect.isawaitable(out) else out)
            run_scores.append(val)
            all_scores.append(val)
        per_trace_sd[trace_id] = statistics.stdev(run_scores)

    mean_sd = sum(per_trace_sd.values()) / len(per_trace_sd)
    mean_reward = sum(all_scores) / len(all_scores)

    return RepetitionStabilityReport(
        trace_count=len(traces),
        reruns_per_trace=reruns,
        mean_reward=mean_reward,
        mean_within_trace_sd=mean_sd,
        max_allowed_sd=max_allowed_sd,
        passed=mean_sd <= max_allowed_sd,
        per_trace_sd=per_trace_sd,
    )


async def calibrate_judge(
    judge: Judge,
    samples: Sequence[CalibrationSample],
    *,
    kappa_threshold: float = 0.80,
) -> CalibrationReport:
    """Evaluate a ``Judge`` against human-annotated ground truth samples."""
    if not samples:
        raise ValueError("samples must not be empty")

    human_labels: list[bool] = []
    judge_labels: list[bool] = []
    abs_errors: list[float] = []
    details: list[dict[str, Any]] = []

    for sample in samples:
        res = await judge.evaluate(sample.artifact, sample.context)
        human_labels.append(bool(sample.human_passed))
        judge_labels.append(bool(res.passed))
        err = abs(float(sample.human_score) - float(res.score))
        abs_errors.append(err)
        details.append(
            {
                "sample_id": sample.sample_id,
                "human_passed": sample.human_passed,
                "judge_passed": res.passed,
                "human_score": sample.human_score,
                "judge_score": res.score,
                "abs_error": round(err, 4),
            }
        )

    kappa = compute_cohens_kappa(human_labels, judge_labels)
    agreement = sum(
        1 for h, j in zip(human_labels, judge_labels, strict=True) if h == j
    ) / len(samples)
    mae = sum(abs_errors) / len(samples)

    return CalibrationReport(
        judge_name=judge.name,
        sample_count=len(samples),
        cohens_kappa=kappa,
        exact_agreement=agreement,
        mae=mae,
        kappa_threshold=kappa_threshold,
        passed_calibration=kappa >= kappa_threshold,
        per_sample=details,
    )


async def measure_positional_bias(
    pairwise_judge: PairwiseJudgeFn,
    pairs: Sequence[PairwiseComparisonSample],
    *,
    max_bias_rate: float = 0.10,
) -> PositionalBiasReport:
    """
    Detect positional bias by evaluating ``(A, B)`` and swapped ``(B, A)``.

    A position-invariant judge returning ``"A"`` on ``(option_a, option_b)``
    MUST return ``"B"`` on ``(option_b, option_a)`` (and ``"TIE"`` -> ``"TIE"``).
    """
    if not pairs:
        raise ValueError("pairs must not be empty")

    async def _invoke(first: str, second: str) -> str:
        out = pairwise_judge(first, second)
        resolved = await out if inspect.isawaitable(out) else out
        return str(resolved).strip().upper()

    inconsistent = 0
    details: list[dict[str, Any]] = []
    expected_swap = {"A": "B", "B": "A", "TIE": "TIE"}

    for pair in pairs:
        forward = await _invoke(pair.option_a, pair.option_b)
        swapped = await _invoke(pair.option_b, pair.option_a)
        consistent = expected_swap.get(forward) == swapped
        if not consistent:
            inconsistent += 1
        details.append(
            {
                "pair_id": pair.pair_id,
                "forward_verdict": forward,
                "swapped_verdict": swapped,
                "consistent": consistent,
            }
        )

    bias_rate = inconsistent / len(pairs)
    return PositionalBiasReport(
        total_pairs=len(pairs),
        inconsistent_pairs=inconsistent,
        positional_bias_rate=bias_rate,
        max_allowed_bias_rate=max_bias_rate,
        passed=bias_rate <= max_bias_rate,
        details=details,
    )


__all__ = [
    "CalibrationReport",
    "CalibrationSample",
    "PairwiseComparisonSample",
    "PairwiseJudgeFn",
    "PositionalBiasReport",
    "RepetitionStabilityReport",
    "SeededFaultCase",
    "SeededFaultClass",
    "SeededFaultReport",
    "build_default_seeded_fault_suite",
    "calibrate_judge",
    "compute_cohens_kappa",
    "compute_linearly_weighted_kappa",
    "measure_positional_bias",
    "measure_repetition_stability",
    "run_seeded_fault_validation",
]
