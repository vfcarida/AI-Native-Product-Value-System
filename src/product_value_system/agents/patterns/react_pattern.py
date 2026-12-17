"""
ReAct cognitive reasoning pattern: Thought -> Action -> Observation loop (W4-02).

Reference: Yao et al. (2022), "ReAct: Synergizing Reasoning and Acting in Language Models".
"""

from __future__ import annotations

import json
import re
import time
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from product_value_system.agents.patterns.base_pattern import (
    BasePattern,
    PatternConfig,
    PatternResult,
    load_prompt_template,
)
from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep

_FINAL_ANSWER_RE = re.compile(r"(?is)final\s+answer\s*:\s*(.+)$")
_THOUGHT_RE = re.compile(r"(?is)thought\s*:\s*(.*?)(?=\n\s*(?:action|final\s+answer)\s*:|$)")
_ACTION_LINE_RE = re.compile(r"(?im)^\s*action\s*:\s*(.+?)\s*$")
_ACTION_INPUT_RE = re.compile(r"(?is)action\s+input\s*:\s*(.+)$")
_BRACKET_ACTION_RE = re.compile(r"^\s*([a-zA-Z_][a-zA-Z0-9_.\-]*)\s*\[(.*)\]\s*$", re.DOTALL)
_PAREN_ACTION_RE = re.compile(r"^\s*([a-zA-Z_][a-zA-Z0-9_.\-]*)\s*\((.*)\)\s*$", re.DOTALL)
_BARE_TOOL_RE = re.compile(r"^\s*([a-zA-Z_][a-zA-Z0-9_.\-]*)\s*$")


def _parse_args_payload(raw_args: str) -> dict[str, Any]:
    stripped = raw_args.strip()
    if not stripped:
        return {}
    if stripped.startswith("{"):
        parsed = json.loads(stripped)
        if not isinstance(parsed, dict):
            raise ValueError("Action arguments JSON must be an object")
        return parsed
    if stripped.startswith("["):
        raise ValueError("Action arguments must be a JSON object, not a JSON array")
    # Support simple key=value pairs or single quoted literal when clearly formatted
    if (stripped.startswith('"') and stripped.endswith('"')) or (
        stripped.startswith("'") and stripped.endswith("'")
    ):
        return {"input": stripped[1:-1]}
    if "=" in stripped and "{" not in stripped:
        result: dict[str, Any] = {}
        for part in stripped.split(","):
            if "=" not in part:
                raise ValueError(f"Malformed key=value argument segment: {part!r}")
            key, val = part.split("=", 1)
            key_clean = key.strip()
            val_clean = val.strip().strip("'\"")
            if not key_clean:
                raise ValueError("Empty argument key in action payload")
            try:
                result[key_clean] = json.loads(val_clean)
            except json.JSONDecodeError:
                result[key_clean] = val_clean
        return result
    raise ValueError(f"Expected JSON object for action input, got: {stripped[:80]!r}")


