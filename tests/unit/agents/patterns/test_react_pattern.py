"""Unit tests for ReActPattern (W4-02)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from product_value_system.agents.patterns.base_pattern import PatternConfig
from product_value_system.agents.patterns.react_pattern import ReActPattern, _parse_args_payload
from product_value_system.orchestrator.trajectory_recorder import TrajectoryRecorder

pytestmark = pytest.mark.unit


class SequenceLLM:
    """Async stub exposing ``generate()`` with queued responses or exceptions."""

    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)
        self.prompts: list[str] = []

    async def generate(self, prompt: str, **_kwargs: Any) -> Any:
        self.prompts.append(prompt)
        if not self._responses:
            return {"text": "Final Answer: exhausted", "tokens_used": 10}
        nxt = self._responses.pop(0)
        if isinstance(nxt, BaseException):
            raise nxt
        return nxt


class InvokeOnlyLLM:
    """Async stub exposing ``invoke(messages, ...)`` matching ModelAdapter."""

    def __init__(self, text: str, tokens: int = 42) -> None:
        self.text = text
        self.tokens = tokens
        self.calls: list[list[dict[str, str]]] = []

    async def invoke(self, messages: list[dict[str, str]], **_kwargs: Any) -> dict[str, Any]:
        self.calls.append(messages)
        return {"content": self.text, "usage": {"total_tokens": self.tokens}}


class RateLimitStubError(RuntimeError):
    """Error matching rate-limit detection helper."""


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("", {}),
        ('{"a": 1, "b": "two"}', {"a": 1, "b": "two"}),
        ('"quoted query"', {"input": "quoted query"}),
        ("'single quoted'", {"input": "single quoted"}),
        ("x=10, flag=true, label=alpha", {"x": 10, "flag": True, "label": "alpha"}),
    ],
)
def test_parse_args_payload_valid_formats(raw: str, expected: dict[str, Any]) -> None:
    assert _parse_args_payload(raw) == expected


@pytest.mark.parametrize("raw", ["[1, 2, 3]", "plain unquoted words", "a=1, broken", "=val"])
def test_parse_args_payload_rejects_invalid(raw: str) -> None:
    with pytest.raises(ValueError):
        _parse_args_payload(raw)


def test_react_name_is_canonical() -> None:
    pattern = ReActPattern(SequenceLLM([]))
    assert pattern.name() == "react"


async def test_react_simple_qa_single_step() -> None:
    llm = SequenceLLM(["Thought: I know the answer.\nFinal Answer: Net Revenue Retention."])
    result = await ReActPattern(llm).execute("Define NRR.")
    assert result.success is True
    assert result.output == "Net Revenue Retention."
    assert result.pattern_name == "react"
    assert result.metadata["steps_taken"] == 1
    assert result.metadata["tool_calls"] == 0
    assert result.error_message is None


async def test_react_multi_step_tool_execution() -> None:
    llm = SequenceLLM(
        [
            'Thought: Fetch Q3.\nAction: arr[{"quarter": "Q3"}]',
            'Thought: Fetch Q4.\nAction: arr[{"quarter": "Q4"}]',
            'Thought: Compute delta.\nAction: delta[{"a": 100, "b": 125}]',
            "Thought: Ready.\nFinal Answer: +25%",
        ]
    )
    tools = {
        "arr": lambda quarter: 100 if quarter == "Q3" else 125,
        "delta": lambda a, b: f"+{int((b - a) / a * 100)}%",
    }
    result = await ReActPattern(llm, tools).execute("Compare Q3 vs Q4 ARR.")
    assert result.success is True
    assert result.output == "+25%"
    assert result.metadata["tool_calls"] == 3
    assert result.metadata["steps_taken"] == 4


async def test_react_dispatches_across_ten_plus_tools() -> None:
    tools = {f"tool_{i}": (lambda i=i, v=0: f"t{i}:{v}") for i in range(12)}
    responses = [f'Thought: Use tool_{i}.\nAction: tool_{i}[{{"v": {i}}}]' for i in range(10)] + [
        "Thought: Summarize.\nFinal Answer: all-ten-ok"
    ]
    cfg = PatternConfig(max_iterations=12)
    result = await ReActPattern(SequenceLLM(responses), tools, cfg).execute("Run 10 tools.")
    assert result.success is True
    assert result.output == "all-ten-ok"
    assert result.metadata["tool_calls"] == 10


async def test_react_supports_async_callable_tool() -> None:
    async def fetch_async(item: str) -> dict[str, Any]:
        await asyncio.sleep(0)
        return {"item": item, "ok": True}

    llm = SequenceLLM(
        [
            'Thought: Call async tool.\nAction: fetch_async[{"item": "kpi"}]',
            "Thought: Done.\nFinal Answer: fetched kpi",
        ]
    )
    result = await ReActPattern(llm, {"fetch_async": fetch_async}).execute("Fetch kpi.")
    assert result.success is True
    assert "fetched kpi" in result.output


@pytest.mark.parametrize(
    ("raw_turn", "expected_action", "expected_input"),
    [
        ('Action: search[{"q": "roi"}]', "search", {"q": "roi"}),
        ('Action: search({"q": "roi"})', "search", {"q": "roi"}),
        ('Action: search\nAction Input: {"q": "roi"}', "search", {"q": "roi"}),
        ("Action: ping", "ping", {}),
        ('Action: finish[{"answer": "done"}]', "final_answer", {"answer": "done"}),
        ('Action: final_answer("complete")', "final_answer", {"answer": "complete"}),
        ("Final Answer: direct response", "final_answer", {"answer": "direct response"}),
    ],
)
async def test_react_parse_action_variants(
    raw_turn: str, expected_action: str, expected_input: dict[str, Any]
) -> None:
    pattern = ReActPattern(SequenceLLM([]))
    action, args = await pattern._parse_action(raw_turn)
    assert action == expected_action
    assert args == expected_input


@pytest.mark.parametrize(
    "bad_output",
    [
        "",
        "   ",
        "Thought: I forgot to write an action.",
        "Action: bad tool!\nAction Input: {}",
        "Action: search\nAction Input: {not json",
        "Action: search[{broken}]",
        "Action: search({broken})",
        "Action: 123 invalid syntax $$$",
    ],
)
async def test_react_parse_action_errors(bad_output: str) -> None:
    pattern = ReActPattern(SequenceLLM([]))
    with pytest.raises(ValueError):
        await pattern._parse_action(bad_output)


async def test_react_recovers_from_malformed_output_retry() -> None:
    llm = SequenceLLM(
        [
            "Rambling response without directives",
            'Thought: Fix formatting.\nAction: lookup[{"id": 1}]',
            "Thought: Got value.\nFinal Answer: value-1",
        ]
    )
    result = await ReActPattern(llm, {"lookup": lambda id: f"val-{id}"}).execute("Lookup 1.")
    assert result.success is True
    assert result.output == "value-1"
    assert result.metadata["parse_errors"] == 1
    assert "ParseError:" in llm.prompts[1]


async def test_react_stops_at_max_iterations() -> None:
    responses = [f'Thought: Step {i}.\nAction: counter[{{"n": {i}}}]' for i in range(6)]
    cfg = PatternConfig(max_iterations=3, stop_on_no_progress_steps=3)
    result = await ReActPattern(SequenceLLM(responses), {"counter": lambda n: n}, cfg).execute(
        "Count forever."
    )
    assert result.success is False
    assert result.metadata["steps_taken"] == 3
    assert "Max iterations (3)" in (result.error_message or "")


async def test_react_stops_on_consecutive_no_progress() -> None:
    same = 'Thought: Retry identical call.\nAction: probe[{"k": "same"}]'
    cfg = PatternConfig(max_iterations=10, stop_on_no_progress_steps=3)
    result = await ReActPattern(
        SequenceLLM([same] * 6), {"probe": lambda k: "unchanged"}, cfg
    ).execute("Wait for change.")
    assert result.success is False
    assert result.metadata["steps_taken"] == 3
    assert "no progress for 3 consecutive steps" in (result.error_message or "")


async def test_react_stops_on_repeated_parse_errors() -> None:
    cfg = PatternConfig(max_iterations=6, stop_on_no_progress_steps=2)
    result = await ReActPattern(SequenceLLM(["bad"] * 5), config=cfg).execute("Broken output.")
    assert result.success is False
    assert result.metadata["parse_errors"] == 2


async def test_react_handles_tool_exception_and_recovers() -> None:
    def flaky(mode: str) -> str:
        if mode == "bad":
            raise RuntimeError("boom")
        return "recovered-data"

    llm = SequenceLLM(
        [
            'Thought: First call.\nAction: flaky[{"mode": "bad"}]',
            'Thought: Adjust arg.\nAction: flaky[{"mode": "good"}]',
            "Thought: Finished.\nFinal Answer: recovered-data",
        ]
    )
    result = await ReActPattern(llm, {"flaky": flaky}).execute("Call flaky tool.")
    assert result.success is True
    assert result.metadata["tool_errors"] == 1
    assert "boom" in (result.trajectory.steps[0].error or "")


async def test_react_suggests_close_tool_name_when_missing() -> None:
    llm = SequenceLLM(
        [
            'Thought: Call typo.\nAction: ledger_quey[{"id": 1}]',
            "Thought: Abort cleanly.\nFinal Answer: corrected",
        ]
    )
    result = await ReActPattern(llm, {"ledger_query": lambda id: id}).execute("Query ledger.")
    assert result.success is True
    assert result.metadata["tool_errors"] == 1
    assert "ledger_query" in (result.trajectory.steps[0].error or "")


async def test_react_handles_tool_timeout() -> None:
    async def slow_tool() -> str:
        await asyncio.sleep(0.25)
        return "too late"

    cfg = PatternConfig(max_iterations=3, tool_timeout_seconds=0.03)
    llm = SequenceLLM(
        [
            "Thought: Call slow tool.\nAction: slow_tool[{}]",
            "Thought: Fallback response.\nFinal Answer: handled timeout",
        ]
    )
    result = await ReActPattern(llm, {"slow_tool": slow_tool}, cfg).execute("Run slow.")
    assert result.success is True
    assert result.metadata["tool_errors"] == 1
    assert "timeout" in (result.trajectory.steps[0].error or "").lower()


async def test_react_retries_on_rate_limit_with_backoff() -> None:
    llm = SequenceLLM(
        [
            RateLimitStubError("429 rate limit exceeded"),
            "Thought: Succeeded after retry.\nFinal Answer: ok-after-429",
        ]
    )
    cfg = PatternConfig(max_llm_retries=3, retry_base_delay_seconds=0.001)
    result = await ReActPattern(llm, config=cfg).execute("Handle 429.")
    assert result.success is True
    assert result.output == "ok-after-429"
    assert len(llm.prompts) == 2


async def test_react_handles_unrecoverable_llm_error() -> None:
    llm = SequenceLLM([ConnectionError("backend offline")])
    cfg = PatternConfig(max_llm_retries=1, retry_base_delay_seconds=0.001)
    result = await ReActPattern(llm, config=cfg).execute("Fail offline.")
    assert result.success is False
    assert "LLM invocation error" in (result.error_message or "")
    assert result.trajectory.steps[0].action == "llm_error"


async def test_react_works_with_invoke_only_model_adapter() -> None:
    llm = InvokeOnlyLLM("Thought: Using invoke.\nFinal Answer: adapter-ok", tokens=55)
    result = await ReActPattern(llm).execute("Test invoke.")
    assert result.success is True
    assert result.output == "adapter-ok"
    assert len(llm.calls) == 1


async def test_react_injects_reflections_into_prompt() -> None:
    llm = SequenceLLM(["Thought: Applying lesson.\nFinal Answer: fixed"])
    await ReActPattern(llm).execute(
        "Recompute ROI.",
        context={"reflections": ["Guard against zero denominator."]},
    )
    assert "Guard against zero denominator." in llm.prompts[0]


async def test_react_forwards_steps_to_trajectory_recorder() -> None:
    recorder = TrajectoryRecorder(enabled=True)
    llm = SequenceLLM(
        [
            "Thought: Lookup.\nAction: get_val[{}]",
            "Thought: Conclude.\nFinal Answer: 99",
        ]
    )
    pattern = ReActPattern(llm, {"get_val": lambda: 99}, recorder=recorder)
    async with recorder.capture_trajectory("Get val", "pattern:react"):
        result = await pattern.execute("Get val")
    captured = recorder.last_trajectory
    assert result.success is True
    assert captured is not None
    assert captured.total_steps == 2
    assert captured.steps[0].action == "get_val"
    assert captured.steps[1].action == "final_answer"
