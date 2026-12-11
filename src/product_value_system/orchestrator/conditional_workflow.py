"""Conditional branching stages (if-then-else and switch/case) and predicates (W5-02)."""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from product_value_system.orchestrator.retry_policy import CircuitBreaker
from product_value_system.orchestrator.stage import Stage
from product_value_system.orchestrator.trajectory_recorder import get_active_recorder
from product_value_system.orchestrator.workflow_result import WorkflowContext, WorkflowStageResult

logger = logging.getLogger(__name__)

StageRunner = Callable[[Stage, WorkflowContext], Awaitable[WorkflowStageResult]]


def _record_trajectory_branch(
    stage_name: str,
    thought: str,
    branch_label: str,
    selected_stages: list[str],
    duration_ms: float,
    error: str | None = None,
) -> None:
    recorder = get_active_recorder()
    if recorder is None:
        return
    recorder.record_step_sync(
        observation=f"Evaluating branch stage '{stage_name}'",
        thought=thought,
        action=f"workflow.branch.{stage_name}",
        action_input={"branch_taken": branch_label},
        result={"selected_stages": selected_stages},
        duration_ms=duration_ms,
        error=error,
    )


@dataclass
class Condition:
    """Composable boolean predicate evaluated safely against :class:`WorkflowContext`."""

    predicate: Callable[[WorkflowContext], bool]
    description: str
    fallback: Condition | None = None
    default_on_error: bool = False

    def evaluate(self, context: WorkflowContext) -> bool:
        """Evaluate ``predicate(context)``; on error log details and use fallback/default."""
        try:
            return bool(self.predicate(context))
        except Exception as exc:
            meta_keys = sorted(str(k) for k in context.metadata.keys())
            logger.error(
                "workflow.condition.error description=%r workflow_id=%s metadata_keys=%s error=%s",
                self.description,
                context.workflow_id,
                meta_keys,
                exc,
            )
            context.record_event(
                "condition_error",
                self.description,
                error=str(exc),
                metadata_keys=meta_keys,
                has_fallback=self.fallback is not None,
            )
            if self.fallback is not None:
                return self.fallback.evaluate(context)
            return bool(self.default_on_error)

    @classmethod
    def AND(cls, *conditions: Condition) -> Condition:  # noqa: N802
        """Return a condition satisfied only when every operand evaluates to ``True``."""
        if not conditions:
            raise ValueError("Condition.AND requires at least one condition")
        desc = " AND ".join(f"({c.description})" for c in conditions)
        return cls(
            predicate=lambda ctx: all(c.evaluate(ctx) for c in conditions),
            description=desc,
        )

    @classmethod
    def OR(cls, *conditions: Condition) -> Condition:  # noqa: N802
        """Return a condition satisfied when at least one operand evaluates to ``True``."""
        if not conditions:
            raise ValueError("Condition.OR requires at least one condition")
        desc = " OR ".join(f"({c.description})" for c in conditions)
        return cls(
            predicate=lambda ctx: any(c.evaluate(ctx) for c in conditions),
            description=desc,
        )

    @classmethod
    def NOT(cls, condition: Condition) -> Condition:  # noqa: N802
        """Return the logical negation of ``condition``."""
        return cls(
            predicate=lambda ctx: not condition.evaluate(ctx),
            description=f"NOT ({condition.description})",
        )

    def __and__(self, other: Condition) -> Condition:
        return Condition.AND(self, other)

    def __or__(self, other: Condition) -> Condition:
        return Condition.OR(self, other)

    def __invert__(self) -> Condition:
        return Condition.NOT(self)


def _default_false_condition() -> Condition:
    return Condition(predicate=lambda _ctx: False, description="default false")


