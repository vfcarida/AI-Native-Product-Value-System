"""Husain-Shankar Binary Pass/Fail Rubric Judges & Calibration Metrics (Wave 24 / v7.0.0).

Replaces noisy 1-5 Likert scales with deterministic binary Pass/Fail criteria
and explicit judge calibration against labeled ground truth (TPR, TNR, accuracy,
and Cohen's kappa), strictly distinguishing real human labels from synthetic ones.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

LabelSource = Literal["human", "synthetic"]


@dataclass(frozen=True)
class BinaryCriterion:
    """Single Pass/Fail evaluation criterion with an executable deterministic predicate."""

    criterion_id: str
    description: str
    check: Callable[[Any], bool]
    critical: bool = True


@dataclass(frozen=True)
class BinaryRubric:
    """Collection of binary Pass/Fail criteria defining a strict acceptance bar."""

    rubric_id: str
    criteria: tuple[BinaryCriterion, ...]


@dataclass(frozen=True)
class BinaryJudgeVerdict:
    """Binary Pass/Fail outcome of evaluating an artifact against a :class:`BinaryRubric`."""

    rubric_id: str
    passed: bool
    passed_criteria: tuple[str, ...]
    failed_criteria: tuple[str, ...]
    critiques: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize verdict to a JSON-safe dictionary."""
        return {
            "rubric_id": self.rubric_id,
            "passed": self.passed,
            "passed_criteria": list(self.passed_criteria),
            "failed_criteria": list(self.failed_criteria),
            "critiques": dict(self.critiques),
        }


@dataclass(frozen=True)
class JudgeCalibrationReport:
    """Calibration metrics comparing judge binary verdicts against labeled ground truth."""

    total_samples: int
    tp: int
    tn: int
    fp: int
    fn: int
    tpr: float
    tnr: float
    accuracy: float
    cohen_kappa: float
    label_source: LabelSource
    min_tpr: float
    min_tnr: float
    calibrated: bool

    def to_dict(self) -> dict[str, Any]:
        """Serialize calibration report to a JSON-safe dictionary."""
        return {
            "total_samples": self.total_samples,
            "tp": self.tp,
            "tn": self.tn,
            "fp": self.fp,
            "fn": self.fn,
            "tpr": round(self.tpr, 4),
            "tnr": round(self.tnr, 4),
            "accuracy": round(self.accuracy, 4),
            "cohen_kappa": round(self.cohen_kappa, 4),
            "label_source": self.label_source,
            "min_tpr": self.min_tpr,
            "min_tnr": self.min_tnr,
            "calibrated": self.calibrated,
        }


def evaluate_binary_rubric(rubric: BinaryRubric, artifact: Any) -> BinaryJudgeVerdict:
    """Evaluate ``artifact`` against every criterion in ``rubric`` using strict Pass/Fail."""
    passed_ids: list[str] = []
    failed_ids: list[str] = []
    critiques: dict[str, str] = {}
    critical_failed = False

    for criterion in rubric.criteria:
        try:
            ok = bool(criterion.check(artifact))
        except Exception as exc:
            ok = False
            critiques[criterion.criterion_id] = (
                f"Criterion check raised {type(exc).__name__}: {exc}"
            )
        if ok:
            passed_ids.append(criterion.criterion_id)
        else:
            failed_ids.append(criterion.criterion_id)
            critiques.setdefault(criterion.criterion_id, f"Failed: {criterion.description}")
            if criterion.critical:
                critical_failed = True

    return BinaryJudgeVerdict(
        rubric_id=rubric.rubric_id,
        passed=not critical_failed and not failed_ids,
        passed_criteria=tuple(passed_ids),
        failed_criteria=tuple(failed_ids),
        critiques=critiques,
    )


def _confusion_counts(
    predictions: Sequence[bool], ground_truth: Sequence[bool]
) -> tuple[int, int, int, int]:
    """Count (tp, tn, fp, fn) across paired binary predictions and ground truth."""
    tp = tn = fp = fn = 0
    for pred, truth in zip(predictions, ground_truth, strict=True):
        p_b, t_b = bool(pred), bool(truth)
        if p_b and t_b:
            tp += 1
        elif not p_b and not t_b:
            tn += 1
        elif p_b:
            fp += 1
        else:
            fn += 1
    return tp, tn, fp, fn


def compute_judge_calibration(
    predictions: Sequence[bool],
    ground_truth: Sequence[bool],
    *,
    label_source: LabelSource = "human",
    min_tpr: float = 0.90,
    min_tnr: float = 0.90,
    min_kappa: float = 0.70,
) -> JudgeCalibrationReport:
    """Compute TPR, TNR, accuracy, and Cohen's kappa for a binary LLM/rubric judge.

    Calibration passes ONLY when ``label_source == "human"``, ``tpr >= min_tpr``,
    ``tnr >= min_tnr``, and ``cohen_kappa >= min_kappa`` so synthetic self-checks
    are never mistaken for human-validated judges.
    """
    if len(predictions) != len(ground_truth):
        raise ValueError("predictions and ground_truth must have identical length")
    if not predictions:
        raise ValueError("Calibration requires at least one labeled sample")
    if label_source not in ("human", "synthetic"):
        raise ValueError(f"Unsupported label_source: {label_source!r}")

    tp, tn, fp, fn = _confusion_counts(predictions, ground_truth)
    total = len(predictions)
    positives, negatives = tp + fn, tn + fp
    tpr = (tp / positives) if positives > 0 else 0.0
    tnr = (tn / negatives) if negatives > 0 else 0.0
    po = (tp + tn) / total
    pe = (((tp + fp) / total) * ((tp + fn) / total)) + (((tn + fn) / total) * ((tn + fp) / total))
    kappa = 1.0 if abs(1.0 - pe) < 1e-12 else (po - pe) / (1.0 - pe)

    calibrated = all(
        (
            label_source == "human",
            positives > 0,
            negatives > 0,
            tpr >= min_tpr,
            tnr >= min_tnr,
            kappa >= min_kappa,
        )
    )
    return JudgeCalibrationReport(
        total_samples=total,
        tp=tp,
        tn=tn,
        fp=fp,
        fn=fn,
        tpr=tpr,
        tnr=tnr,
        accuracy=po,
        cohen_kappa=kappa,
        label_source=label_source,
        min_tpr=min_tpr,
        min_tnr=min_tnr,
        calibrated=calibrated,
    )


__all__ = [
    "BinaryCriterion",
    "BinaryJudgeVerdict",
    "BinaryRubric",
    "JudgeCalibrationReport",
    "LabelSource",
    "compute_judge_calibration",
    "evaluate_binary_rubric",
]