class ReActPattern(BasePattern):
    """Structured Thought -> Action -> Observation reasoning loop with stop guards."""

    DEFAULT_TEMPLATE = "react_template.txt"

    def __init__(
        self,
        llm_adapter: Any,
        tool_adapter: Any | None = None,
        config: PatternConfig | None = None,
        *,
        recorder: Any | None = None,
    ) -> None:
        super().__init__(llm_adapter, tool_adapter, config, recorder=recorder)
        template_ref = self.config.prompt_template or self.DEFAULT_TEMPLATE
        self._template = load_prompt_template(template_ref)
        self._last_turn_tokens_var: ContextVar[int] = ContextVar(
            f"react_last_tokens_{id(self)}", default=0
        )
        self._last_turn_latency_var: ContextVar[float] = ContextVar(
            f"react_last_latency_{id(self)}", default=0.0
        )

    @property
    def _last_turn_tokens(self) -> int:
        return self._last_turn_tokens_var.get()

    @_last_turn_tokens.setter
    def _last_turn_tokens(self, value: int) -> None:
        self._last_turn_tokens_var.set(value)

    @property
    def _last_turn_latency_ms(self) -> float:
        return self._last_turn_latency_var.get()

    @_last_turn_latency_ms.setter
    def _last_turn_latency_ms(self, value: float) -> None:
        self._last_turn_latency_var.set(value)

    def name(self) -> str:
        """Execute name for ``ReActPattern``.

        Returns:
            str: Computed result of ``name``.
        """
        return "react"

    def _build_prompt(
        self,
        task: str,
        history: list[TrajectoryStep],
        *,
        reflections: list[str] | None = None,
        latest_observation: str = "",
    ) -> str:
        tools_list = self._list_tools()
        tools_text = ", ".join(tools_list) if tools_list else "(no external tools registered)"
        reflections_block = ""
        if reflections:
            joined = "\n".join(f"- Reflection {i + 1}: {r}" for i, r in enumerate(reflections))
            reflections_block = (
                "\nLessons learned from prior failed attempts (apply these immediately):\n"
                f"{joined}\n"
            )
        history_lines: list[str] = []
        for step in history:
            if step.thought:
                history_lines.append(f"Thought: {step.thought}")
            encoded_input = json.dumps(step.action_input, sort_keys=True, default=str)
            history_lines.append(f"Action: {step.action}[{encoded_input}]")
            obs_val = step.error if step.error else step.result
            history_lines.append(f"Observation: {obs_val}")
        if latest_observation and not history:
            history_lines.append(f"Observation: {latest_observation}")
        history_block = "\n" + "\n".join(history_lines) + "\n" if history_lines else "\n"
        return self._template.format(
            tools=tools_text,
            reflections_block=reflections_block,
            task=task,
            history_block=history_block,
        )

    async def _generate_thought(
        self,
        observation: str,
        history: list[TrajectoryStep],
        *,
        task: str = "",
        reflections: list[str] | None = None,
    ) -> str:
        """Request the next Thought / Action (or Final Answer) turn from the LLM."""
        prompt = self._build_prompt(
            task=task,
            history=history,
            reflections=reflections,
            latest_observation=observation,
        )
        res = await self._call_llm(prompt)
        self._last_turn_tokens = res.tokens_used
        self._last_turn_latency_ms = res.latency_ms
        return res.text

    @staticmethod
    def _extract_thought(llm_output: str) -> str:
        match = _THOUGHT_RE.search(llm_output)
        if match:
            return " ".join(match.group(1).strip().split())
        return ""

    async def _parse_action(self, llm_output: str) -> tuple[str, dict[str, Any]]:
        """Parse ``Final Answer:`` or ``Action: tool[json]`` / LangChain two-line syntax."""
        text = llm_output.strip()
        if not text:
            raise ValueError("Empty LLM response; missing Thought and Action/Final Answer.")

        final_match = _FINAL_ANSWER_RE.search(text)
        if final_match:
            return "final_answer", {"answer": final_match.group(1).strip()}

        action_match = _ACTION_LINE_RE.search(text)
        if not action_match:
            raise ValueError("Missing 'Action:' or 'Final Answer:' directive in model output.")

        tail = text[action_match.start() :]
        first_line = action_match.group(1).strip()

        # Check multi-line Action: tool \n Action Input: {...}
        input_match = _ACTION_INPUT_RE.search(tail)
        if input_match and "[" not in first_line and "(" not in first_line:
            bare = _BARE_TOOL_RE.match(first_line)
            if not bare:
                raise ValueError(f"Invalid tool identifier in Action line: {first_line!r}")
            raw_input = input_match.group(1).strip()
            try:
                args = _parse_args_payload(raw_input)
            except (json.JSONDecodeError, ValueError) as exc:
                raise ValueError(f"Invalid Action Input JSON: {exc}") from exc
            return bare.group(1), args

        bracket_match = _BRACKET_ACTION_RE.match(first_line)
        if bracket_match:
            tool_name = bracket_match.group(1)
            raw_inner = bracket_match.group(2)
            try:
                args = _parse_args_payload(raw_inner)
            except (json.JSONDecodeError, ValueError) as exc:
                raise ValueError(f"Malformed arguments for tool '{tool_name}': {exc}") from exc
            if tool_name.lower() in {"finish", "final_answer", "answer"}:
                answer_val = args.get("answer") or args.get("input") or raw_inner.strip()
                return "final_answer", {"answer": str(answer_val)}
            return tool_name, args

        paren_match = _PAREN_ACTION_RE.match(first_line)
        if paren_match:
            tool_name = paren_match.group(1)
            raw_inner = paren_match.group(2)
            try:
                args = _parse_args_payload(raw_inner)
            except (json.JSONDecodeError, ValueError) as exc:
                raise ValueError(f"Malformed arguments for tool '{tool_name}': {exc}") from exc
            if tool_name.lower() in {"finish", "final_answer", "answer"}:
                answer_val = args.get("answer") or args.get("input") or raw_inner.strip()
                return "final_answer", {"answer": str(answer_val)}
            return tool_name, args

        bare = _BARE_TOOL_RE.match(first_line)
        if bare:
            return bare.group(1), {}

        raise ValueError(
            f"Could not parse Action syntax: {first_line!r}. "
            'Use Action: tool_name[{"key": "value"}].'
        )

    def _check_stop_condition(self, history: list[TrajectoryStep]) -> tuple[bool, str | None]:
        """Return ``(should_stop, reason)`` for max iterations or stalled no-progress loop."""
        if len(history) >= self.config.max_iterations:
            return (
                True,
                f"Max iterations ({self.config.max_iterations}) reached without final answer.",
            )
        stall_window = max(2, int(self.config.stop_on_no_progress_steps))
        if len(history) >= stall_window:
            recent = history[-stall_window:]
            fingerprints = {
                (
                    s.action_signature(),
                    s.error or "",
                    json.dumps(s.result, sort_keys=True, default=str),
                )
                for s in recent
            }
            if len(fingerprints) == 1:
                return True, f"Stopped due to no progress for {stall_window} consecutive steps."
        return False, None

    async def execute(
        self,
        task: str,
        context: dict[str, Any] | None = None,
    ) -> PatternResult:
        """Run Thought -> Action -> Observation iterations until solved or stopped."""
        ctx = dict(context or {})
        reflections = [str(r) for r in (ctx.get("reflections") or ()) if str(r).strip()]
        started_at = datetime.now(UTC)
        started_mono = time.perf_counter()
        history: list[TrajectoryStep] = []
        total_tokens = 0
        parse_errors = 0
        tool_errors = 0
        latest_observation = str(ctx.get("initial_observation") or f"Task received: {task}")
        recorder = self._get_recorder()
        output = ""
        success = False
        error_message: str | None = None

        for step_num in range(1, self.config.max_iterations + 1):
            step_mono = time.perf_counter()
            self._last_turn_tokens = 0
            self._last_turn_latency_ms = 0.0
            try:
                raw_output = await self._generate_thought(
                    latest_observation,
                    history,
                    task=task,
                    reflections=reflections,
                )
            except Exception as exc:
                error_message = f"LLM invocation error ({type(exc).__name__}): {exc}"
                step = TrajectoryStep(
                    timestamp=datetime.now(UTC),
                    step_number=step_num,
                    observation=latest_observation,
                    thought="LLM invocation failed while generating next step.",
                    action="llm_error",
                    action_input={},
                    result=None,
                    duration_ms=(time.perf_counter() - step_mono) * 1000.0,
                    error=error_message,
                    is_tool_call=False,
                )
                history.append(step)
                if recorder is not None:
                    recorder.record_step_sync(
                        step.observation, step.thought, step.action, {}, None, error=error_message
                    )
                break

            total_tokens += self._last_turn_tokens
            thought = self._extract_thought(raw_output)

            try:
                action_name, action_input = await self._parse_action(raw_output)
            except ValueError as parse_exc:
                parse_errors += 1
                clarification = (
                    f"Parse error: {parse_exc} Please retry strictly using "
                    'Thought: ... / Action: tool_name[{"arg": "val"}] or Final Answer: ...'
                )
                step = TrajectoryStep(
                    timestamp=datetime.now(UTC),
                    step_number=step_num,
                    observation=clarification,
                    thought=thought or raw_output[:160],
                    action="parse_error",
                    action_input={"raw_output": raw_output[:200]},
                    result=clarification,
                    duration_ms=(time.perf_counter() - step_mono) * 1000.0,
                    error=f"ParseError: {parse_exc}",
                    is_tool_call=False,
                )
                history.append(step)
                if recorder is not None:
                    recorder.record_step_sync(
                        step.observation,
                        step.thought,
                        step.action,
                        step.action_input,
                        step.result,
                        duration_ms=step.duration_ms,
                        error=step.error,
                    )
                latest_observation = clarification
                should_stop, stop_reason = self._check_stop_condition(history)
                if should_stop:
                    error_message = stop_reason
                    break
                continue

            if action_name == "final_answer":
                output = str(action_input.get("answer", ""))
                success = True
                step = TrajectoryStep(
                    timestamp=datetime.now(UTC),
                    step_number=step_num,
                    observation=latest_observation,
                    thought=thought or "Concluding with final answer.",
                    action="final_answer",
                    action_input={},
                    result=output,
                    duration_ms=(time.perf_counter() - step_mono) * 1000.0,
                    is_tool_call=False,
                )
                history.append(step)
                if recorder is not None:
                    recorder.record_step_sync(
                        step.observation,
                        step.thought,
                        step.action,
                        {},
                        output,
                        duration_ms=step.duration_ms,
                    )
                break

            tool_result, tool_err = await self._call_tool(action_name, action_input, context=ctx)
            if tool_err is not None:
                tool_errors += 1
                obs_text = f"Tool error ({action_name}): {tool_err}"
            else:
                obs_text = (
                    tool_result
                    if isinstance(tool_result, str)
                    else json.dumps(tool_result, sort_keys=True, default=str)
                )

            step = TrajectoryStep(
                timestamp=datetime.now(UTC),
                step_number=step_num,
                observation=latest_observation,
                thought=thought or f"Calling tool '{action_name}'.",
                action=action_name,
                action_input=action_input,
                result=tool_result if tool_err is None else obs_text,
                duration_ms=(time.perf_counter() - step_mono) * 1000.0,
                error=tool_err,
            )
            history.append(step)
            if recorder is not None:
                recorder.record_step_sync(
                    step.observation,
                    step.thought,
                    step.action,
                    step.action_input,
                    step.result,
                    duration_ms=step.duration_ms,
                    error=step.error,
                )
            latest_observation = obs_text

            should_stop, stop_reason = self._check_stop_condition(history)
            if should_stop:
                error_message = stop_reason
                break

        elapsed_ms = (time.perf_counter() - started_mono) * 1000.0
        trajectory = Trajectory(
            steps=history,
            metadata={
                "task": task,
                "agent_type": f"pattern:{self.name()}",
                "pattern_name": self.name(),
                "start_time": started_at,
                "end_time": datetime.now(UTC),
                "total_duration": round(elapsed_ms, 3),
                "success": success,
                "error_message": error_message,
                "tokens_used": total_tokens,
            },
        )
        self._log_completion(
            success=success,
            steps=len(history),
            tokens=total_tokens,
            latency_ms=elapsed_ms,
        )
        return PatternResult(
            output=output,
            success=success,
            trajectory=trajectory,
            metadata={
                "steps_taken": len(history),
                "tool_calls": trajectory.tool_calls,
                "tokens_used": total_tokens,
                "latency_ms": round(elapsed_ms, 3),
                "parse_errors": parse_errors,
                "tool_errors": tool_errors,
                "pattern_name": self.name(),
            },
            pattern_name=self.name(),
            error_message=error_message,
        )


__all__ = ["ReActPattern"]
