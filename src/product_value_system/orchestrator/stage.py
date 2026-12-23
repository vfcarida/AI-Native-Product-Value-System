"""Composable workflow Stage model integrating retry, skip, and timeout policies (W5-02)."""

from __future__ import annotations

import asyncio
import inspect
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from product_value_system.orchestrator.retry_policy import (
    CircuitBreaker,
    CircuitBreakerOpenError,
    RetryPolicy,
    SkipPolicy,
)
from product_value_system.orchestrator.workflow_result import (
    StageResult,
    WorkflowContext,
    WorkflowStageResult,
)

logger = logging.getLogger(__name__)


async def invoke_stage_callable(fn: Callable[..., Any], context: WorkflowContext) -> Any:
    """Invoke a sync or async stage callable, passing ``context`` only when accepted."""
    sig = inspect.signature(fn)
    params = list(sig.parameters.values())
    positional = [
        p
        for p in params
        if p.kind in {inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD}
    ]
    has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params)
    wants_context = (
        has_varargs
        or any(p.default is inspect.Parameter.empty for p in positional)
        or (len(positional) == 1 and positional[0].default is None)
    )
    raw = fn(context) if wants_context else fn()
    return await raw if inspect.isawaitable(raw) else raw


def _suggest_remediation(exc: BaseException) -> str:
    if isinstance(exc, CircuitBreakerOpenError):
        return "Inspect upstream failures, then wait for reset_timeout_seconds or call reset()."
    if isinstance(exc, TimeoutError):
        return "Increase stage timeout_seconds or optimize the underlying operation."
    if isinstance(exc, (ConnectionError, OSError)):
        return "Verify downstream network availability and configure exponential retry backoff."
    if isinstance(exc, (ValueError, TypeError, KeyError)):
        return "Validate stage input payload and upstream WorkflowContext metadata."
    return "Inspect the stage stack trace in structured logs and retry after resolving root cause."


