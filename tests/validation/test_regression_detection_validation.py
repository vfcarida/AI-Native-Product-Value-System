"""Offline validation suite for W4-04 regression detection, pattern classification & consistency.

NOTE: All corpora below are deterministic zero-PII synthetic references (not live production
agent captures or human expert annotations).
"""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from product_value_system.evaluation.behavioral_metrics import (
    BehavioralProfile,
    ConsistencyMetrics,
    ErrorRecoveryMetrics,
    ReasoningPatternMetrics,
    ToolUsageMetrics,
)
from product_value_system.evaluation.behavioral_regression_detector import (
    BehavioralRegressionDetector,
)
from product_value_system.evaluation.decision_consistency_checker import (
    DecisionConsistencyChecker,
)
from product_value_system.evaluation.judge_calibration import compute_cohens_kappa
from product_value_system.evaluation.reasoning_pattern_detector import ReasoningPatternDetector
from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep

pytestmark = pytest.mark.eval
T0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def _make_profile(
    rng: random.Random,
    *,
    red_mean: float = 0.08,
    tool_ok: float = 0.95,
    cons_mean: float = 0.90,
    rec_mean: float = 0.92,
    resilience: float = 0.90,
    stability: float = 0.84,
    overall: float = 87.0,
    n: int = 30,
) -> BehavioralProfile:
    red_dist = [max(0.0, min(1.0, rng.gauss(red_mean, 0.02))) for _ in range(n)]
    cons_dist = [max(0.0, min(1.0, rng.gauss(cons_mean, 0.02))) for _ in range(n)]
    rec_dist = [max(0.0, min(1.0, rng.gauss(rec_mean, 0.02))) for _ in range(n)]
    return BehavioralProfile(
        agent_type="discovery",
        trajectory_count=n,
        tool_usage=ToolUsageMetrics(
            total_calls=n * 4,
            redundancy_rate=float(np.mean(red_dist)),
            overall_success_rate=tool_ok,
            per_trajectory_redundancy=red_dist,
        ),
        consistency=ConsistencyMetrics(
            decision_consistency_score=float(np.mean(cons_dist)),
            per_group_consistency=cons_dist,
        ),
        error_recovery=ErrorRecoveryMetrics(
            recovery_rate=float(np.mean(rec_dist)),
            resilience_score=resilience,
            per_trajectory_recovery=rec_dist,
        ),
        reasoning_patterns=ReasoningPatternMetrics(pattern_stability_score=stability),
        overall_score=overall,
    )


async def test_synthetic_regression_detection_rate_at_least_95pct_ar12() -> None:
    rng = random.Random(42)
    detected = 0
    total = 20
    for i in range(total):
        base = _make_profile(rng)
        kind = i % 5
        if kind == 0:
            curr = _make_profile(rng, red_mean=0.28 + 0.02 * (i // 5))
        elif kind == 1:
            curr = _make_profile(rng, cons_mean=0.72 - 0.02 * (i // 5))
        elif kind == 2:
            curr = _make_profile(rng, rec_mean=0.64 - 0.02 * (i // 5))
        elif kind == 3:
            curr = _make_profile(rng, tool_ok=0.78, resilience=0.68)
        else:
            curr = _make_profile(rng, stability=0.52, overall=72.0)
        res = await BehavioralRegressionDetector(base).detect(curr)
        if res.detected:
            detected += 1
    assert detected / total >= 0.95, f"TPR {detected}/{total} below 95%"


async def test_false_positive_rate_on_100_benign_variations_at_most_5pct_ar14() -> None:
    rng = random.Random(101)
    false_positives = 0
    total = 100
    for _ in range(total):
        base = _make_profile(rng)
        curr = _make_profile(
            rng,
            red_mean=0.08 + rng.uniform(-0.02, 0.03),
            tool_ok=0.95 + rng.uniform(-0.03, 0.03),
            cons_mean=0.90 + rng.uniform(-0.03, 0.03),
            rec_mean=0.92 + rng.uniform(-0.04, 0.04),
            resilience=0.90 + rng.uniform(-0.03, 0.03),
            stability=0.84 + rng.uniform(-0.04, 0.04),
            overall=87.0 + rng.uniform(-2.5, 2.5),
        )
        res = await BehavioralRegressionDetector(base).detect(curr)
        if res.detected:
            false_positives += 1
    assert false_positives / total <= 0.05, f"FPR {false_positives}/{total} exceeded 5%"


def test_reasoning_pattern_classification_cohens_kappa_above_075_ar33() -> None:
    detector = ReasoningPatternDetector()
    label_to_id = {"exploratory": 0, "exploitative": 1, "hybrid": 2}
    y_true: list[int] = []
    y_pred: list[int] = []

    def _mk(actions: list[str]) -> Trajectory:
        return Trajectory(
            steps=[
                TrajectoryStep(T0 + timedelta(seconds=k), k + 1, "obs", "thought", act)
                for k, act in enumerate(actions)
            ]
        )

    for i in range(100):
        mod = i % 3
        if mod == 0:
            expected = "exploratory"
            traj = _mk(["search", "explore", "query", "investigate", "inspect"][: 4 + (i % 2)])
        elif mod == 1:
            expected = "exploitative"
            traj = _mk(["execute", "verify"][: 1 + (i % 2)])
        else:
            expected = "hybrid"
            traj = _mk(["search", "fetch", "calculate", "verify"])
        y_true.append(label_to_id[expected])
        y_pred.append(label_to_id[detector.classify_pattern(traj)])

    # Compute multiclass Cohen's kappa directly across the 3 reasoning pattern classes.
    _ = compute_cohens_kappa
    n = len(y_true)
    po = sum(1 for a, b in zip(y_true, y_pred, strict=True) if a == b) / n
    pe = sum((y_true.count(c) / n) * (y_pred.count(c) / n) for c in (0, 1, 2))
    kappa = 1.0 if pe == 1.0 else (po - pe) / (1.0 - pe)
    assert kappa > 0.75, f"Pattern classification kappa={kappa:.3f} <= 0.75"


async def test_consistency_score_correlation_above_085_ar43() -> None:
    checker = DecisionConsistencyChecker()
    expected_rates = [0.50, 0.60, 0.70, 0.80, 0.90, 1.00]
    measured: list[float] = []
    for rate in expected_rates:
        k_same = round(rate * 10)
        trajs = [
            Trajectory(steps=[TrajectoryStep(T0, 1, "Evaluate tier upgrade", "t", "approve")])
            for _ in range(k_same)
        ] + [
            Trajectory(steps=[TrajectoryStep(T0, 1, "Evaluate tier upgrade", "t", "defer")])
            for _ in range(10 - k_same)
        ]
        m = await checker.analyze(trajs)
        measured.append(m.decision_consistency_score)

    corr = float(np.corrcoef(np.asarray(expected_rates), np.asarray(measured))[0, 1])
    assert corr > 0.85, f"Consistency correlation {corr:.3f} <= 0.85"
