"""
Reflexion cognitive reasoning pattern: verbal self-reflection with episodic memory (W4-02).

Reference: Shinn et al. (2023), "Reflexion: Language Agents with Verbal Reinforcement Learning".
"""

from __future__ import annotations

import inspect
import logging
import time
from collections.abc import Callable
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from product_value_system.agents.patterns.base_pattern import (
    BasePattern,
    PatternConfig,
    PatternResult,
    load_prompt_template,
)
from product_value_system.agents.patterns.react_pattern import ReActPattern
from product_value_system.evaluation.trajectory import Trajectory

logger = logging.getLogger(__name__)

AttemptVerifier = Callable[[str, Trajectory, str], Any]


def _summarize_trajectory(trajectory: Trajectory) -> str:
    if not trajectory.steps:
        return "(no steps executed)"
    lines: list[str] = []
    for step in trajectory.steps:
        err_note = f" [ERROR: {step.error}]" if step.error else ""
        lines.append(
            f"Step {step.step_number}: Thought={step.thought!r} | "
            f"Action={step.action}({step.action_input}){err_note}"
        )
    return "\n".join(lines)


def compute_trajectory_diff(previous: PatternResult, current: PatternResult) -> dict[str, Any]:
    """Compare consecutive Reflexion attempts to quantify trajectory improvements."""
    prev_actions = [s.action for s in previous.trajectory.steps if s.uses_tool]
    curr_actions = [s.action for s in current.trajectory.steps if s.uses_tool]
    step_delta = current.trajectory.total_steps - previous.trajectory.total_steps
    error_delta = current.trajectory.failed_steps - previous.trajectory.failed_steps
    retry_delta = current.trajectory.retries - previous.trajectory.retries
    improved = (not previous.success and current.success) or (
        current.success == previous.success and (error_delta < 0 or step_delta < 0)
    )
    return {
        "previous_steps": previous.trajectory.total_steps,
        "current_steps": current.trajectory.total_steps,
        "step_delta": step_delta,
        "previous_errors": previous.trajectory.failed_steps,
        "current_errors": current.trajectory.failed_steps,
        "error_delta": error_delta,
        "retry_delta": retry_delta,
        "previous_success": previous.success,
        "current_success": current.success,
        "actions_added": sorted(set(curr_actions) - set(prev_actions)),
        "actions_removed": sorted(set(prev_actions) - set(curr_actions)),
        "improved": improved,
    }


