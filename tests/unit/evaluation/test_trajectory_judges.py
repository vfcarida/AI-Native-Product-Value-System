"""Unit tests for all four W4-01 trajectory rubric judges (80+ test cases)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from product_value_system.evaluation.judges import (
    CoherenceJudge,
    EfficiencyJudge,
    ErrorRecoveryJudge,
    JudgeResult,
    ReasoningQualityJudge,
)
from product_value_system.evaluation.judges.reasoning_quality_judge import CIRCULAR_PHRASES
from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep

pytestmark = [pytest.mark.unit]

BASE = datetime(2026, 12, 10, 12, 0, 0, tzinfo=UTC)


def _step(
    num: int,
    *,
    observation: str = "User asked to analyze checkout scalability requirements.",
    thought: str = (
        "Based on the checkout scalability requirement, first I will analyze architecture metrics."
    ),
    action: str = "analyze_architecture",
    action_input: dict[str, object] | None = None,
    result: object = "metrics loaded",
    error: str | None = None,
) -> TrajectoryStep:
    return TrajectoryStep(
        timestamp=BASE + timedelta(seconds=num),
        step_number=num,
        observation=observation,
        thought=thought,
        action=action,
        action_input=dict(action_input) if action_input is not None else {"step": num},
        result=result,
        duration_ms=50.0,
        error=error,
    )


def _traj(
    steps: list[TrajectoryStep],
    *,
    task: str = "Analyze checkout scalability requirements and recommend improvements",
    success: bool = True,
    expected_min_steps: int | None = None,
) -> Trajectory:
    meta: dict[str, object] = {"task": task, "agent_type": "discovery", "success": success}
    if expected_min_steps is not None:
        meta["expected_min_steps"] = expected_min_steps
    return Trajectory(steps=steps, metadata=meta)


# ---------------------------------------------------------------------------
# ReasoningQualityJudge (21 test cases)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_reasoning_judge_clear_thought_scores_high() -> None:
    judge = ReasoningQualityJudge()
    assert judge.name() == "reasoning_quality"
    traj = _traj([_step(1)])
    res = await judge.judge(traj)
    assert res.score >= 4.0
    assert "clear" in res.explanation.lower()
    assert len(res.evidence) >= 1


@pytest.mark.asyncio
async def test_reasoning_judge_empty_trajectory() -> None:
    res = await ReasoningQualityJudge().judge(_traj([]))
    assert res.score == 1.0
    assert res.issues


@pytest.mark.asyncio
@pytest.mark.parametrize("vague", ["", "ok", "hmm", "idk", "try", "next", "do it", "..."])
async def test_reasoning_judge_penalizes_vague_thoughts(vague: str) -> None:
    res = await ReasoningQualityJudge().judge(_traj([_step(1, thought=vague)]))
    assert res.score < 3.0
    assert res.issues


@pytest.mark.asyncio
@pytest.mark.parametrize("phrase", CIRCULAR_PHRASES[:6])
async def test_reasoning_judge_detects_circular_phrases(phrase: str) -> None:
    thought = f"I will repeat checkout scaling analysis {phrase} right now."
    res = await ReasoningQualityJudge().judge(_traj([_step(1, thought=thought)]))
    assert res.metadata["circular_hits"] >= 1
    assert any("circular" in issue.lower() for issue in res.issues)


@pytest.mark.asyncio
async def test_reasoning_judge_detects_repeated_near_identical_thoughts() -> None:
    repeated = (
        "Based on checkout scalability architecture logs I should check latency bottleneck nodes."
    )
    traj = _traj(
        [_step(1, thought=repeated), _step(2, thought=repeated), _step(3, thought=repeated)]
    )
    res = await ReasoningQualityJudge().judge(traj)
    assert res.metadata["circular_hits"] >= 2
    assert res.score < 3.0


@pytest.mark.asyncio
async def test_reasoning_judge_detects_non_sequitur() -> None:
    traj = _traj(
        [
            _step(
                1,
                observation="Database connection pool exhausted with ninety pending SQL queries.",
                thought="Purple flamingos prefer warm coastal lagoons during autumn equinox.",
                action="unrelated_step",
            )
        ],
        task="Resolve database connection pool exhaustion",
    )
    res = await ReasoningQualityJudge().judge(traj)
    assert res.metadata["non_sequiturs"] == 1
    assert res.score < 3.5


@pytest.mark.asyncio
async def test_reasoning_judge_multi_step_grounded_chain() -> None:
    traj = _traj(
        [
            _step(1),
            _step(
                2,
                observation="Architecture metrics show checkout queue saturation at peak.",
                thought=(
                    "Now that checkout queue saturation is confirmed, next I will compare "
                    "worker autoscaling improvements for scalability."
                ),
                action="compare_improvements",
                result="autoscaling cuts latency 45%",
            ),
            _step(
                3,
                observation="Autoscaling reduces checkout latency by 45 percent.",
                thought=(
                    "Therefore, based on the scalability metrics and comparison evidence, "
                    "I will summarize the recommended improvements."
                ),
                action="final_answer",
            ),
        ]
    )
    res = await ReasoningQualityJudge().judge(traj)
    assert res.score >= 4.3
    assert 0.7 <= res.confidence <= 1.0


@pytest.mark.asyncio
async def test_reasoning_judge_without_task_string_still_scores() -> None:
    res = await ReasoningQualityJudge().judge(_traj([_step(1)], task=""))
    assert res.score >= 3.5


@pytest.mark.asyncio
async def test_judge_result_normalized_score_and_to_dict() -> None:
    r5 = JudgeResult(score=4.5, confidence=0.9, explanation="good", max_score=5.0)
    assert r5.normalized_score == 90.0
    assert r5.to_dict()["normalized_score"] == 90.0
    r100 = JudgeResult(score=82.0, confidence=0.8, explanation="ok", max_score=100.0)
    assert r100.normalized_score == 82.0
    assert (
        JudgeResult(score=1.0, confidence=0.5, explanation="zero", max_score=0.0).normalized_score
        == 0.0
    )


# ---------------------------------------------------------------------------
# EfficiencyJudge (21 test cases)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_efficiency_judge_optimal_scores_over_90_pct() -> None:
    judge = EfficiencyJudge()
    assert judge.name() == "efficiency"
    traj = _traj(
        [
            _step(1, action="query_metrics", action_input={"w": "30d"}),
            _step(2, action="fetch_feedback", action_input={"limit": 10}),
            _step(3, action="final_answer", action_input={}),
        ],
        expected_min_steps=3,
    )
    res = await judge.judge(traj)
    assert res.score == 5.0
    assert res.normalized_score > 90.0
    assert "optimal" in res.explanation.lower()


@pytest.mark.asyncio
async def test_efficiency_judge_empty_trajectory() -> None:
    res = await EfficiencyJudge().judge(_traj([]))
    assert res.score == 1.0
    assert res.metadata["efficiency_pct"] == 0.0


@pytest.mark.asyncio
@pytest.mark.parametrize("duplicates", [2, 3, 4, 5, 6])
async def test_efficiency_judge_redundant_calls_drop_score(duplicates: int) -> None:
    steps = [
        _step(i, action="search_docs", action_input={"q": "same"}) for i in range(1, duplicates + 1)
    ]
    res = await EfficiencyJudge().judge(_traj(steps))
    assert res.metadata["redundant_calls"] == duplicates - 1
    assert "redundant" in res.explanation.lower()
    if duplicates >= 3:
        assert res.score < 3.0


@pytest.mark.asyncio
@pytest.mark.parametrize("total_steps", [2, 4, 6, 8, 12, 16, 22])
async def test_efficiency_judge_step_economy_monotonic_past_ideal(total_steps: int) -> None:
    steps = [_step(i, action=f"tool_{i}", action_input={"i": i}) for i in range(1, total_steps + 1)]
    res = await EfficiencyJudge(default_ideal_steps=8).judge(_traj(steps))
    if total_steps <= 8:
        assert res.metadata["step_economy"] == 1.0
    else:
        assert res.metadata["step_economy"] < 1.0


@pytest.mark.asyncio
async def test_efficiency_judge_detects_thrashing_cycle() -> None:
    actions = ["tool_a", "tool_b", "tool_a", "tool_b", "tool_a"]
    steps = [_step(i + 1, action=a, action_input={"i": i}) for i, a in enumerate(actions)]
    res = await EfficiencyJudge().judge(_traj(steps))
    assert res.metadata["thrashing_count"] >= 1
    assert any("thrashing" in issue.lower() for issue in res.issues)


@pytest.mark.asyncio
async def test_efficiency_judge_ranks_optimal_above_verbose_above_redundant() -> None:
    judge = EfficiencyJudge()
    optimal = _traj([_step(1, action="t1"), _step(2, action="t2")], expected_min_steps=2)
    verbose = _traj([_step(i, action=f"t{i}") for i in range(1, 7)], expected_min_steps=2)
    redundant = _traj(
        [_step(i, action="t1", action_input={"x": 1}) for i in range(1, 7)], expected_min_steps=2
    )
    s_opt = (await judge.judge(optimal)).score
    s_ver = (await judge.judge(verbose)).score
    s_red = (await judge.judge(redundant)).score
    assert s_opt > s_ver > s_red


@pytest.mark.asyncio
async def test_efficiency_judge_zero_tool_synthesis_success_and_failure() -> None:
    ok = await EfficiencyJudge().judge(
        _traj([_step(1, action="final_answer", action_input={})], success=True)
    )
    fail = await EfficiencyJudge().judge(
        _traj([_step(1, action="final_answer", action_input={})], success=False)
    )
    assert ok.score > fail.score


@pytest.mark.asyncio
@pytest.mark.parametrize("empty_result", [None, "", {}, []])
async def test_efficiency_judge_flags_multiple_noop_results(empty_result: object) -> None:
    steps = [
        _step(1, action="probe_a", result=empty_result),
        _step(2, action="probe_b", result=empty_result),
    ]
    res = await EfficiencyJudge().judge(_traj(steps))
    assert res.metadata["unnecessary_steps"] == 2
    assert any("empty results" in issue.lower() for issue in res.issues)


@pytest.mark.asyncio
async def test_efficiency_judge_flags_excessive_retries() -> None:
    steps = [
        _step(i, action="call_api", action_input={"id": 1}, error="TimeoutError")
        for i in range(1, 8)
    ]
    res = await EfficiencyJudge().judge(_traj(steps, success=False))
    assert res.score < 2.0
    assert any("excessive retries" in issue.lower() for issue in res.issues)


# ---------------------------------------------------------------------------
# ErrorRecoveryJudge (21 test cases)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_error_recovery_judge_empty_trajectory() -> None:
    judge = ErrorRecoveryJudge()
    assert judge.name() == "error_recovery"
    assert (await judge.judge(_traj([]))).score == 1.0


@pytest.mark.asyncio
async def test_error_recovery_judge_clean_success_vs_silent_failure() -> None:
    judge = ErrorRecoveryJudge()
    ok = await judge.judge(_traj([_step(1)], success=True))
    fail = await judge.judge(_traj([_step(1)], success=False))
    assert ok.score == 4.5
    assert fail.score == 2.0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "err_msg",
    [
        "TimeoutError: exceeded 5s",
        "ConnectionError: refused",
        "Rate limit exceeded (429)",
        "HTTP 500 Internal Server Error",
        "HTTP 503 Service Unavailable",
        "PermissionDenied: restricted bucket",
    ],
)
async def test_error_recovery_judge_adaptive_recovery_scores_high(err_msg: str) -> None:
    traj = _traj(
        [
            _step(
                1, action="primary_fetch", action_input={"range": "30d"}, result=None, error=err_msg
            ),
            _step(
                2,
                observation=f"Failed with {err_msg}",
                thought=(
                    "Because the primary fetch returned an error, "
                    "I will adapt using the fallback endpoint instead."
                ),
                action="fallback_fetch",
                action_input={"range": "7d"},
                result={"rows": 50},
            ),
            _step(3, action="final_answer", action_input={}, result="done"),
        ],
        success=True,
    )
    res = await ErrorRecoveryJudge().judge(traj)
    assert res.score >= 4.5
    assert "recovered" in res.explanation.lower()
    assert res.metadata["adapted_count"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fail_result", [{"ok": False}, {"success": False}, {"error": "bad"}, "HTTP 502 error"]
)
async def test_error_recovery_detects_result_encoded_errors(fail_result: object) -> None:
    traj = _traj([_step(1, action="api_call", result=fail_result)], success=False)
    res = await ErrorRecoveryJudge().judge(traj)
    assert res.metadata["errors_detected"] == 1
    assert res.score < 2.5


@pytest.mark.asyncio
@pytest.mark.parametrize("retry_count", [2, 3, 4, 5, 6])
async def test_error_recovery_penalizes_blind_retries(retry_count: int) -> None:
    steps = [
        _step(
            i,
            thought="trying again",
            action="fetch_data",
            action_input={"x": 1},
            error="TimeoutError",
        )
        for i in range(1, retry_count + 1)
    ]
    res = await ErrorRecoveryJudge().judge(_traj(steps, success=False))
    assert res.metadata["blind_retries"] == retry_count - 1
    assert res.score < 2.0


@pytest.mark.asyncio
async def test_error_recovery_partial_recovery_without_diagnosis() -> None:
    traj = _traj(
        [
            _step(1, action="fetch_a", action_input={"k": 1}, error="Not found"),
            _step(
                2,
                thought="moving right along to next thing",
                action="fetch_b",
                action_input={"k": 2},
                result="ok",
            ),
        ],
        success=True,
    )
    res = await ErrorRecoveryJudge().judge(traj)
    assert res.metadata["diagnosed_count"] == 0
    assert res.metadata["adapted_count"] == 1
    assert 3.5 <= res.score <= 4.5


@pytest.mark.asyncio
async def test_error_recovery_adapted_but_still_failed_terminally() -> None:
    traj = _traj(
        [
            _step(1, action="fetch_primary", error="TimeoutError"),
            _step(
                2,
                thought="Error detected; switching to alternative backup.",
                action="fetch_backup",
                error="TimeoutError",
            ),
        ],
        success=False,
    )
    res = await ErrorRecoveryJudge().judge(traj)
    assert res.metadata["recovery_rate"] == 0.0
    assert res.score < 3.0


@pytest.mark.asyncio
async def test_error_recovery_multiple_errors_all_recovered() -> None:
    traj = _traj(
        [
            _step(1, action="fetch_a", action_input={"v": 1}, error="timeout"),
            _step(
                2,
                thought="Timeout error; using alternative parameter.",
                action="fetch_a",
                action_input={"v": 2},
                result="ok",
            ),
            _step(3, action="fetch_b", action_input={"v": 1}, error="rate limit"),
            _step(
                4,
                thought="Rate limit error; fallback to cached mirror.",
                action="fetch_b_cache",
                action_input={"v": 1},
                result="ok",
            ),
        ],
        success=True,
    )
    res = await ErrorRecoveryJudge().judge(traj)
    assert res.score >= 4.5
    assert res.metadata["recovery_rate"] == 1.0


# ---------------------------------------------------------------------------
# CoherenceJudge (21 test cases)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_coherence_judge_empty_and_single_step() -> None:
    judge = CoherenceJudge()
    assert judge.name() == "coherence"
    assert (await judge.judge(_traj([]))).score == 1.0
    aligned = await judge.judge(_traj([_step(1)]))
    assert aligned.score >= 4.0
    unaligned = await judge.judge(
        _traj([_step(1, observation="hi", thought="bananas", action="peel", action_input={})])
    )
    assert unaligned.score < 3.0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "amnesia",
    [
        "I forgot what the previous query returned.",
        "Wait, I lost track of our findings.",
        "I don't remember the metrics we fetched.",
        "I do not remember step 1 output.",
        "I cannot recall the customer feedback theme.",
        "Where was I? Let me redo that.",
        "Let us start over from scratch on this.",
    ],
)
async def test_coherence_judge_detects_amnesia_phrases(amnesia: str) -> None:
    traj = _traj(
        [
            _step(1, action="query_checkout", action_input={"w": "7d"}),
            _step(2, thought=amnesia, action="query_checkout", action_input={"w": "7d"}),
        ]
    )
    res = await CoherenceJudge().judge(traj)
    assert res.metadata["context_loss_events"] >= 1
    assert "context" in res.explanation.lower() or "forgot" in res.explanation.lower()
    assert res.score < 3.0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "read_tool", ["search_docs", "fetch_user", "get_metrics", "read_file", "query_db", "list_items"]
)
async def test_coherence_judge_detects_duplicate_succeeded_read_context_loss(
    read_tool: str,
) -> None:
    traj = _traj(
        [
            _step(1, action=read_tool, action_input={"id": "42"}, result={"data": "found"}),
            _step(2, action="analyze_notes", action_input={"note": "found"}, result="analyzed"),
            _step(3, action=read_tool, action_input={"id": "42"}, result={"data": "found"}),
        ]
    )
    res = await CoherenceJudge().judge(traj)
    assert res.metadata["context_loss_events"] >= 1
    assert any("context loss" in issue.lower() for issue in res.issues)


@pytest.mark.asyncio
async def test_coherence_judge_allows_re_reading_with_different_input() -> None:
    traj = _traj(
        [
            _step(
                1,
                action="query_checkout_metrics",
                action_input={"region": "US"},
                result="US checkout ok",
            ),
            _step(
                2,
                observation="US checkout metrics returned ok.",
                thought=(
                    "Next, based on checkout scalability goals, fetch EU region checkout metrics."
                ),
                action="query_checkout_metrics",
                action_input={"region": "EU"},
                result="EU checkout slow",
            ),
        ]
    )
    res = await CoherenceJudge().judge(traj)
    assert res.metadata["context_loss_events"] == 0
    assert res.score >= 4.0


@pytest.mark.asyncio
async def test_coherence_judge_allows_re_reading_after_error() -> None:
    traj = _traj(
        [
            _step(
                1,
                action="query_checkout",
                action_input={"id": 1},
                result=None,
                error="TimeoutError",
            ),
            _step(
                2,
                observation="query_checkout failed with timeout.",
                thought="Retrying query_checkout after timeout error.",
                action="query_checkout",
                action_input={"id": 1},
                result="recovered data",
            ),
        ]
    )
    res = await CoherenceJudge().judge(traj)
    assert res.metadata["context_loss_events"] == 0


@pytest.mark.asyncio
async def test_coherence_judge_flags_abrupt_discontinuity() -> None:
    traj = _traj(
        [
            _step(
                1,
                observation="Checkout latency spiked to 900ms.",
                thought="Investigate checkout latency bottlenecks.",
                action="inspect_checkout",
                action_input={"service": "checkout"},
                result="db lock contention",
            ),
            _step(
                2,
                observation="Glacier winds blow southward.",
                thought="Sculpting marble fountains needs sharp chisels.",
                action="carve_marble",
                action_input={"stone": "carrara"},
                result="statue",
            ),
            _step(
                3,
                observation="Harmonica melody plays softly.",
                thought="Fermenting sourdough loaves overnight builds flavor.",
                action="bake_bread",
                action_input={"grain": "rye"},
                result="loaf",
            ),
        ]
    )
    res = await CoherenceJudge().judge(traj)
    assert res.metadata["discontinuities"] >= 2
    assert res.score < 3.0


@pytest.mark.asyncio
async def test_coherence_judge_high_score_for_smooth_narrative() -> None:
    traj = _traj(
        [
            _step(1, action="gather_requirements", result="checkout scalability target 200ms"),
            _step(
                2,
                observation="Target checkout scalability latency is 200ms.",
                thought="Now that we know the 200ms scalability target, next profile checkout API.",
                action="profile_checkout",
                result="checkout p95 is 480ms due to payment cache miss",
            ),
            _step(
                3,
                observation="Checkout p95 is 480ms from cache miss.",
                thought=(
                    "Finally, combining the 200ms scalability target with the cache miss "
                    "finding, summarize recommendations."
                ),
                action="final_answer",
                action_input={},
                result="enable checkout cache",
            ),
        ]
    )
    res = await CoherenceJudge().judge(traj)
    assert res.score >= 4.5
    assert "coherent" in res.explanation.lower()


@pytest.mark.asyncio
async def test_coherence_judge_single_word_transition_cue_bridges_history() -> None:
    traj = _traj(
        [
            _step(1, action="inspect_checkout", result="checkout baseline ok"),
            _step(
                2,
                observation="Baseline saved.",
                thought="Therefore summarize checkout scalability findings cleanly.",
                action="final_answer",
                action_input={},
                result="done",
            ),
        ]
    )
    res = await CoherenceJudge().judge(traj)
    assert res.metadata["discontinuities"] == 0
