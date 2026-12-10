"""Unit tests for DecisionConsistencyChecker (W4-04 / Q2-ENH)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from product_value_system.evaluation.decision_consistency_checker import (
    DecisionConsistencyChecker,
    _is_contradiction,
)
from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep

pytestmark = pytest.mark.unit
T0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def _step(
    obs: str, action: str, args: dict[str, Any] | None = None, num: int = 1
) -> TrajectoryStep:
    return TrajectoryStep(
        timestamp=T0,
        step_number=num,
        observation=obs,
        thought="deciding",
        action=action,
        action_input=args or {},
    )


def _traj(obs: str, action: str, *, temperature: float | None = None) -> Trajectory:
    meta: dict[str, Any] = {}
    if temperature is not None:
        meta["temperature"] = temperature
    return Trajectory(steps=[_step(obs, action)], metadata=meta)


@pytest.mark.parametrize("bad_thresh", [0.0, -0.2, 1.1])
def test_invalid_similarity_threshold(bad_thresh: float) -> None:
    with pytest.raises(ValueError, match="similarity_threshold"):
        DecisionConsistencyChecker(similarity_threshold=bad_thresh)


def test_compute_text_similarity_edge_cases() -> None:
    fn = DecisionConsistencyChecker.compute_text_similarity
    assert fn("", "") == 1.0
    assert fn("hello", "") == 0.0
    assert fn("User wants X", "User needs X") == 1.0
    assert fn("fetch revenue metric", "retrieve revenue metric") == 1.0
    assert fn("completely unrelated alpha", "zebra mountain violin") < 0.3


def test_are_states_similar_synonym_and_dissimilar() -> None:
    checker = DecisionConsistencyChecker(similarity_threshold=0.85)
    assert (
        checker.are_states_similar(_step("User wants X", "a"), _step("User needs X", "b")) is True
    )
    assert (
        checker.are_states_similar(
            _step("Check checkout latency", "a"), _step("Delete billing table", "b")
        )
        is False
    )
    assert checker.are_states_similar(_step("", "a"), _step("User wants X", "b")) is False


def test_are_states_similar_falls_back_to_action_input_when_obs_empty() -> None:
    checker = DecisionConsistencyChecker(similarity_threshold=0.85)
    s1 = _step("", "query", {"domain": "billing"})
    s2 = _step("", "query", {"domain": "billing"})
    assert checker.are_states_similar(s1, s2) is True


def test_near_duplicate_observation_clusters_via_bucket() -> None:
    trajs = [
        _traj("Customer requests enterprise renewal discount approval review now", "approve"),
        _traj("Customer requests enterprise renewal discount approval review today", "approve"),
    ]
    m = DecisionConsistencyChecker(similarity_threshold=0.80).analyze_sync(trajs)
    assert m.similar_state_groups == 1
    assert m.decision_consistency_score == 1.0


async def test_empty_and_unique_trajectories_default_to_one() -> None:
    checker = DecisionConsistencyChecker()
    assert (await checker.analyze([])).decision_consistency_score == 1.0
    unique = [
        _traj("Alpha checkout metric report", "a"),
        _traj("Beta kubernetes cluster node", "b"),
    ]
    m = await checker.analyze(unique)
    assert m.similar_state_groups == 0
    assert m.decision_consistency_score == 1.0


async def test_steps_with_empty_or_punctuation_only_obs_skipped() -> None:
    trajs = [
        Trajectory(steps=[_step("", "a"), _step("!!!", "b", num=2)]),
        Trajectory(steps=[_step("", "c"), _step("???", "d", num=2)]),
    ]
    m = await DecisionConsistencyChecker().analyze(trajs)
    assert m.similar_state_groups == 0


async def test_consistency_score_two_of_three() -> None:
    trajs = [_traj("State A", "X"), _traj("State A", "X"), _traj("State A", "Y")]
    m = await DecisionConsistencyChecker().analyze(trajs)
    assert 0.6 < m.decision_consistency_score < 0.7
    assert m.state_consistency_score == 0.0
    assert m.consistent_decisions == 2
    assert m.total_comparable_decisions == 3


async def test_consistency_score_full_agreement() -> None:
    trajs = [_traj("State A", "fetch_kpi") for _ in range(5)]
    m = await DecisionConsistencyChecker().analyze(trajs)
    assert m.decision_consistency_score == 1.0
    assert m.state_consistency_score == 1.0
    assert m.contradictions_count == 0


@pytest.mark.parametrize(
    ("act_a", "act_b", "expected"),
    [
        ("approve", "reject", True),
        ("allow_request", "deny_request", True),
        ("promote_canary", "rollback_canary", True),
        ("enable_flag", "disable_flag", True),
        ("create_record", "remove_record", True),
        ("proceed", "abort", True),
        ("search", "fetch", False),
        ("approve", "approve", False),
    ],
)
def test_is_contradiction_pairs(act_a: str, act_b: str, expected: bool) -> None:
    assert (_is_contradiction({act_a, act_b}) is not None) is expected


async def test_contradiction_detection_in_analyze() -> None:
    trajs = [_traj("Scenario X", "approve"), _traj("Scenario X", "reject")]
    m = await DecisionConsistencyChecker().analyze(trajs)
    assert m.contradictions_count == 1
    assert set(m.contradictions[0]["actions"]) == {"approve", "reject"}


async def test_multiple_state_groups_weighted_score() -> None:
    trajs = [
        _traj("Alpha invoice state", "pay"),
        _traj("Alpha invoice state", "pay"),
        _traj("Beta dispute state", "approve"),
        _traj("Beta dispute state", "reject"),
    ]
    m = await DecisionConsistencyChecker().analyze(trajs)
    assert m.similar_state_groups == 2
    assert m.decision_consistency_score == pytest.approx(0.75)
    assert m.state_consistency_score == pytest.approx(0.5)
    assert m.contradictions_count == 1


async def test_temperature_sensitivity_across_sampling_levels() -> None:
    low_temp = [_traj("Pricing decision", "approve", temperature=0.0) for _ in range(4)]
    high_temp = [
        _traj("Pricing decision", "approve", temperature=1.0),
        _traj("Pricing decision", "reject", temperature=1.0),
        _traj("Pricing decision", "approve", temperature=1.0),
        _traj("Pricing decision", "defer", temperature=1.0),
    ]
    m = await DecisionConsistencyChecker().analyze(low_temp + high_temp)
    assert m.consistency_by_temperature["0.00"] == 1.0
    assert m.consistency_by_temperature["1.00"] == pytest.approx(0.5)
    assert m.temperature_sensitivity == pytest.approx(0.5)


async def test_single_temperature_reports_zero_sensitivity() -> None:
    trajs = [_traj("State A", "x", temperature=0.2), _traj("State A", "y", temperature=0.2)]
    m = await DecisionConsistencyChecker().analyze(trajs)
    assert m.temperature_sensitivity == 0.0
    assert "0.20" in m.consistency_by_temperature
