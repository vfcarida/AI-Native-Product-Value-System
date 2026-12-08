"""SecretBench benchmark precision/recall evaluation suite (W1-02)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from product_value_system.security.hybrid_secret_detector import HybridSecretDetector

FIXTURE_PATH = Path(__file__).resolve().parent.parent / "fixtures" / "secretbench_sample.jsonl"


def _overlaps_span(span1: tuple[int, int], span2: tuple[int, int]) -> bool:
    return not (span1[1] <= span2[0] or span2[1] <= span1[0])


def _load_secretbench_samples() -> list[dict[str, Any]]:
    assert FIXTURE_PATH.is_file(), f"Missing fixture: {FIXTURE_PATH}"
    return [
        json.loads(line)
        for line in FIXTURE_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


@pytest.fixture(scope="module")
def secretbench_samples() -> list[dict[str, Any]]:
    return _load_secretbench_samples()


@pytest.fixture(scope="module")
def detector() -> HybridSecretDetector:
    return HybridSecretDetector(confidence_threshold=0.7, enable_ml=True, cache_results=False)


def _evaluate_dataset(
    detector: HybridSecretDetector,
    samples: list[dict[str, Any]],
) -> tuple[float, float, float, int, int, int]:
    tp = fp = fn = 0
    for sample in samples:
        text = str(sample["text"])
        expected_spans = [(int(s["start"]), int(s["end"])) for s in sample["secrets"]]
        detected_spans = [(f.start, f.end) for f in detector.detect(text)]

        for detected in detected_spans:
            if any(_overlaps_span(detected, exp) for exp in expected_spans):
                tp += 1
            else:
                fp += 1

        for exp in expected_spans:
            if not any(_overlaps_span(exp, det) for det in detected_spans):
                fn += 1

    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    return precision, recall, f1, tp, fp, fn


@pytest.mark.security
def test_secretbench_fixture_integrity(secretbench_samples: list[dict[str, Any]]) -> None:
    """SecretBench JSONL contains >= 100 labeled positive samples plus benign controls."""
    assert len(secretbench_samples) >= 130
    ids = [str(s["id"]) for s in secretbench_samples]
    assert len(ids) == len(set(ids)), "Duplicate sample IDs in secretbench_sample.jsonl"
    positives = [s for s in secretbench_samples if s["secrets"]]
    negatives = [s for s in secretbench_samples if not s["secrets"]]
    assert len(positives) >= 100
    assert len(negatives) >= 30
    for sample in positives:
        text = str(sample["text"])
        for span in sample["secrets"]:
            assert 0 <= int(span["start"]) < int(span["end"]) <= len(text)


@pytest.mark.security
def test_secretbench_precision_recall(
    detector: HybridSecretDetector,
    secretbench_samples: list[dict[str, Any]],
) -> None:
    """Validate >= 95% precision, >= 90% recall, and >= 92% F1 on SecretBench sample."""
    precision, recall, f1, tp, fp, fn = _evaluate_dataset(detector, secretbench_samples)
    print(
        "\nSecretBench Evaluation:\n"
        f"  Precision: {precision:.2%}\n"
        f"  Recall:    {recall:.2%}\n"
        f"  F1 Score:  {f1:.2%}\n"
        f"  TP: {tp}, FP: {fp}, FN: {fn}"
    )
    assert precision >= 0.95, f"Precision {precision:.2%} below 95% threshold (FP={fp})"
    assert recall >= 0.90, f"Recall {recall:.2%} below 90% threshold (FN={fn})"
    assert f1 >= 0.92, f"F1 Score {f1:.2%} below 92% threshold"


@pytest.mark.security
@pytest.mark.regression
class TestSecretDetectionRegression:
    """Regression suite locking W1-02 SecretBench v1 baseline metrics."""

    def test_baseline_secretbench_v1(
        self,
        detector: HybridSecretDetector,
        secretbench_samples: list[dict[str, Any]],
    ) -> None:
        precision, recall, f1, _, _, _ = _evaluate_dataset(detector, secretbench_samples)
        assert precision >= 0.95
        assert recall >= 0.90
        assert f1 >= 0.92
