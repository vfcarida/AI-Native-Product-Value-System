"""Sequential orchestration-based Saga coordinator with LIFO compensation (W5-01 / ADR-009)."""

from __future__ import annotations

import asyncio
import inspect
import logging
import os
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from product_value_system.orchestrator.compensation_registry import CompensationRegistry
from product_value_system.orchestrator.idempotency import (
    DEFAULT_MAX_CACHE_SIZE,
    DEFAULT_TTL_SECONDS,
    IdempotencyStore,
)
from product_value_system.orchestrator.saga_exceptions import (
    SagaCompensationError,
    SagaFailedError,
    SagaPersistenceError,
    SagaRecoveryError,
    SagaStateTransitionError,
    SagaStepTimeoutError,
    TransientSagaError,
)
from product_value_system.orchestrator.saga_persistence import (
    InMemorySagaPersistence,
    SagaHistory,
    SagaPersistence,
    SagaStepRecord,
)
from product_value_system.orchestrator.saga_state_machine import (
    RecoveryStrategy,
    SagaState,
    SagaStateMachine,
    SagaStep,
    StepStatus,
)

logger = logging.getLogger(__name__)

SAGA_ENABLED_ENV_VAR = "SAGA_ENABLED"
_TRUTHY_ENV_VALUES = frozenset({"1", "true", "yes", "on"})
_TRANSIENT_EXCEPTIONS: tuple[type[BaseException], ...] = (
    TransientSagaError,
    TimeoutError,
    ConnectionError,
    OSError,
)


def is_saga_enabled(
    explicit: bool | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> bool:
    """Return whether opt-in Wave 5 saga execution is enabled (defaults to ``False``)."""
    if explicit is not None:
        return bool(explicit)
    source = os.environ if env is None else env
    raw = source.get(SAGA_ENABLED_ENV_VAR, "")
    return raw.strip().lower() in _TRUTHY_ENV_VALUES


def is_transient_error(exc: BaseException) -> bool:
    """Return ``True`` for transient errors eligible for forward retry in mixed mode."""
    return isinstance(exc, _TRANSIENT_EXCEPTIONS)


def _start_span(
    enabled: bool,
    name: str,
    attributes: Mapping[str, Any] | None = None,
) -> AbstractContextManager[Any]:
    if not enabled:
        return nullcontext()
    try:
        from opentelemetry import trace
    except ImportError:
        return nullcontext()
    tracer = trace.get_tracer("product_value_system.orchestrator.saga")
    return cast(
        AbstractContextManager[Any],
        tracer.start_as_current_span(name, attributes=dict(attributes or {})),
    )


async def _invoke_forward(fn: Callable[..., Any], outputs: dict[str, Any]) -> Any:
    sig = inspect.signature(fn)
    params = list(sig.parameters.values())
    required_pos = [
        p
        for p in params
        if p.kind in {inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD}
        and p.default is inspect.Parameter.empty
    ]
    res = fn(dict(outputs)) if len(required_pos) >= 1 else fn()
    return await res if inspect.isawaitable(res) else res


async def _invoke_compensation(fn: Callable[..., Any], payload: Any) -> Any:
    sig = inspect.signature(fn)
    params = list(sig.parameters.values())
    positional = [
        p
        for p in params
        if p.kind in {inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD}
    ]
    has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params)
    accepts_payload = (
        has_varargs
        or any(p.default is inspect.Parameter.empty for p in positional)
        or (len(positional) == 1 and positional[0].default is None)
    )
    res = fn(payload) if accepts_payload else fn()
    return await res if inspect.isawaitable(res) else res


def _callable_label(fn: Callable[..., Any] | None) -> str | None:
    if fn is None:
        return None
    qual = getattr(fn, "__qualname__", None) or getattr(fn, "__name__", None)
    return str(qual) if qual else type(fn).__name__