class ReflexionPattern(BasePattern):
    """Wraps ReAct execution with episodic self-reflection retries (up to ``max_reflections``)."""

    DEFAULT_TEMPLATE = "reflexion_template.txt"

    def __init__(
        self,
        llm_adapter: Any,
        tool_adapter: Any | None = None,
        config: PatternConfig | None = None,
        *,
        recorder: Any | None = None,
        verifier: AttemptVerifier | None = None,
        base_pattern_factory: Callable[[], BasePattern] | None = None,
    ) -> None:
        super().__init__(llm_adapter, tool_adapter, config, recorder=recorder)
        template_ref = self.config.prompt_template or self.DEFAULT_TEMPLATE
        self._reflection_template = load_prompt_template(template_ref)
        self.verifier = verifier
        self._base_pattern_factory = base_pattern_factory
        self.episodic_memory: dict[str, list[str]] = {}
        self._last_reflection_tokens_var: ContextVar[int] = ContextVar(
            f"reflexion_last_tokens_{id(self)}", default=0
        )

    @property
    def _last_reflection_tokens(self) -> int:
        return self._last_reflection_tokens_var.get()

    @_last_reflection_tokens.setter
    def _last_reflection_tokens(self, value: int) -> None:
        self._last_reflection_tokens_var.set(value)

    def name(self) -> str:
        """Execute name for ``ReflexionPattern``.

        Returns:
            str: Computed result of ``name``.
        """
        return "reflexion"

    def get_reflections(self, task: str) -> list[str]:
        """Return stored episodic reflections for ``task`` (bounded to ``max_reflections``)."""
        return list(self.episodic_memory.get(task, ()))

    def clear_memory(self, task: str | None = None) -> None:
        """Clear episodic reflections for one ``task`` or all tasks."""
        if task is None:
            self.episodic_memory.clear()
        else:
            self.episodic_memory.pop(task, None)

    def _remember(self, task: str, reflection: str) -> None:
        cap = max(1, int(self.config.max_reflections))
        bucket = self.episodic_memory.setdefault(task, [])
        bucket.append(reflection)
        if len(bucket) > cap:
            del bucket[:-cap]

    def _create_base_pattern(self) -> BasePattern:
        if self._base_pattern_factory is not None:
            return self._base_pattern_factory()
        inner_cfg = PatternConfig(
            max_iterations=self.config.max_iterations,
            temperature=self.config.temperature,
            stop_sequences=list(self.config.stop_sequences),
            timeout_seconds=self.config.timeout_seconds,
            stop_on_no_progress_steps=self.config.stop_on_no_progress_steps,
            max_tokens=self.config.max_tokens,
            max_llm_retries=self.config.max_llm_retries,
            retry_base_delay_seconds=self.config.retry_base_delay_seconds,
            tool_timeout_seconds=self.config.tool_timeout_seconds,
            enable_trajectory_recording=self.config.enable_trajectory_recording,
            agent_name=self.config.agent_name,
        )
        return ReActPattern(
            self.llm_adapter,
            self.tool_adapter,
            inner_cfg,
            recorder=self.recorder,
        )

    async def _attempt_task(
        self,
        task: str,
        reflection: str | None = None,
        *,
        all_reflections: list[str] | None = None,
        context: dict[str, Any] | None = None,
    ) -> PatternResult:
        """Execute a single inner ReAct attempt enriched with episodic reflections."""
        attempt_ctx = dict(context or {})
        merged: list[str] = list(all_reflections or ())
        if reflection and reflection not in merged:
            merged.append(reflection)
        if merged:
            attempt_ctx["reflections"] = merged
        return await self._create_base_pattern().execute(task, attempt_ctx)

    async def _verify_attempt(
        self,
        task: str,
        result: PatternResult,
        verifier: AttemptVerifier | None,
    ) -> tuple[bool, str | None]:
        if not result.success:
            return False, result.error_message or "Attempt did not complete successfully."
        if verifier is None:
            return True, None
        verdict = verifier(result.output, result.trajectory, task)
        if inspect.isawaitable(verdict):
            verdict = await verdict
        if isinstance(verdict, tuple):
            passed, reason = bool(verdict[0]), str(verdict[1]) if verdict[1] else None
            return passed, reason
        ok = bool(verdict)
        return ok, None if ok else "External verifier rejected attempt output."

    async def _generate_reflection(
        self,
        failed_trajectory: Trajectory,
        *,
        task: str = "",
        failure_reason: str | None = None,
    ) -> str:
        """Generate a textual reflection diagnosing mistakes in ``failed_trajectory``."""
        prompt = self._reflection_template.format(
            task=task or failed_trajectory.task,
            failure_reason=failure_reason or failed_trajectory.error_message or "Task failed",
            trajectory_summary=_summarize_trajectory(failed_trajectory),
        )
        try:
            res = await self._call_llm(prompt, temperature=min(0.5, self.config.temperature))
            self._last_reflection_tokens = res.tokens_used
            cleaned = res.text.strip()
            if cleaned:
                return cleaned
        except Exception as exc:
            logger.warning("Reflection generation fell back to heuristic summary: %s", exc)
        self._last_reflection_tokens = 0
        errs = [s.error for s in failed_trajectory.steps if s.error]
        detail = errs[-1] if errs else (failure_reason or "unknown failure")
        return f"Previous attempt failed ({detail}). Change tool parameters or strategy on retry."

    def _should_retry(self, attempt_number: int, previous_results: list[PatternResult]) -> bool:
        """Return ``True`` when the last attempt failed and reflection budget remains."""
        if not previous_results:
            return True
        if previous_results[-1].success:
            return False
        return attempt_number <= self.config.max_reflections

    async def execute(
        self,
        task: str,
        context: dict[str, Any] | None = None,
    ) -> PatternResult:
        """Attempt ``task``, reflecting on failures up to ``config.max_reflections`` times."""
        ctx = dict(context or {})
        verifier: AttemptVerifier | None = ctx.get("verifier") or self.verifier
        started_at = datetime.now(UTC)
        started_mono = time.perf_counter()

        seed_reflections = self.get_reflections(task)
        for item in ctx.get("failure_history") or ():
            seed_reflections.append(f"Prior failure context: {item}")

        attempts: list[PatternResult] = []
        run_reflections: list[str] = []
        total_tokens = 0
        attempt_idx = 0

        while True:
            attempt_idx += 1
            active_reflections = (seed_reflections + run_reflections)[
                -max(1, self.config.max_reflections + len(seed_reflections)) :
            ]
            latest_reflection = run_reflections[-1] if run_reflections else None
            attempt_res = await self._attempt_task(
                task,
                reflection=latest_reflection,
                all_reflections=active_reflections,
                context=ctx,
            )
            total_tokens += int(attempt_res.metadata.get("tokens_used", 0))

            passed, failure_reason = await self._verify_attempt(task, attempt_res, verifier)
            attempt_res.success = passed
            if not passed:
                attempt_res.error_message = failure_reason

            if latest_reflection and attempt_res.trajectory.steps:
                last_step = attempt_res.trajectory.steps[-1]
                if "reflection" not in last_step.thought.lower():
                    last_step.thought = f"[After reflection] {last_step.thought}"

            attempts.append(attempt_res)
            if not self._should_retry(attempt_idx, attempts):
                break

            reflection = await self._generate_reflection(
                attempt_res.trajectory,
                task=task,
                failure_reason=failure_reason,
            )
            total_tokens += self._last_reflection_tokens
            run_reflections.append(reflection)
            self._remember(task, reflection)

        final = attempts[-1]
        diffs = [
            compute_trajectory_diff(attempts[i], attempts[i + 1]) for i in range(len(attempts) - 1)
        ]
        elapsed_ms = (time.perf_counter() - started_mono) * 1000.0
        final.trajectory.metadata.update(
            {
                "agent_type": f"pattern:{self.name()}",
                "pattern_name": self.name(),
                "start_time": started_at,
                "end_time": datetime.now(UTC),
                "total_duration": round(elapsed_ms, 3),
                "success": final.success,
                "reflection_cycles": len(run_reflections),
                "attempt_count": len(attempts),
                "tokens_used": total_tokens,
            }
        )
        total_steps = sum(a.trajectory.total_steps for a in attempts)
        self._log_completion(
            success=final.success,
            steps=total_steps,
            tokens=total_tokens,
            latency_ms=elapsed_ms,
        )
        return PatternResult(
            output=final.output,
            success=final.success,
            trajectory=final.trajectory,
            metadata={
                "steps_taken": final.trajectory.total_steps,
                "total_steps_all_attempts": total_steps,
                "tokens_used": total_tokens,
                "latency_ms": round(elapsed_ms, 3),
                "attempt_count": len(attempts),
                "reflection_cycles": len(run_reflections),
                "reflections": list(run_reflections),
                "attempt_trajectories": [a.trajectory for a in attempts],
                "trajectory_diffs": diffs,
                "pattern_name": self.name(),
            },
            pattern_name=self.name(),
            error_message=None if final.success else final.error_message,
        )


__all__ = ["AttemptVerifier", "ReflexionPattern", "compute_trajectory_diff"]