async def _run_branch_stages(
    branch_name: str,
    branch_label: str,
    thought: str,
    stages: list[Stage],
    context: WorkflowContext,
    *,
    started_dt: datetime,
    started_mono: float,
    shared_circuit_breaker: CircuitBreaker | None,
    enable_retry: bool,
    enable_skip: bool,
    stage_runner: StageRunner | None,
) -> WorkflowStageResult:
    context.record_branch(branch_name, branch_label)
    selected_names = [s.name for s in stages]
    logger.info(
        "workflow.branch.selected stage=%s branch=%s stages=%s",
        branch_name,
        branch_label,
        selected_names,
    )
    sub_results: list[WorkflowStageResult] = []
    failure_error: str | None = None

    for sub_stage in stages:
        if stage_runner is not None:
            res = await stage_runner(sub_stage, context)
        else:
            res = await sub_stage.execute(
                context,
                shared_circuit_breaker=shared_circuit_breaker,
                enable_retry=enable_retry,
                enable_skip=enable_skip,
            )
        sub_results.append(res)
        if res.failed:
            failure_error = res.error or f"Branch sub-stage '{sub_stage.name}' failed"
            break

    elapsed = time.perf_counter() - started_mono
    _record_trajectory_branch(
        stage_name=branch_name,
        thought=thought,
        branch_label=branch_label,
        selected_stages=selected_names,
        duration_ms=elapsed * 1000.0,
        error=failure_error,
    )
    outcome = WorkflowStageResult(
        stage_name=branch_name,
        output={"branch": branch_label, "stages": selected_names},
        succeeded=failure_error is None,
        failed=failure_error is not None,
        error=failure_error,
        duration_seconds=elapsed,
        started_at=started_dt,
        completed_at=datetime.now(UTC),
        branch_taken=branch_label,
        metadata={"branch_results": sub_results, "selected_stages": selected_names},
    )
    context.record_result(outcome)
    return outcome


@dataclass(eq=False)
class BranchStage(Stage):
    """If-then-else stage selecting ``then_stages`` or ``else_stages`` dynamically."""

    condition: Condition = field(default_factory=_default_false_condition)
    then_stages: list[Stage] = field(default_factory=list)
    else_stages: list[Stage] = field(default_factory=list)

    async def execute(
        self,
        context: WorkflowContext,
        *,
        shared_circuit_breaker: CircuitBreaker | None = None,
        enable_retry: bool = True,
        enable_skip: bool = True,
        stage_runner: StageRunner | None = None,
    ) -> WorkflowStageResult:
        """Evaluate ``condition`` and execute the matching branch stages."""
        if enable_skip and self.skip_policy is not None and self.skip_policy.should_skip(context):
            return await super().execute(context, enable_skip=True)
        started_dt = datetime.now(UTC)
        started_mono = time.perf_counter()
        matched = self.condition.evaluate(context)
        branch_label = "then" if matched else "else"
        chosen = list(self.then_stages if matched else self.else_stages)
        return await _run_branch_stages(
            branch_name=self.name,
            branch_label=branch_label,
            thought=f"{self.condition.description} -> {matched}",
            stages=chosen,
            context=context,
            started_dt=started_dt,
            started_mono=started_mono,
            shared_circuit_breaker=shared_circuit_breaker,
            enable_retry=enable_retry,
            enable_skip=enable_skip,
            stage_runner=stage_runner,
        )


@dataclass(eq=False)
class ChoiceStage(Stage):
    """Multi-way switch/case stage executing the first matching branch or ``default_stages``."""

    choices: list[tuple[Condition, list[Stage]]] = field(default_factory=list)
    default_stages: list[Stage] = field(default_factory=list)

    async def execute(
        self,
        context: WorkflowContext,
        *,
        shared_circuit_breaker: CircuitBreaker | None = None,
        enable_retry: bool = True,
        enable_skip: bool = True,
        stage_runner: StageRunner | None = None,
    ) -> WorkflowStageResult:
        """Evaluate ``choices`` sequentially and execute the first match or fallback branch."""
        if enable_skip and self.skip_policy is not None and self.skip_policy.should_skip(context):
            return await super().execute(context, enable_skip=True)
        started_dt = datetime.now(UTC)
        started_mono = time.perf_counter()
        branch_label = "default"
        thought = "No choice condition matched; selecting default branch"
        chosen = list(self.default_stages)

        for idx, (cond, stages) in enumerate(self.choices):
            if cond.evaluate(context):
                branch_label = f"choice_{idx}:{cond.description}"
                thought = f"Matched choice {idx}: {cond.description}"
                chosen = list(stages)
                break

        return await _run_branch_stages(
            branch_name=self.name,
            branch_label=branch_label,
            thought=thought,
            stages=chosen,
            context=context,
            started_dt=started_dt,
            started_mono=started_mono,
            shared_circuit_breaker=shared_circuit_breaker,
            enable_retry=enable_retry,
            enable_skip=enable_skip,
            stage_runner=stage_runner,
        )


