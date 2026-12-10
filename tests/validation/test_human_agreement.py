"""Calibration checks against the 50 synthetic rubric-reference trajectories (W4-01).

NOTE: ``tests/fixtures/golden_datasets/discovery_agent_trajectories.jsonl`` carries
``label_source = "synthetic_rubric_reference"``. Replace those ratings with blind scores
from 3 real human domain experts (``label_source = "human_expert_panel"``) to complete
live human calibration (AR-1.1 / AC-11 / AC-12).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from product_value_system.evaluation.judge_calibration import compute_cohens_kappa
from product_value_system.evaluation.judges import ReasoningQualityJudge
from product_value_system.evaluation.trajectory import Trajectory
from product_value_system.evaluation.trajectory_evaluator import (
    TrajectoryEvaluator,
    compute_agreement_metrics,
)

pytestmark = [pytest.mark.eval]

REPO_ROOT = Path(__file__).resolve().parents[2]
DATASET_PATH = (
    REPO_ROOT / "tests" / "fixtures" / "golden_datasets" / "discovery_agent_trajectories.jsonl"
)
CONFIG_PATH = REPO_ROOT / "config" / "trajectory_evaluation.yaml"


def _load_records() -> list[dict]:
    return [
        json.loads(line)
        for line in DATASET_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


@pytest.mark.asyncio
async def test_reasoning_quality_agreement_on_50_reference_trajectories() -> None:
    records = _load_records()
    assert len(records) == 50
    assert all(r["label_source"] == "synthetic_rubric_reference" for r in records)

    judge = ReasoningQualityJudge()
    ref_binary: list[bool] = []
    pred_binary: list[bool] = []
    for item in records:
        traj = Trajectory.from_dict(item["trajectory"])
        result = await judge.judge(traj)
        ref_binary.append(float(item["reference_rating"]["reasoning_quality"]) >= 3.5)
        pred_binary.append(result.score >= 3.5)

    metrics = compute_agreement_metrics(ref_binary, pred_binary)
    assert metrics["agreement_rate"] >= 0.85, f"Agreement too low: {metrics}"
    assert metrics["cohens_kappa"] >= 0.75, f"Kappa too low: {metrics}"


@pytest.mark.asyncio
async def test_overall_evaluator_agreement_on_50_reference_trajectories() -> None:
    records = _load_records()
    evaluator = TrajectoryEvaluator.from_config(CONFIG_PATH)
    ref_labels = [bool(r["expected_good"]) for r in records]
    evaluations = await evaluator.evaluate_batch([r["trajectory"] for r in records])
    pred_labels = [ev.passed for ev in evaluations]

    metrics = compute_agreement_metrics(ref_labels, pred_labels)
    assert metrics["agreement_rate"] >= 0.85, f"Overall agreement too low: {metrics}"


def test_reference_annotator_inter_rater_reliability() -> None:
    records = _load_records()
    r1 = [bool(r["annotator_ratings"]["rater_1"]["passed"]) for r in records]
    r2 = [bool(r["annotator_ratings"]["rater_2"]["passed"]) for r in records]
    r3 = [bool(r["annotator_ratings"]["rater_3"]["passed"]) for r in records]
    for pair_kappa in (
        compute_cohens_kappa(r1, r2),
        compute_cohens_kappa(r1, r3),
        compute_cohens_kappa(r2, r3),
    ):
        assert pair_kappa >= 0.75, f"Pairwise Cohen's kappa too low: {pair_kappa:.3f}"