@dataclass(slots=True)
class SagaResult:
    """Structured outcome returned when a saga executes to completion."""

    saga_id: str
    status: SagaState
    outputs: dict[str, Any] = field(default_factory=dict)
    step_results: list[Any] = field(default_factory=list)
    compensations_executed: int = 0
    compensated_steps: list[str] = field(default_factory=list)
    duration_ms: float = 0.0
    from_cache: bool = False
    degraded_mode: bool = False
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize outcome metadata into a JSON-compatible dictionary."""
        return {
            "saga_id": self.saga_id,
            "status": self.status.value,
            "outputs": dict(self.outputs),
            "step_results": list(self.step_results),
            "compensations_executed": self.compensations_executed,
            "compensated_steps": list(self.compensated_steps),
            "duration_ms": self.duration_ms,
            "from_cache": self.from_cache,
            "degraded_mode": self.degraded_mode,
            "error": self.error,
        }


@dataclass(frozen=True, slots=True)
class SagaStatus:
    """Point-in-time status snapshot for a persisted saga instance."""

    saga_id: str
    status: SagaState
    version: int
    completed_steps: list[str]
    failed_step: str | None
    error: str | None
    started_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class SagaMetricsSnapshot:
    """Immutable snapshot of coordinator counters and derived reliability ratios."""

    started: int = 0
    completed: int = 0
    compensated: int = 0
    failed: int = 0
    abandoned: int = 0
    compensation_attempts: int = 0
    compensation_failures: int = 0

    @property
    def success_rate(self) -> float:
        """Return the success rate attribute for ``SagaMetricsSnapshot``.

        Returns:
            float: Computed result of ``success_rate``.
        """
        return (self.completed / self.started) if self.started > 0 else 1.0

    @property
    def compensation_rate(self) -> float:
        """Return the compensation rate attribute for ``SagaMetricsSnapshot``.

        Returns:
            float: Computed result of ``compensation_rate``.
        """
        return (self.compensated / self.started) if self.started > 0 else 0.0

    @property
    def compensation_failure_rate(self) -> float:
        """Return the compensation failure rate attribute for ``SagaMetricsSnapshot``.

        Returns:
            float: Computed result of ``compensation_failure_rate``.
        """
        if self.compensation_attempts == 0:
            return 0.0
        return self.compensation_failures / self.compensation_attempts

    def to_dict(self) -> dict[str, float | int]:
        """Return counters and derived rates as a flat mapping."""
        return {
            "started": self.started,
            "completed": self.completed,
            "compensated": self.compensated,
            "failed": self.failed,
            "abandoned": self.abandoned,
            "compensation_attempts": self.compensation_attempts,
            "compensation_failures": self.compensation_failures,
            "success_rate": self.success_rate,
            "compensation_rate": self.compensation_rate,
            "compensation_failure_rate": self.compensation_failure_rate,
        }


class SagaCoordinator:
    """Orchestrates sequential saga steps with durable checkpoints and LIFO rollback."""

    def __init__(
        self,
        persistence: SagaPersistence | None = None,
        registry: CompensationRegistry | None = None,
        recovery_strategy: RecoveryStrategy = RecoveryStrategy.BACKWARD,
        *,
        idempotency_store: IdempotencyStore | None = None,
        compensation_retry_attempts: int = 3,
        compensation_backoff_multiplier: float = 2.0,
        compensation_initial_delay_ms: float = 10.0,
        default_retry_attempts: int = 3,
        forward_retry_delay_ms: float = 5.0,
        default_step_timeout_seconds: float | None = None,
        idempotency_enabled: bool = True,
        idempotency_ttl_seconds: float = DEFAULT_TTL_SECONDS,
        degraded_mode: bool = False,
        trace_integration: bool = True,
        telemetry_client: Any | None = None,
    ) -> None:
        if compensation_retry_attempts < 1:
            raise ValueError("compensation_retry_attempts must be >= 1")
        if default_retry_attempts < 1:
            raise ValueError("default_retry_attempts must be >= 1")
        if compensation_backoff_multiplier < 1.0:
            raise ValueError("compensation_backoff_multiplier must be >= 1.0")
        if compensation_initial_delay_ms < 0.0 or forward_retry_delay_ms < 0.0:
            raise ValueError("retry initial delays must be >= 0")

        self.persistence: SagaPersistence = persistence or InMemorySagaPersistence()
        self.idempotency_store = idempotency_store or IdempotencyStore(
            max_cache_size=DEFAULT_MAX_CACHE_SIZE,
            default_ttl_seconds=idempotency_ttl_seconds,
        )
        if registry is None:
            default_registry = CompensationRegistry(idempotency_store=self.idempotency_store)
            default_registry.register_builtin_compensations()
            self.registry = default_registry
        else:
            self.registry = registry

        self.recovery_strategy = recovery_strategy
        self.compensation_retry_attempts = int(compensation_retry_attempts)
        self.compensation_backoff_multiplier = float(compensation_backoff_multiplier)
        self.compensation_initial_delay_ms = float(compensation_initial_delay_ms)
        self.default_retry_attempts = int(default_retry_attempts)
        self.forward_retry_delay_ms = float(forward_retry_delay_ms)
        self.default_step_timeout_seconds = default_step_timeout_seconds
        self.idempotency_enabled = bool(idempotency_enabled)
        self.idempotency_ttl_seconds = float(idempotency_ttl_seconds)
        self.degraded_mode = bool(degraded_mode)
        self.trace_integration = bool(trace_integration)
        self.telemetry_client = telemetry_client

        self._lock = threading.RLock()
        self._registered_steps: dict[str, list[SagaStep]] = {}
        self._fallback_persistence = InMemorySagaPersistence()
        self._degraded_saga_ids: set[str] = set()
        self._counters: dict[str, int] = {
            "started": 0,
            "completed": 0,
            "compensated": 0,
            "failed": 0,
            "abandoned": 0,
            "compensation_attempts": 0,
            "compensation_failures": 0,
        }

    def _inc(self, name: str, delta: int = 1) -> None:
        with self._lock:
            self._counters[name] = self._counters.get(name, 0) + delta
        if self.telemetry_client is not None:
            recorder = getattr(self.telemetry_client, "record_metric", None)
            if callable(recorder):
                try:
                    recorder(f"saga.{name}", delta)
                except Exception:  # pragma: no cover - defensive telemetry isolation
                    logger.debug("saga.telemetry_error metric=%s", name, exc_info=True)

    def _record_duration(self, metric_name: str, duration_ms: float, saga_id: str) -> None:
        if self.telemetry_client is not None:
            recorder = getattr(self.telemetry_client, "record_metric", None)
            if callable(recorder):
                try:
                    recorder(metric_name, duration_ms, {"saga_id": saga_id})
                except TypeError:
                    try:
                        recorder(metric_name, duration_ms)
                    except Exception:  # pragma: no cover
                        pass
                except Exception:  # pragma: no cover
                    pass

    def get_metrics(self) -> SagaMetricsSnapshot:
        """Return a thread-safe snapshot of coordinator execution metrics."""
        with self._lock:
            return SagaMetricsSnapshot(**self._counters)

    def register_saga_definition(self, saga_id: str, steps: Sequence[SagaStep]) -> None:
        """Associate step callables with ``saga_id`` for compensation or post-restart recovery."""
        if not saga_id or not saga_id.strip():
            raise ValueError("saga_id must be non-empty")
        with self._lock:
            self._registered_steps[saga_id] = list(steps)

    def get_registered_steps(self, saga_id: str) -> list[SagaStep] | None:
        """Return a copy of registered step definitions for ``saga_id``, if any."""
        with self._lock:
            stored = self._registered_steps.get(saga_id)
            return list(stored) if stored is not None else None

    async def _select_store(self, saga_id: str) -> tuple[SagaPersistence, bool]:
        with self._lock:
            if saga_id in self._degraded_saga_ids:
                return self._fallback_persistence, True

        try:
            if not self.persistence._initialized and not self.persistence._closed:
                await self.persistence.initialize()
            healthy = await self.persistence.health_check()
            if not healthy:
                raise SagaPersistenceError(
                    f"[{self.persistence.storage_type}] Persistence health check returned False"
                )
            return self.persistence, False
        except Exception as exc:
            if not self.degraded_mode:
                if isinstance(exc, SagaPersistenceError):
                    raise
                raise SagaPersistenceError(f"Saga persistence unavailable: {exc}") from exc
            logger.warning(
                "saga.degraded_mode saga_id=%s reason=%s falling back to in-memory store",
                saga_id,
                exc,
            )
            with self._lock:
                self._degraded_saga_ids.add(saga_id)
            return self._fallback_persistence, True

    async def sync_degraded_sagas(self) -> int:
        """Flush sagas recorded in the degraded in-memory fallback back to primary persistence."""
        if not self.persistence._initialized and not self.persistence._closed:
            await self.persistence.initialize()
        if not await self.persistence.health_check():
            return 0
        with self._lock:
            pending_ids = sorted(self._degraded_saga_ids)
        synced = 0
        for sid in pending_ids:
            history = await self._fallback_persistence.get_saga_history(sid)
            try:
                await self.persistence.get_saga(sid)
            except Exception:
                await self.persistence.create_saga(
                    sid,
                    metadata=history.saga.metadata,
                    started_at=history.saga.started_at,
                )
            for rec in history.steps:
                await self.persistence.checkpoint_step(
                    sid,
                    rec.step_number,
                    {
                        "step_id": rec.step_id,
                        "action": rec.action,
                        "compensation": rec.compensation,
                        "retries": rec.retries,
                        "duration_ms": rec.duration_ms,
                        "started_at": rec.started_at,
                        "completed_at": rec.completed_at,
                        "metadata": rec.metadata,
                    },
                    rec.result,
                    status=rec.status,
                    error=rec.error,
                )
            await self.persistence.update_saga_status(
                sid,
                history.saga.status,
                error=history.saga.error,
            )
            with self._lock:
                self._degraded_saga_ids.discard(sid)
            synced += 1
        return synced

    def _resolve_step_compensator(
        self,
        step: SagaStep,
    ) -> tuple[Callable[[], Any] | None, str | None]:
        if step.compensation_action is not None:
            payload = step.metadata.get("compensation_context", step.result)
            fn = step.compensation_action
            return (lambda: _invoke_compensation(fn, payload)), _callable_label(fn)

        if step.action_type:
            if not self.registry.is_reversible(step.action_type):
                logger.debug(
                    "saga.step.non_reversible step_id=%s action_type=%s skipping rollback",
                    step.step_id,
                    step.action_type,
                )
                return None, None
            handler = self.registry.get_compensation(step.action_type)
            if handler is not None:
                payload = step.metadata.get("compensation_context", step.result)
                action_type = step.action_type
                return (
                    lambda: self.registry.execute_compensation(action_type, payload),
                    action_type,
                )
        return None, None

    def _should_retry_forward(
        self,
        strategy: RecoveryStrategy,
        exc: BaseException,
        attempt: int,
        max_attempts: int,
    ) -> bool:
        if attempt >= max_attempts:
            return False
        if strategy == RecoveryStrategy.FORWARD:
            return True
        if strategy == RecoveryStrategy.MIXED:
            return is_transient_error(exc)
        return False

    async def _run_step_forward(
        self,
        saga_id: str,
        step: SagaStep,
        outputs: dict[str, Any],
        timeout: float | None,
    ) -> Any:
        with _start_span(
            self.trace_integration,
            f"saga.step.{step.step_id}",
            {"saga.id": saga_id, "saga.step_id": step.step_id},
        ):
            coro = _invoke_forward(step.forward_action, outputs)
            if timeout is not None:
                try:
                    return await asyncio.wait_for(coro, timeout=timeout)
                except TimeoutError as exc:
                    raise SagaStepTimeoutError(
                        f"Saga '{saga_id}' step '{step.step_id}' timed out after {timeout}s"
                    ) from exc
            return await coro

    def _build_step_data(self, step: SagaStep) -> dict[str, Any]:
        comp_label = _callable_label(step.compensation_action) or (
            step.action_type
            if step.action_type and self.registry.has_compensation(step.action_type)
            else None
        )
        meta = dict(step.metadata)
        if step.action_type:
            meta.setdefault("action_type", step.action_type)
        if step.idempotency_key:
            meta.setdefault("idempotency_key", step.idempotency_key)
        return {
            "step_id": step.step_id,
            "action": step.action_type or _callable_label(step.forward_action) or step.step_id,
            "compensation": comp_label,
            "retries": step.retries,
            "duration_ms": step.duration_ms,
            "started_at": step.started_at,
            "completed_at": step.completed_at,
            "metadata": meta,
        }

    async def _run_compensations(
        self,
        saga_id: str,
        store: SagaPersistence,
        stack: list[tuple[int, SagaStep]],
        *,
        reason: str,
        already_compensated: set[int] | None = None,
    ) -> list[str]:
        skip_nums = set(already_compensated or ())
        compensated: list[str] = []
        failed: dict[str, str] = {}

        with _start_span(
            self.trace_integration,
            "saga.compensate",
            {"saga.id": saga_id, "saga.compensation_depth": len(stack), "saga.reason": reason},
        ):
            for step_number, step in reversed(stack):
                if step_number in skip_nums:
                    continue
                comp_key = f"comp:{saga_id}:{step_number}:{step.step_id}"
                if self.idempotency_enabled and self.idempotency_store.contains(comp_key):
                    step.status = StepStatus.COMPENSATED
                    await store.update_step_status(saga_id, step_number, StepStatus.COMPENSATED)
                    continue

                invoker, _label = self._resolve_step_compensator(step)
                if invoker is None:
                    continue

                step.compensation_reason = reason
                step.status = StepStatus.COMPENSATING
                await store.update_step_status(saga_id, step_number, StepStatus.COMPENSATING)

                last_exc: Exception | None = None
                for attempt in range(1, self.compensation_retry_attempts + 1):
                    self._inc("compensation_attempts")
                    try:
                        with _start_span(
                            self.trace_integration,
                            f"saga.compensate.{step.step_id}",
                            {
                                "saga.id": saga_id,
                                "saga.step_id": step.step_id,
                                "saga.attempt": attempt,
                            },
                        ):
                            raw = invoker()
                            if inspect.isawaitable(raw):
                                await raw
                        last_exc = None
                        break
                    except Exception as exc:
                        last_exc = exc
                        self._inc("compensation_failures")
                        logger.warning(
                            "saga.compensation.retry saga_id=%s step_id=%s attempt=%d/%d error=%s",
                            saga_id,
                            step.step_id,
                            attempt,
                            self.compensation_retry_attempts,
                            exc,
                        )
                        if attempt < self.compensation_retry_attempts:
                            delay_s = (self.compensation_initial_delay_ms / 1000.0) * (
                                self.compensation_backoff_multiplier ** (attempt - 1)
                            )
                            if delay_s > 0.0:
                                await asyncio.sleep(delay_s)

                if last_exc is None:
                    step.status = StepStatus.COMPENSATED
                    await store.update_step_status(saga_id, step_number, StepStatus.COMPENSATED)
                    if self.idempotency_enabled:
                        self.idempotency_store.set(
                            comp_key,
                            {"step_id": step.step_id, "compensated": True},
                            ttl_seconds=self.idempotency_ttl_seconds,
                        )
                    compensated.append(step.step_id)
                else:
                    step.status = StepStatus.COMPENSATION_FAILED
                    step.error = str(last_exc)
                    await store.update_step_status(
                        saga_id,
                        step_number,
                        StepStatus.COMPENSATION_FAILED,
                        error=str(last_exc),
                    )
                    failed[step.step_id] = str(last_exc)

        if failed:
            msg = (
                f"Saga '{saga_id}' compensation exhausted retries for steps: "
                f"{', '.join(sorted(failed.keys()))}"
            )
            logger.critical("saga.abandoned saga_id=%s failed=%s", saga_id, failed)
            await store.update_saga_status(saga_id, SagaState.ABANDONED, error=msg)
            self._inc("abandoned")
            raise SagaCompensationError(
                msg,
                saga_id=saga_id,
                failed_compensations=failed,
                compensated_steps=compensated,
            )

        return compensated

    async def execute_saga(
        self,
        saga_id: str,
        steps: Sequence[SagaStep],
        timeout_per_step: float | None = None,
        *,
        retry_attempts: int | None = None,
        recovery_strategy: RecoveryStrategy | None = None,
        metadata: Mapping[str, Any] | None = None,
        resume: bool = False,
    ) -> SagaResult:
        """Execute ``steps`` sequentially with atomic checkpoints and automatic compensation."""
        if not saga_id or not saga_id.strip():
            raise ValueError("saga_id must be a non-empty string")
        step_list = list(steps)
        strategy = recovery_strategy or self.recovery_strategy
        timeout = (
            self.default_step_timeout_seconds if timeout_per_step is None else timeout_per_step
        )
        max_attempts = (
            self.default_retry_attempts if retry_attempts is None else int(retry_attempts)
        )
        if max_attempts < 1:
            raise ValueError("retry_attempts must be >= 1")

        idem_key = f"saga:{saga_id}"
        if self.idempotency_enabled and not resume:
            hit, cached = self.idempotency_store.get(idem_key)
            if hit and isinstance(cached, Mapping):
                return SagaResult(
                    saga_id=saga_id,
                    status=SagaState(str(cached.get("status", SagaState.COMPLETED.value))),
                    outputs=dict(cached.get("outputs", {})),
                    step_results=list(cached.get("step_results", [])),
                    duration_ms=float(cached.get("duration_ms", 0.0)),
                    from_cache=True,
                )

        self.register_saga_definition(saga_id, step_list)
        store, active_degraded = await self._select_store(saga_id)
        started_mono = time.perf_counter()
        existing_steps: dict[int, SagaStepRecord] = {}
        already_compensated: set[int] = set()

        with _start_span(
            self.trace_integration,
            "saga.execute",
            {
                "saga.id": saga_id,
                "saga.step_count": len(step_list),
                "saga.recovery_strategy": strategy.value,
                "saga.resume": resume,
            },
        ):
            if resume:
                history = await store.get_saga_history(saga_id)
                if history.saga.status == SagaState.COMPLETED:
                    outputs_done = {
                        rec.step_id: rec.result
                        for rec in history.steps
                        if rec.status == StepStatus.COMPLETED
                    }
                    results_done = [
                        rec.result for rec in history.steps if rec.status == StepStatus.COMPLETED
                    ]
                    return SagaResult(
                        saga_id=saga_id,
                        status=SagaState.COMPLETED,
                        outputs=outputs_done,
                        step_results=results_done,
                        from_cache=True,
                        degraded_mode=active_degraded,
                    )
                if history.saga.status == SagaState.COMPENSATED:
                    raise SagaFailedError(
                        f"Saga '{saga_id}' has already been compensated",
                        saga_id=saga_id,
                    )
                sm = SagaStateMachine(saga_id=saga_id, initial_state=history.saga.status)
                sm.transition_to(SagaState.RUNNING, reason="resume_saga")
                if history.saga.status != SagaState.RUNNING:
                    await store.update_saga_status(saga_id, SagaState.RUNNING)
                for rec in history.steps:
                    existing_steps[rec.step_number] = rec
                    if rec.status == StepStatus.COMPENSATED:
                        already_compensated.add(rec.step_number)
            else:
                sm = SagaStateMachine(saga_id=saga_id, initial_state=SagaState.PENDING)
                try:
                    await store.create_saga(saga_id, metadata=metadata)
                    sm.transition_to(SagaState.RUNNING, reason="start_saga")
                    await store.update_saga_status(saga_id, SagaState.RUNNING)
                except Exception as exc:
                    if self.degraded_mode and not active_degraded:
                        logger.warning(
                            "saga.degraded_mode.create_fallback saga_id=%s error=%s",
                            saga_id,
                            exc,
                        )
                        with self._lock:
                            self._degraded_saga_ids.add(saga_id)
                        store = self._fallback_persistence
                        active_degraded = True
                        await store.create_saga(saga_id, metadata=metadata)
                        sm.transition_to(SagaState.RUNNING, reason="start_saga_degraded")
                        await store.update_saga_status(saga_id, SagaState.RUNNING)
                    else:
                        raise
                self._inc("started")

            outputs: dict[str, Any] = {}
            step_results: list[Any] = []
            executed_stack: list[tuple[int, SagaStep]] = []

            for idx, step in enumerate(step_list, start=1):
                prior = existing_steps.get(idx)
                if resume and prior is not None and prior.status == StepStatus.COMPLETED:
                    step.status = StepStatus.COMPLETED
                    step.result = prior.result
                    outputs[step.step_id] = prior.result
                    step_results.append(prior.result)
                    sm.push_compensation(step)
                    executed_stack.append((idx, step))
                    continue

                step.started_at = datetime.now(UTC)
                step.status = StepStatus.RUNNING
                step_mono = time.perf_counter()
                step_exc: Exception | None = None
                value: Any = None

                for attempt in range(1, max_attempts + 1):
                    step.retries = attempt - 1
                    try:
                        value = await self._run_step_forward(saga_id, step, outputs, timeout)
                        step_exc = None
                        break
                    except Exception as exc:
                        step_exc = exc
                        if self._should_retry_forward(strategy, exc, attempt, max_attempts):
                            logger.warning(
                                "saga.step.retry saga_id=%s step_id=%s attempt=%d/%d error=%s",
                                saga_id,
                                step.step_id,
                                attempt,
                                max_attempts,
                                exc,
                            )
                            delay_s = (self.forward_retry_delay_ms / 1000.0) * (
                                2.0 ** (attempt - 1)
                            )
                            if delay_s > 0.0:
                                await asyncio.sleep(delay_s)
                            continue
                        break

                step.completed_at = datetime.now(UTC)
                step.duration_ms = (time.perf_counter() - step_mono) * 1000.0

                if step_exc is not None:
                    step.status = StepStatus.FAILED
                    step.error = str(step_exc)
                    for remaining in step_list[idx:]:
                        remaining.status = StepStatus.SKIPPED
                    await store.checkpoint_step(
                        saga_id,
                        idx,
                        self._build_step_data(step),
                        None,
                        status=StepStatus.FAILED,
                        error=str(step_exc),
                    )
                    self._inc("failed")
                    sm.transition_to(SagaState.COMPENSATING, reason=f"step_failed:{step.step_id}")
                    await store.update_saga_status(
                        saga_id,
                        SagaState.COMPENSATING,
                        error=f"Step '{step.step_id}' failed: {step_exc}",
                    )
                    compensated = await self._run_compensations(
                        saga_id,
                        store,
                        executed_stack,
                        reason=f"step '{step.step_id}' failed: {step_exc}",
                        already_compensated=already_compensated,
                    )
                    sm.transition_to(SagaState.COMPENSATED, reason="compensation_complete")
                    await store.update_saga_status(saga_id, SagaState.COMPENSATED)
                    self._inc("compensated")
                    raise SagaFailedError(
                        f"Saga '{saga_id}' failed at step '{step.step_id}': {step_exc}",
                        saga_id=saga_id,
                        failed_step_id=step.step_id,
                        original_error=step_exc,
                        compensated_steps=compensated,
                    ) from step_exc

                step.status = StepStatus.COMPLETED
                step.result = value
                outputs[step.step_id] = value
                step_results.append(value)

                try:
                    await store.checkpoint_step(
                        saga_id,
                        idx,
                        self._build_step_data(step),
                        value,
                        status=StepStatus.COMPLETED,
                    )
                except Exception as cp_exc:
                    sm.push_compensation(step)
                    executed_stack.append((idx, step))
                    for remaining in step_list[idx:]:
                        remaining.status = StepStatus.SKIPPED
                    self._inc("failed")
                    cp_msg = f"Checkpoint failed at step '{step.step_id}': {cp_exc}"
                    sm.transition_to(SagaState.COMPENSATING, reason="checkpoint_failed")
                    await self._safe_update_status(store, saga_id, SagaState.COMPENSATING, cp_msg)
                    compensated = await self._run_compensations(
                        saga_id,
                        store,
                        executed_stack,
                        reason=cp_msg,
                        already_compensated=already_compensated,
                    )
                    sm.transition_to(SagaState.COMPENSATED, reason="compensation_complete")
                    await self._safe_update_status(store, saga_id, SagaState.COMPENSATED, cp_msg)
                    self._inc("compensated")
                    raise SagaFailedError(
                        f"Saga '{saga_id}' aborted: {cp_msg}",
                        saga_id=saga_id,
                        failed_step_id=step.step_id,
                        original_error=cp_exc,
                        compensated_steps=compensated,
                    ) from cp_exc

                sm.push_compensation(step)
                executed_stack.append((idx, step))

            sm.transition_to(SagaState.COMPLETED, reason="all_steps_completed")
            await store.update_saga_status(saga_id, SagaState.COMPLETED)
            self._inc("completed")
            duration_ms = (time.perf_counter() - started_mono) * 1000.0
            self._record_duration("saga.duration_ms", duration_ms, saga_id)
            result = SagaResult(
                saga_id=saga_id,
                status=SagaState.COMPLETED,
                outputs=outputs,
                step_results=step_results,
                duration_ms=duration_ms,
                degraded_mode=active_degraded,
            )
            if self.idempotency_enabled:
                self.idempotency_store.set(
                    idem_key,
                    {
                        "status": result.status.value,
                        "outputs": result.outputs,
                        "step_results": result.step_results,
                        "duration_ms": result.duration_ms,
                    },
                    ttl_seconds=self.idempotency_ttl_seconds,
                )
            return result

    async def start_saga(
        self,
        saga_id: str,
        steps: Sequence[SagaStep],
        timeout_per_step: float | None = None,
        **kwargs: Any,
    ) -> SagaResult:
        """Alias for :meth:`execute_saga` matching FR-2.8 naming."""
        return await self.execute_saga(
            saga_id,
            steps,
            timeout_per_step=timeout_per_step,
            **kwargs,
        )

    async def _safe_update_status(
        self,
        store: SagaPersistence,
        saga_id: str,
        status: SagaState,
        error: str | None = None,
    ) -> None:
        try:
            await store.update_saga_status(saga_id, status, error=error)
        except Exception as exc:
            logger.error(
                "saga.status_update_failed saga_id=%s status=%s error=%s",
                saga_id,
                status.value,
                exc,
            )

    def _hydrate_steps_from_history(
        self,
        saga_id: str,
        history: SagaHistory,
        explicit_steps: Sequence[SagaStep] | None,
    ) -> dict[int, SagaStep]:
        source = (
            list(explicit_steps)
            if explicit_steps is not None
            else self.get_registered_steps(saga_id)
        )
        mapping: dict[int, SagaStep] = {}
        if source is not None:
            for idx, step in enumerate(source, start=1):
                mapping[idx] = step
            return mapping

        def _uninvocable() -> None:  # pragma: no cover - hydration placeholder only
            raise SagaRecoveryError("Forward action unavailable during hydrated compensation")

        for rec in history.steps:
            action_type = rec.metadata.get("action_type") or rec.action
            has_reg = isinstance(action_type, str) and (
                self.registry.has_compensation(action_type)
                or not self.registry.is_reversible(action_type)
            )
            if rec.compensation is not None and not has_reg:
                raise SagaRecoveryError(
                    f"Saga '{saga_id}' step '{rec.step_id}' requires registered step callables "
                    f"for compensation '{rec.compensation}'"
                )
            mapping[rec.step_number] = SagaStep(
                step_id=rec.step_id,
                forward_action=_uninvocable,
                action_type=str(action_type) if has_reg else None,
                metadata=dict(rec.metadata),
                status=rec.status,
                result=rec.result,
            )
        return mapping

    async def compensate_saga(
        self,
        saga_id: str,
        *,
        steps: Sequence[SagaStep] | None = None,
        reason: str = "manual_compensation",
        force: bool = False,
    ) -> list[str]:
        """Manually or recovery-driven compensate all uncompensated completed steps in LIFO."""
        store, _ = await self._select_store(saga_id)
        history = await store.get_saga_history(saga_id)
        current = history.saga.status
        if current == SagaState.COMPENSATED and not force:
            return []
        if current == SagaState.COMPLETED and not force:
            raise SagaStateTransitionError(
                f"Cannot compensate completed saga '{saga_id}' without force=True"
            )

        sm = SagaStateMachine(saga_id=saga_id, initial_state=current)
        sm.transition_to(SagaState.COMPENSATING, reason=reason, force=force)
        if current != SagaState.COMPENSATING:
            await store.update_saga_status(saga_id, SagaState.COMPENSATING, error=reason)

        step_map = self._hydrate_steps_from_history(saga_id, history, steps)
        eligible = {StepStatus.COMPLETED, StepStatus.COMPENSATING, StepStatus.COMPENSATION_FAILED}
        already_compensated = {
            rec.step_number for rec in history.steps if rec.status == StepStatus.COMPENSATED
        }
        stack: list[tuple[int, SagaStep]] = []
        for rec in history.steps:
            if rec.status not in eligible:
                continue
            step = step_map.get(rec.step_number)
            if step is None:
                continue
            if step.result is None and rec.result is not None:
                step.result = rec.result
            stack.append((rec.step_number, step))

        compensated = await self._run_compensations(
            saga_id,
            store,
            stack,
            reason=reason,
            already_compensated=already_compensated,
        )
        sm.transition_to(SagaState.COMPENSATED, reason="compensation_complete", force=force)
        await store.update_saga_status(saga_id, SagaState.COMPENSATED)
        self._inc("compensated")
        return compensated

    async def get_status(self, saga_id: str) -> SagaStatus:
        """Query the persisted :class:`SagaStatus` snapshot for ``saga_id``."""
        history = await self.get_history(saga_id)
        completed = [rec.step_id for rec in history.steps if rec.status == StepStatus.COMPLETED]
        failed = next(
            (rec.step_id for rec in reversed(history.steps) if rec.status == StepStatus.FAILED),
            None,
        )
        saga = history.saga
        return SagaStatus(
            saga_id=saga.saga_id,
            status=saga.status,
            version=saga.version,
            completed_steps=completed,
            failed_step=failed,
            error=saga.error,
            started_at=saga.started_at,
            updated_at=saga.updated_at,
            completed_at=saga.completed_at,
        )

    async def get_saga_status(self, saga_id: str) -> SagaStatus:
        """Alias for :meth:`get_status` matching FR-2.8 naming."""
        return await self.get_status(saga_id)

    async def get_history(self, saga_id: str) -> SagaHistory:
        """Return the complete persisted :class:`SagaHistory` for ``saga_id``."""
        store, _ = await self._select_store(saga_id)
        return await store.get_saga_history(saga_id)

    @classmethod
    def from_config(
        cls,
        config_path: str | Path = "config/saga_configuration.yaml",
        *,
        registry: CompensationRegistry | None = None,
        persistence: SagaPersistence | None = None,
        pg_pool: Any | None = None,
        telemetry_client: Any | None = None,
        env: Mapping[str, str] | None = None,
    ) -> SagaCoordinator:
        """Instantiate a :class:`SagaCoordinator` from a strictly validated YAML contract."""
        from product_value_system.contracts.config_schemas import (
            SagaConfigurationConfigFile,
            validate_config_file,
        )

        validated = validate_config_file(
            config_path,
            schema=SagaConfigurationConfigFile,
            expand_env=True,
            strict_env=False,
            env=env,
        )
        assert isinstance(validated, SagaConfigurationConfigFile)
        cfg = validated.saga
        store = persistence or SagaPersistence(
            connection_string=cfg.persistence.connection_string,
            storage_type=cfg.persistence.storage_type,
            retention_days=cfg.persistence.retention_days,
            pg_pool=pg_pool,
        )
        idem = IdempotencyStore(
            max_cache_size=cfg.idempotency.max_cache_size,
            default_ttl_seconds=cfg.idempotency.ttl_seconds,
        )
        return cls(
            persistence=store,
            registry=registry,
            recovery_strategy=RecoveryStrategy(cfg.recovery_strategy),
            idempotency_store=idem,
            compensation_retry_attempts=cfg.compensation.max_retries,
            compensation_backoff_multiplier=cfg.compensation.backoff_multiplier,
            compensation_initial_delay_ms=cfg.compensation.initial_delay_ms,
            default_retry_attempts=cfg.default_retry_attempts,
            default_step_timeout_seconds=cfg.default_step_timeout_seconds,
            idempotency_enabled=cfg.idempotency.enabled,
            idempotency_ttl_seconds=cfg.idempotency.ttl_seconds,
            degraded_mode=cfg.persistence.degraded_mode,
            trace_integration=cfg.observability.trace_integration,
            telemetry_client=telemetry_client,
        )


async def execute_workflow_with_saga(
    coordinator: SagaCoordinator,
    saga_id: str,
    step_specs: Sequence[SagaStep | Mapping[str, Any] | Any],
    *,
    timeout_per_step: float | None = None,
    retry_attempts: int | None = None,
    recovery_strategy: RecoveryStrategy | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> SagaResult:
    """Wrap workflow step definitions (``SagaStep``, dicts, or objects) inside a managed saga."""
    steps: list[SagaStep] = []
    for idx, spec in enumerate(step_specs, start=1):
        if isinstance(spec, SagaStep):
            steps.append(spec)
            continue
        if isinstance(spec, Mapping):
            step_id = str(spec.get("step_id") or spec.get("name") or f"step-{idx}")
            action = spec.get("forward_action") or spec.get("action") or spec.get("execute")
            if not callable(action):
                raise TypeError(f"Workflow step '{step_id}' must provide a callable action")
            comp = spec.get("compensation_action") or spec.get("compensation")
            action_type = spec.get("action_type")
            meta = dict(spec.get("metadata") or {})
            steps.append(
                SagaStep(
                    step_id=step_id,
                    forward_action=action,
                    compensation_action=comp,
                    action_type=str(action_type) if action_type is not None else None,
                    metadata=meta,
                )
            )
            continue
        step_id = str(getattr(spec, "step_id", None) or getattr(spec, "name", f"step-{idx}"))
        action = (
            getattr(spec, "forward_action", None)
            or getattr(spec, "action", None)
            or getattr(spec, "execute", None)
        )
        if not callable(action):
            raise TypeError(f"Workflow step '{step_id}' must provide a callable execute/action")
        comp = getattr(spec, "compensation_action", None) or getattr(spec, "compensate", None)
        action_type = getattr(spec, "action_type", None)
        meta = dict(getattr(spec, "metadata", None) or {})
        steps.append(
            SagaStep(
                step_id=step_id,
                forward_action=action,
                compensation_action=comp,
                action_type=str(action_type) if action_type is not None else None,
                metadata=meta,
            )
        )
    return await coordinator.execute_saga(
        saga_id,
        steps,
        timeout_per_step=timeout_per_step,
        retry_attempts=retry_attempts,
        recovery_strategy=recovery_strategy,
        metadata=metadata,
    )


__all__ = [
    "SAGA_ENABLED_ENV_VAR",
    "SagaCoordinator",
    "SagaMetricsSnapshot",
    "SagaResult",
    "SagaStatus",
    "execute_workflow_with_saga",
    "is_saga_enabled",
    "is_transient_error",
]