# ---------------------------------------------------------------------------
# Built-in reusable condition predicates (FR-1.6)
# ---------------------------------------------------------------------------


def result_contains(stage_name: str, substring: str) -> Condition:
    """Match when ``str(context.stage_results[stage_name].output)`` contains ``substring``."""

    def _pred(ctx: WorkflowContext) -> bool:
        res = ctx.get_result(stage_name)
        if res is None or res.output is None:
            return False
        if isinstance(res.output, (dict, list, tuple, set)):
            return substring in str(res.output)
        return substring in str(res.output)

    return Condition(
        predicate=_pred,
        description=f"result of '{stage_name}' contains {substring!r}",
    )


def result_equals(stage_name: str, expected: Any) -> Condition:
    """Match when ``stage_name`` completed with ``output == expected``."""

    def _pred(ctx: WorkflowContext) -> bool:
        res = ctx.get_result(stage_name)
        return res is not None and bool(res.output == expected)

    return Condition(
        predicate=_pred,
        description=f"result of '{stage_name}' == {expected!r}",
    )


def metadata_equals(key: str, value: Any) -> Condition:
    """Match when ``context.metadata[key] == value``."""
    return Condition(
        predicate=lambda ctx: bool(ctx.get_metadata(key) == value),
        description=f"metadata['{key}'] == {value!r}",
    )


def metadata_in(key: str, allowed: Collection[Any]) -> Condition:
    """Match when ``context.metadata[key]`` is present in ``allowed``."""
    allowed_tuple = tuple(allowed)
    return Condition(
        predicate=lambda ctx: ctx.get_metadata(key) in allowed_tuple,
        description=f"metadata['{key}'] in {list(allowed_tuple)!r}",
    )


def metadata_truthy(key: str) -> Condition:
    """Match when ``bool(context.metadata.get(key))`` is ``True``."""
    return Condition(
        predicate=lambda ctx: bool(ctx.get_metadata(key)),
        description=f"metadata['{key}'] is truthy",
    )


def input_equals(key: str, value: Any) -> Condition:
    """Match when ``context.inputs.get(key) == value``."""
    return Condition(
        predicate=lambda ctx: bool(ctx.inputs.get(key) == value),
        description=f"inputs['{key}'] == {value!r}",
    )


def previous_stage_succeeded(stage_name: str) -> Condition:
    """Match when ``stage_name`` recorded a successful execution."""

    def _pred(ctx: WorkflowContext) -> bool:
        res = ctx.get_result(stage_name)
        return res is not None and res.succeeded

    return Condition(
        predicate=_pred,
        description=f"stage '{stage_name}' succeeded",
    )


def previous_stage_failed(stage_name: str) -> Condition:
    """Match when ``stage_name`` recorded a failed execution."""

    def _pred(ctx: WorkflowContext) -> bool:
        res = ctx.get_result(stage_name)
        return res is not None and res.failed

    return Condition(
        predicate=_pred,
        description=f"stage '{stage_name}' failed",
    )


def stage_was_skipped(stage_name: str) -> Condition:
    """Match when ``stage_name`` was skipped."""

    def _pred(ctx: WorkflowContext) -> bool:
        res = ctx.get_result(stage_name)
        return res is not None and res.skipped

    return Condition(
        predicate=_pred,
        description=f"stage '{stage_name}' was skipped",
    )


def always_true(description: str = "always true") -> Condition:
    """Unconditionally returning ``True``."""
    return Condition(predicate=lambda _ctx: True, description=description)


def always_false(description: str = "always false") -> Condition:
    """Unconditionally returning ``False``."""
    return Condition(predicate=lambda _ctx: False, description=description)


__all__ = [
    "BranchStage",
    "ChoiceStage",
    "Condition",
    "StageRunner",
    "always_false",
    "always_true",
    "input_equals",
    "metadata_equals",
    "metadata_in",
    "metadata_truthy",
    "previous_stage_failed",
    "previous_stage_succeeded",
    "result_contains",
    "result_equals",
    "stage_was_skipped",
]
