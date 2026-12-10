"""Unit tests for ReflexionPattern and compute_trajectory_diff (W4-02)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from product_value_system.agents.patterns.base_pattern import (
    BasePattern,
    PatternConfig,
    PatternResult,
)
from product_value_system.agents.patterns.reflexion_pattern import (
    ReflexionPattern,
    _summarize_trajectory,
    compute_trajectory_diff,
)
from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep

pytestmark = pytest.mark.unit


class ReflexionStubLLM:
    """Routes ReAct turns and reflection prompts from independent queues."""

    def __init__(
        self, turn_outputs: list[Any], reflection_outputs: list[Any] | None = None
    ) -> None:
        self.turn_outputs = list(turn_outputs)
        self.reflection_outputs = list(reflection_outputs or [])
        self.turn_prompts: list[str] = []
        self.reflection_prompts: list[str] = []

    async def generate(self, prompt: str, **_kwargs: Any) -> Any:
        is_reflection = "lessons learned from prior failed attempts" not in prompt.lower() and (
            "trajectory:" in prompt.lower() or "failure reason" in prompt.lower()
        )
        if is_reflection:
            self.reflection_prompts.append(prompt)
            if not self.reflection_outputs:
                return {"text": "Check input parameters carefully.", "tokens_used": 25}
            nxt = self.reflection_outputs.pop(0)
            if isinstance(nxt, BaseException):
                raise nxt
            return nxt
        self.turn_prompts.append(prompt)
        if not self.turn_outputs:
            return {"text": "Final Answer: fallback", "tokens_used": 15}
        nxt = self.turn_outputs.pop(0)
        if isinstance(nxt, BaseException):
            raise nxt
        return nxt


class FakeInnerPattern(BasePattern):
    """Deterministic substitute base pattern passed via ``base_pattern_factory``."""

    def __init__(self, results: list[PatternResult]) -> None:
        super().__init__(llm_adapter=object())
        self._results = results
        self.seen_contexts: list[dict[str, Any]] = []

    def name(self) -> str:
        return "fake_inner"

    async def execute(self, task: str, context: dict[str, Any] | None = None) -> PatternResult:
        self.seen_contexts.append(dict(context or {}))
        return self._results.pop(0)


def _make_result(
    output: str,
    success: bool,
    *,
    actions: list[tuple[str, str | None]] | None = None,
    tokens: int = 20,
    error: str | None = None,
) -> PatternResult:
    steps = [
        TrajectoryStep(
            timestamp=datetime.now(UTC),
            step_number=idx,
            observation="obs",
            thought="thinking",
            action=act,
            action_input={},
            result=output if err is None else err,
            error=err,
            is_tool_call=act != "final_answer",
        )
        for idx, (act, err) in enumerate(actions or [("final_answer", error)], start=1)
    ]
    traj = Trajectory(steps=steps, metadata={"task": "t", "success": success})
    return PatternResult(
        output=output,
        success=success,
        trajectory=traj,
        metadata={"tokens_used": tokens, "steps_taken": len(steps)},
        pattern_name="react",
        error_message=error,
    )


def test_reflexion_name_is_canonical() -> None:
    assert ReflexionPattern(ReflexionStubLLM([])).name() == "reflexion"


def test_summarize_empty_trajectory() -> None:
    assert _summarize_trajectory(Trajectory(steps=[])) == "(no steps executed)"


def test_summarize_trajectory_includes_error_tag() -> None:
    res = _make_result("", False, actions=[("sql_query", "missing col")], error="missing col")
    summary = _summarize_trajectory(res.trajectory)
    assert "sql_query" in summary
    assert "[ERROR: missing col]" in summary


def test_compute_trajectory_diff_failure_to_success() -> None:
    prev = _make_result("", False, actions=[("bad_tool", "err")], error="err")
    curr = _make_result("ok", True, actions=[("good_tool", None), ("final_answer", None)])
    diff = compute_trajectory_diff(prev, curr)
    assert diff["improved"] is True
    assert diff["error_delta"] == -1
    assert diff["actions_added"] == ["good_tool"]
    assert diff["actions_removed"] == ["bad_tool"]


def test_compute_trajectory_diff_fewer_steps_same_success() -> None:
    prev = _make_result("ok", True, actions=[("a", None), ("b", None), ("final_answer", None)])
    curr = _make_result("ok", True, actions=[("a", None), ("final_answer", None)])
    diff = compute_trajectory_diff(prev, curr)
    assert diff["improved"] is True
    assert diff["step_delta"] == -1


def test_compute_trajectory_diff_no_improvement() -> None:
    prev = _make_result("", False, actions=[("a", "err")], error="err")
    curr = _make_result("", False, actions=[("a", "err"), ("b", "err")], error="err")
    diff = compute_trajectory_diff(prev, curr)
    assert diff["improved"] is False
    assert diff["error_delta"] == 1


def test_should_retry_logic_boundaries() -> None:
    pat = ReflexionPattern(ReflexionStubLLM([]), config=PatternConfig(max_reflections=2))
    assert pat._should_retry(0, []) is True
    assert pat._should_retry(1, [_make_result("ok", True)]) is False
    assert pat._should_retry(1, [_make_result("", False)]) is True
    assert pat._should_retry(2, [_make_result("", False)]) is True
    assert pat._should_retry(3, [_make_result("", False)]) is False


async def test_reflexion_first_attempt_success_skips_reflection() -> None:
    llm = ReflexionStubLLM(["Thought: Clean answer.\nFinal Answer: valid-output"])
    res = await ReflexionPattern(llm).execute("Simple task")
    assert res.success is True
    assert res.output == "valid-output"
    assert res.metadata["attempt_count"] == 1
    assert res.metadata["reflection_cycles"] == 0
    assert res.metadata["reflections"] == []
    assert res.metadata["trajectory_diffs"] == []


async def test_reflexion_recovers_after_one_failed_attempt() -> None:
    llm = ReflexionStubLLM(
        turn_outputs=[
            "Thought: Initial draft.\nFinal Answer: bad",
            "Thought: Revised draft.\nFinal Answer: good",
        ],
        reflection_outputs=["Replace 'bad' with verified 'good'."],
    )

    def verifier(out, _t, _task):
        return (out == "good", "Must output good")

    res = await ReflexionPattern(llm, verifier=verifier).execute("Produce good")
    assert res.success is True
    assert res.output == "good"
    assert res.metadata["attempt_count"] == 2
    assert res.metadata["reflection_cycles"] == 1
    assert "Replace 'bad'" in res.metadata["reflections"][0]
    assert len(res.metadata["trajectory_diffs"]) == 1
    assert res.metadata["trajectory_diffs"][0]["improved"] is True


async def test_reflexion_recovers_after_two_failed_attempts() -> None:
    llm = ReflexionStubLLM(
        turn_outputs=[
            "Final Answer: v1",
            "Final Answer: v2",
            "Final Answer: v3",
        ],
        reflection_outputs=["Lesson one.", "Lesson two."],
    )

    def verifier(out, _t, _task):
        return out == "v3"

    res = await ReflexionPattern(
        llm, config=PatternConfig(max_reflections=3), verifier=verifier
    ).execute("Reach v3")
    assert res.success is True
    assert res.output == "v3"
    assert res.metadata["attempt_count"] == 3
    assert res.metadata["reflection_cycles"] == 2


async def test_reflexion_stops_at_max_reflections_when_always_failing() -> None:
    llm = ReflexionStubLLM(
        turn_outputs=["Final Answer: wrong"] * 5,
        reflection_outputs=["Try again A", "Try again B"],
    )
    cfg = PatternConfig(max_reflections=2)
    res = await ReflexionPattern(
        llm, config=cfg, verifier=lambda *_a: (False, "still wrong")
    ).execute("Impossible task")
    assert res.success is False
    assert res.metadata["attempt_count"] == 3
    assert res.metadata["reflection_cycles"] == 2
    assert res.error_message == "still wrong"


async def test_reflexion_zero_max_reflections_runs_single_attempt() -> None:
    llm = ReflexionStubLLM(turn_outputs=["Final Answer: nope"])
    cfg = PatternConfig(max_reflections=0)
    res = await ReflexionPattern(llm, config=cfg, verifier=lambda *_a: False).execute("One shot")
    assert res.success is False
    assert res.metadata["attempt_count"] == 1
    assert res.metadata["reflection_cycles"] == 0
    assert "External verifier rejected" in (res.error_message or "")


async def test_reflexion_async_verifier_in_context_overrides_default() -> None:
    async def async_check(out: str, _traj: Trajectory, _task: str) -> tuple[bool, str | None]:
        return ("rollback" in out, "Missing rollback step")

    llm = ReflexionStubLLM(
        turn_outputs=["Final Answer: deploy step", "Final Answer: deploy + rollback step"],
        reflection_outputs=["Include rollback instructions."],
    )
    pat = ReflexionPattern(llm, verifier=lambda *_a: True)
    res = await pat.execute("Checklist", context={"verifier": async_check})
    assert res.success is True
    assert "rollback" in res.output
    assert res.metadata["reflection_cycles"] == 1


async def test_reflexion_bool_true_verifier() -> None:
    llm = ReflexionStubLLM(["Final Answer: ok"])
    res = await ReflexionPattern(llm, verifier=lambda *_a: True).execute("Check true")
    assert res.success is True


async def test_reflexion_tags_terminal_step_after_reflection() -> None:
    llm = ReflexionStubLLM(
        turn_outputs=["Final Answer: draft", "Thought: Fixed it.\nFinal Answer: final"],
        reflection_outputs=["Fix validation bug."],
    )
    res = await ReflexionPattern(llm, verifier=lambda out, *_: out == "final").execute("Tag step")
    assert res.trajectory.steps[-1].thought.startswith("[After reflection]")


async def test_reflexion_does_not_duplicate_reflection_prefix() -> None:
    llm = ReflexionStubLLM(
        turn_outputs=[
            "Final Answer: draft",
            "Thought: Based on my reflection, fixed.\nFinal Answer: final",
        ],
        reflection_outputs=["Fix validation bug."],
    )
    res = await ReflexionPattern(llm, verifier=lambda out, *_: out == "final").execute("No dup tag")
    assert not res.trajectory.steps[-1].thought.startswith("[After reflection]")


async def test_reflexion_heuristic_fallback_when_reflection_llm_raises() -> None:
    llm = ReflexionStubLLM(
        turn_outputs=["Final Answer: bad", "Final Answer: ok"],
        reflection_outputs=[RuntimeError("reflection service down")],
    )
    cfg = PatternConfig(max_reflections=2, max_llm_retries=0)
    res = await ReflexionPattern(
        llm, config=cfg, verifier=lambda out, *_: (out == "ok", "bad schema")
    ).execute("Fallback reflection")
    assert res.success is True
    assert "bad schema" in res.metadata["reflections"][0]


async def test_reflexion_heuristic_fallback_when_reflection_llm_returns_blank() -> None:
    llm = ReflexionStubLLM(
        turn_outputs=["Final Answer: bad", "Final Answer: ok"],
        reflection_outputs=["   "],
    )
    res = await ReflexionPattern(
        llm, verifier=lambda out, *_: (out == "ok", "empty check")
    ).execute("Blank reflection")
    assert res.success is True
    assert "empty check" in res.metadata["reflections"][0]


async def test_reflexion_episodic_memory_persists_and_caps() -> None:
    llm = ReflexionStubLLM(
        turn_outputs=["Final Answer: x"] * 6,
        reflection_outputs=["R1", "R2", "R3"],
    )
    pat = ReflexionPattern(llm, config=PatternConfig(max_reflections=2), verifier=lambda *_: False)
    await pat.execute("Same task")
    await pat.execute("Same task")
    stored = pat.get_reflections("Same task")
    assert len(stored) == 2


def test_reflexion_clear_memory_single_and_all() -> None:
    pat = ReflexionPattern(ReflexionStubLLM([]), config=PatternConfig(max_reflections=3))
    pat._remember("task_a", "lesson_a")
    pat._remember("task_b", "lesson_b")
    pat.clear_memory("task_a")
    assert pat.get_reflections("task_a") == []
    assert pat.get_reflections("task_b") == ["lesson_b"]
    pat.clear_memory()
    assert pat.episodic_memory == {}


async def test_reflexion_seeds_failure_history_into_inner_pattern() -> None:
    fake = FakeInnerPattern([_make_result("recovered", True)])
    pat = ReflexionPattern(ReflexionStubLLM([]), base_pattern_factory=lambda: fake)
    res = await pat.execute(
        "Migrate index",
        context={"failure_history": ["lock timeout on outcomes table"]},
    )
    assert res.success is True
    assert (
        "Prior failure context: lock timeout on outcomes table"
        in fake.seen_contexts[0]["reflections"]
    )


async def test_reflexion_aggregates_tokens_and_steps_across_attempts() -> None:
    fake = FakeInnerPattern(
        [
            _make_result("", False, actions=[("tool_a", "err")], tokens=40, error="err"),
            _make_result(
                "done", True, actions=[("tool_b", None), ("final_answer", None)], tokens=60
            ),
        ]
    )
    llm = ReflexionStubLLM(
        turn_outputs=[], reflection_outputs=[{"text": "Use tool_b", "tokens_used": 30}]
    )
    pat = ReflexionPattern(llm, base_pattern_factory=lambda: fake)
    res = await pat.execute("Aggregate tokens")
    assert res.success is True
    assert res.metadata["tokens_used"] == 130
    assert res.metadata["total_steps_all_attempts"] == 3
    assert res.metadata["steps_taken"] == 2
    assert len(res.metadata["attempt_trajectories"]) == 2


async def test_reflexion_handles_inner_pattern_failure_without_verifier() -> None:
    fake = FakeInnerPattern(
        [
            _make_result("", False, error="max iterations"),
            _make_result("ok", True),
        ]
    )
    pat = ReflexionPattern(ReflexionStubLLM([]), base_pattern_factory=lambda: fake)
    res = await pat.execute("Inner fail")
    assert res.success is True
    assert res.metadata["reflection_cycles"] == 1


async def test_reflexion_updates_trajectory_metadata() -> None:
    fake = FakeInnerPattern([_make_result("done", True, tokens=50)])
    pat = ReflexionPattern(ReflexionStubLLM([]), base_pattern_factory=lambda: fake)
    res = await pat.execute("Metadata test")
    assert res.trajectory.metadata["pattern_name"] == "reflexion"
    assert res.trajectory.metadata["agent_type"] == "pattern:reflexion"
    assert res.trajectory.metadata["attempt_count"] == 1
    assert res.trajectory.metadata["reflection_cycles"] == 0
    assert res.to_dict()["pattern_name"] == "reflexion"
    assert "attempt_trajectories" not in res.to_dict()["metadata"]


async def test_reflexion_passes_previous_run_memory_to_next_execute() -> None:
    first_fake = FakeInnerPattern(
        [_make_result("", False, error="bad col"), _make_result("ok", True)]
    )
    second_fake = FakeInnerPattern([_make_result("ok2", True)])
    fakes = [first_fake, first_fake, second_fake]
    llm = ReflexionStubLLM([], reflection_outputs=["Use column account_region."])
    pat = ReflexionPattern(llm, base_pattern_factory=lambda: fakes.pop(0))
    await pat.execute("Query accounts")
    await pat.execute("Query accounts")
    assert "Use column account_region." in second_fake.seen_contexts[0]["reflections"]