@dataclass(eq=False)
class Stage:
    """Executable workflow stage with dependencies, tags, retry/skip policies, and timeout.

    Identity equality (``eq=False``) ensures stages remain safely hashable in sets and graph
    structures even when ``depends_on`` or ``metadata`` are modified dynamically at runtime.
    """

    name: str
    executor: Callable[..., Any] | None = None
    depends_on: list[str] = field(default_factory=list)
    tags: set[str] = field(default_factory=set)
    retry_policy: RetryPolicy | None = None
    skip_policy: SkipPolicy | None = None
    parallel_config: Any | None = None
    timeout_seconds: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    priority: str = "normal"
    estimated_duration: float = 0.0
    description: str = ""

    def __post_init__(self) -> None:
        if not self.name or not self.name.strip():
            raise ValueError("Stage.name must be a non-empty string")
        self.depends_on = list(self.depends_on)
        self.tags = set(self.tags)
        self.metadata = dict(self.metadata)

    def _build_skipped_result(
        self, context: WorkflowContext, started_dt: datetime, started_mono: float
    ) -> WorkflowStageResult:
        assert self.skip_policy is not None
        reason = self.skip_policy.skip_reason
        logger.info("workflow.stage.skipped stage=%s reason=%s", self.name, reason)
        skipped_res = WorkflowStageResult(
            stage_name=self.name,
            output=None,
            succeeded=False,
            failed=False,
            skipped=True,
            skip_reason=reason,
            duration_seconds=time.perf_counter() - started_mono,
            started_at=started_dt,
            completed_at=datetime.now(UTC),
            metadata={"skip_condition_type": self.skip_policy.condition_type.value},
        )
        context.record_event(
            "stage_skipped",
            self.name,
            reason=reason,
            condition_type=self.skip_policy.condition_type.value,
        )
        if context.get_result(self.name) is None:
            context.record_result(skipped_res)
        return skipped_res

    def _normalize_candidate(
        self,
        output: Any,
        *,
        attempt: int,
        retry_history: list[dict[str, Any]],
        started_dt: datetime,
        started_mono: float,
    ) -> WorkflowStageResult:
        if isinstance(output, WorkflowStageResult):
            candidate = output
            if not candidate.stage_name:
                candidate.stage_name = self.name
            candidate.retry_count = attempt - 1
            candidate.retry_history = list(retry_history)
            candidate.duration_seconds = time.perf_counter() - started_mono
            candidate.started_at = candidate.started_at or started_dt
            candidate.completed_at = datetime.now(UTC)
            return candidate
        return WorkflowStageResult(
            stage_name=self.name,
            output=output,
            succeeded=True,
            retry_count=attempt - 1,
            retry_history=list(retry_history),
            duration_seconds=time.perf_counter() - started_mono,
            started_at=started_dt,
            completed_at=datetime.now(UTC),
            metadata=dict(self.metadata),
        )

    def _finalize_candidate(
        self,
        candidate: WorkflowStageResult,
        *,
        context: WorkflowContext,
        policy: RetryPolicy | None,
        shared_circuit_breaker: CircuitBreaker | None,
    ) -> WorkflowStageResult:
        if candidate.succeeded:
            if policy is not None:
                policy.record_success()
            if shared_circuit_breaker is not None:
                shared_circuit_breaker.record_success()
            context.record_result(candidate)
            context.record_event(
                "stage_completed",
                self.name,
                duration_seconds=round(candidate.duration_seconds, 6),
                retry_count=candidate.retry_count,
            )
            return candidate
        if policy is not None:
            policy.record_failure()
        if shared_circuit_breaker is not None:
            shared_circuit_breaker.record_failure()
        context.record_result(candidate)
        context.record_event(
            "stage_failed",
            self.name,
            error=candidate.error,
            retry_count=candidate.retry_count,
        )
        return candidate

    async def _sleep_for_retry(
        self,
        *,
        context: WorkflowContext,
        retry_history: list[dict[str, Any]],
        attempt: int,
        max_attempts: int,
        attempt_ts: str,
        delay: float,
        outcome: str,
        exc: Exception | None = None,
    ) -> None:
        entry: dict[str, Any] = {
            "attempt": attempt,
            "timestamp": attempt_ts,
            "delay_seconds": delay,
            "outcome": outcome,
        }
        if exc is not None:
            entry["error"] = str(exc)
        retry_history.append(entry)
        logger.warning(
            "workflow.stage.retry stage=%s attempt=%d/%d delay_s=%.3f outcome=%s",
            self.name,
            attempt,
            max_attempts,
            delay,
            outcome,
        )
        event_kwargs: dict[str, Any] = {"attempt": attempt, "delay_seconds": delay}
        if exc is not None:
            event_kwargs["exception_type"] = type(exc).__name__
            event_kwargs["error"] = str(exc)
        else:
            event_kwargs["reason"] = outcome
        context.record_event("stage_retry", self.name, **event_kwargs)
        if delay > 0.0:
            await asyncio.sleep(delay)

    async def _handle_attempt_exception(
        self,
        exc: Exception,
        *,
        context: WorkflowContext,
        policy: RetryPolicy | None,
        shared_circuit_breaker: CircuitBreaker | None,
        attempt: int,
        max_attempts: int,
        attempt_ts: str,
        retry_history: list[dict[str, Any]],
        started_dt: datetime,
        started_mono: float,
    ) -> WorkflowStageResult | None:
        if policy is not None:
            policy.record_failure()
        try:
            can_retry = policy is not None and policy.should_retry(attempt, exc)
        except CircuitBreakerOpenError as cb_exc:
            retry_history.append(
                {
                    "attempt": attempt,
                    "timestamp": attempt_ts,
                    "delay_seconds": 0.0,
                    "outcome": f"circuit_open:{type(exc).__name__}",
                    "error": str(exc),
                }
            )
            if shared_circuit_breaker is not None:
                shared_circuit_breaker.record_failure()
            return self._build_failure(
                context=context,
                exc=cb_exc,
                attempts=attempt,
                retry_history=retry_history,
                started_dt=started_dt,
                started_mono=started_mono,
            )

        if can_retry and policy is not None:
            await self._sleep_for_retry(
                context=context,
                retry_history=retry_history,
                attempt=attempt,
                max_attempts=max_attempts,
                attempt_ts=attempt_ts,
                delay=policy.compute_delay(attempt),
                outcome=f"retry:{type(exc).__name__}",
                exc=exc,
            )
            return None

        if shared_circuit_breaker is not None:
            shared_circuit_breaker.record_failure()
        return self._build_failure(
            context=context,
            exc=exc,
            attempts=attempt,
            retry_history=retry_history,
            started_dt=started_dt,
            started_mono=started_mono,
        )

    def _ensure_circuits_closed(
        self, policy: RetryPolicy | None, shared_circuit_breaker: CircuitBreaker | None
    ) -> None:
        if shared_circuit_breaker is not None:
            shared_circuit_breaker.ensure_closed(self.name)
        if policy is not None and policy.circuit_breaker is not None:
            policy.circuit_breaker.ensure_closed(self.name)

    async def execute(
        self,
        context: WorkflowContext,
        *,
        shared_circuit_breaker: CircuitBreaker | None = None,
        enable_retry: bool = True,
        enable_skip: bool = True,
    ) -> WorkflowStageResult:
        """Run this stage under configured skip, circuit breaker, timeout, and retry rules."""
        started_dt = datetime.now(UTC)
        started_mono = time.perf_counter()

        if enable_skip and self.skip_policy is not None and self.skip_policy.should_skip(context):
            return self._build_skipped_result(context, started_dt, started_mono)

        policy = self.retry_policy if enable_retry else None
        max_attempts = policy.max_attempts if policy is not None else 1
        retry_history: list[dict[str, Any]] = []
        attempt = 0

        try:
            self._ensure_circuits_closed(policy, shared_circuit_breaker)
        except CircuitBreakerOpenError as cb_exc:
            return self._build_failure(
                context=context,
                exc=cb_exc,
                attempts=0,
                retry_history=retry_history,
                started_dt=started_dt,
                started_mono=started_mono,
            )

        while attempt < max_attempts:
            attempt += 1
            attempt_ts = datetime.now(UTC).isoformat().replace("+00:00", "Z")
            try:
                output = await self._invoke_once(context)
                candidate = self._normalize_candidate(
                    output,
                    attempt=attempt,
                    retry_history=retry_history,
                    started_dt=started_dt,
                    started_mono=started_mono,
                )
                if policy is not None and policy.should_retry_result(attempt, candidate):
                    await self._sleep_for_retry(
                        context=context,
                        retry_history=retry_history,
                        attempt=attempt,
                        max_attempts=max_attempts,
                        attempt_ts=attempt_ts,
                        delay=policy.compute_delay(attempt),
                        outcome="retry_predicate_matched",
                    )
                    continue
                return self._finalize_candidate(
                    candidate,
                    context=context,
                    policy=policy,
                    shared_circuit_breaker=shared_circuit_breaker,
                )
            except Exception as exc:
                failure = await self._handle_attempt_exception(
                    exc,
                    context=context,
                    policy=policy,
                    shared_circuit_breaker=shared_circuit_breaker,
                    attempt=attempt,
                    max_attempts=max_attempts,
                    attempt_ts=attempt_ts,
                    retry_history=retry_history,
                    started_dt=started_dt,
                    started_mono=started_mono,
                )
                if failure is not None:
                    return failure

        return self._build_failure(
            context=context,
            exc=RuntimeError("Retry loop exited without result"),
            attempts=attempt,
            retry_history=retry_history,
            started_dt=started_dt,
            started_mono=started_mono,
        )

    async def _invoke_once(self, context: WorkflowContext) -> Any:
        if self.executor is None:
            return None
        coro = invoke_stage_callable(self.executor, context)
        if self.timeout_seconds is not None:
            return await asyncio.wait_for(coro, timeout=self.timeout_seconds)
        return await coro

    def _build_failure(
        self,
        *,
        context: WorkflowContext,
        exc: BaseException,
        attempts: int,
        retry_history: list[dict[str, Any]],
        started_dt: datetime,
        started_mono: float,
    ) -> WorkflowStageResult:
        remediation = _suggest_remediation(exc)
        formatted = (
            f"Stage '{self.name}' failed after {attempts} attempt(s) "
            f"({type(exc).__name__}): {exc}. Remediation: {remediation}"
        )
        logger.error("workflow.stage.failed stage=%s error=%s", self.name, formatted)
        result = WorkflowStageResult(
            stage_name=self.name,
            output=None,
            succeeded=False,
            failed=True,
            error=formatted,
            exception_type=type(exc).__name__,
            retry_count=max(0, attempts - 1),
            retry_history=list(retry_history),
            duration_seconds=time.perf_counter() - started_mono,
            started_at=started_dt,
            completed_at=datetime.now(UTC),
            metadata={"remediation": remediation},
        )
        context.record_result(result)
        context.record_event(
            "stage_failed",
            self.name,
            exception_type=type(exc).__name__,
            error=formatted,
            retry_count=result.retry_count,
        )
        return result


__all__ = [
    "Stage",
    "StageResult",
    "invoke_stage_callable",
]
