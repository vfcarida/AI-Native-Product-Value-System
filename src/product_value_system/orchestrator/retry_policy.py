"""Configurable retry, backoff, circuit breaker, and skip policies (W5-02)."""

from __future__ import annotations

import logging
import random
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Literal

from product_value_system.orchestrator.workflow_result import WorkflowContext

logger = logging.getLogger(__name__)

BackoffCalculator = Callable[[int, float], float]
CircuitState = Literal["closed", "open", "half_open"]


class CircuitBreakerOpenError(RuntimeError):
    """Raised when execution or retry is blocked because the circuit breaker is open."""

    def __init__(
        self,
        message: str,
        *,
        failure_count: int = 0,
        threshold: int = 0,
        reset_timeout_seconds: float = 0.0,
    ) -> None:
        super().__init__(message)
        self.failure_count = failure_count
        self.threshold = threshold
        self.reset_timeout_seconds = reset_timeout_seconds


class BackoffStrategy(str, Enum):
    """Supported built-in backoff curves for stage retry scheduling."""

    CONSTANT = "constant"
    LINEAR = "linear"
    EXPONENTIAL = "exponential"
    EXPONENTIAL_JITTER = "exponential_jitter"


_CUSTOM_BACKOFF_REGISTRY: dict[str, BackoffCalculator] = {}
_REGISTRY_LOCK = threading.RLock()


def register_backoff_strategy(name: str, calculator: BackoffCalculator) -> None:
    """Register a custom ``calculator(attempt, base_delay_seconds) -> delay_seconds`` strategy."""
    key = name.strip().lower()
    if not key:
        raise ValueError("Backoff strategy name must be non-empty")
    if not callable(calculator):
        raise TypeError("Backoff calculator must be callable")
    with _REGISTRY_LOCK:
        _CUSTOM_BACKOFF_REGISTRY[key] = calculator


def unregister_backoff_strategy(name: str) -> bool:
    """Remove a previously registered custom backoff strategy."""
    with _REGISTRY_LOCK:
        return _CUSTOM_BACKOFF_REGISTRY.pop(name.strip().lower(), None) is not None


class CircuitBreaker:
    """Thread-safe consecutive-failure circuit breaker with timed half-open recovery."""

    def __init__(
        self,
        failure_threshold: int = 5,
        reset_timeout_seconds: float = 300.0,
    ) -> None:
        if failure_threshold < 1:
            logger.warning(
                "Invalid circuit_breaker failure_threshold=%r; falling back to default 5",
                failure_threshold,
            )
            failure_threshold = 5
        if reset_timeout_seconds < 0.0:
            logger.warning(
                "Invalid circuit_breaker reset_timeout_seconds=%r; falling back to default 300.0",
                reset_timeout_seconds,
            )
            reset_timeout_seconds = 300.0
        self.failure_threshold = int(failure_threshold)
        self.reset_timeout_seconds = float(reset_timeout_seconds)
        self._lock = threading.RLock()
        self._consecutive_failures = 0
        self._opened_at: float | None = None

    @property
    def consecutive_failures(self) -> int:
        """Return the consecutive failures attribute for ``CircuitBreaker``.

        Returns:
            int: Computed result of ``consecutive_failures``.
        """
        with self._lock:
            return self._consecutive_failures

    @property
    def state(self) -> CircuitState:
        """Return the state attribute for ``CircuitBreaker``.

        Returns:
            CircuitState: Computed result of ``state``.
        """
        return self.get_state()

    def get_state(self, *, now: float | None = None) -> CircuitState:
        """Inspect current state (``closed``, ``open``, or ``half_open``)."""
        ref = time.monotonic() if now is None else now
        with self._lock:
            if self._opened_at is None:
                return "closed"
            if (ref - self._opened_at) >= self.reset_timeout_seconds:
                return "half_open"
            return "open"

    def is_open(self, *, now: float | None = None) -> bool:
        """Return ``True`` while calls must fail fast without reaching the underlying stage."""
        return self.get_state(now=now) == "open"

    def allow_request(self, *, now: float | None = None) -> bool:
        """Return ``True`` in ``closed`` and ``half_open`` states."""
        return not self.is_open(now=now)

    def ensure_closed(self, context_label: str = "workflow", *, now: float | None = None) -> None:
        """Raise :class:`CircuitBreakerOpenError` with remediation instructions when open."""
        if self.is_open(now=now):
            with self._lock:
                count = self._consecutive_failures
            raise CircuitBreakerOpenError(
                f"Circuit breaker OPEN for '{context_label}' after {count}/"
                f"{self.failure_threshold} consecutive failures. "
                f"Wait {self.reset_timeout_seconds:.1f}s for half-open probe or call reset().",
                failure_count=count,
                threshold=self.failure_threshold,
                reset_timeout_seconds=self.reset_timeout_seconds,
            )

    def record_failure(self, *, now: float | None = None) -> None:
        """Increment failure counter and open the breaker when threshold is reached."""
        ref = time.monotonic() if now is None else now
        with self._lock:
            self._consecutive_failures += 1
            if self._consecutive_failures >= self.failure_threshold and self._opened_at is None:
                self._opened_at = ref
                logger.error(
                    "workflow.circuit_breaker.opened failures=%d threshold=%d reset_timeout_s=%.1f",
                    self._consecutive_failures,
                    self.failure_threshold,
                    self.reset_timeout_seconds,
                )

    def record_success(self) -> None:
        """Reset consecutive failure count and close the circuit breaker."""
        with self._lock:
            was_open = self._opened_at is not None
            self._consecutive_failures = 0
            self._opened_at = None
            if was_open:
                logger.info("workflow.circuit_breaker.closed recovery probe succeeded")

    def reset(self) -> None:
        """Manually reset the circuit breaker to the ``closed`` state."""
        with self._lock:
            self._consecutive_failures = 0
            self._opened_at = None


@dataclass
class RetryPolicy:
    """Per-stage retry schedule supporting backoff curves, jitter, predicates, and breaker."""

    max_attempts: int = 3
    backoff_strategy: BackoffStrategy | str = BackoffStrategy.EXPONENTIAL
    base_delay_seconds: float = 1.0
    max_delay_seconds: float = 60.0
    jitter: bool = True
    retryable_exceptions: tuple[type[BaseException], ...] = (Exception,)
    retry_predicate: Callable[[Any], bool] | None = None
    circuit_breaker_threshold: int | None = None
    circuit_breaker_reset_seconds: float = 300.0
    circuit_breaker: CircuitBreaker | None = None
    rng: random.Random | None = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        # EH-3.1: sanitize invalid numeric bounds to safe defaults with warning logs.
        if self.max_attempts < 1:
            logger.warning(
                "Invalid RetryPolicy.max_attempts=%r; falling back to default 3",
                self.max_attempts,
            )
            self.max_attempts = 3
        if self.base_delay_seconds < 0.0:
            logger.warning(
                "Invalid RetryPolicy.base_delay_seconds=%r; falling back to default 1.0",
                self.base_delay_seconds,
            )
            self.base_delay_seconds = 1.0
        if self.max_delay_seconds < 0.0:
            logger.warning(
                "Invalid RetryPolicy.max_delay_seconds=%r; falling back to default 60.0",
                self.max_delay_seconds,
            )
            self.max_delay_seconds = 60.0
        if self.max_delay_seconds < self.base_delay_seconds:
            logger.warning(
                "RetryPolicy.max_delay_seconds (%.3f) < base_delay_seconds (%.3f); raising cap",
                self.max_delay_seconds,
                self.base_delay_seconds,
            )
            self.max_delay_seconds = self.base_delay_seconds
        if isinstance(self.backoff_strategy, str) and not isinstance(
            self.backoff_strategy, BackoffStrategy
        ):
            lowered = self.backoff_strategy.strip().lower()
            try:
                self.backoff_strategy = BackoffStrategy(lowered)
            except ValueError:
                with _REGISTRY_LOCK:
                    if lowered not in _CUSTOM_BACKOFF_REGISTRY:
                        logger.warning(
                            "Unknown backoff_strategy=%r; falling back to 'exponential'",
                            self.backoff_strategy,
                        )
                        self.backoff_strategy = BackoffStrategy.EXPONENTIAL
                    else:
                        self.backoff_strategy = lowered
        if not self.retryable_exceptions:
            self.retryable_exceptions = ()
        if self.circuit_breaker is None and self.circuit_breaker_threshold is not None:
            self.circuit_breaker = CircuitBreaker(
                failure_threshold=self.circuit_breaker_threshold,
                reset_timeout_seconds=self.circuit_breaker_reset_seconds,
            )

    def record_failure(self, *, now: float | None = None) -> None:
        """Record a failed attempt against the attached circuit breaker, if enabled."""
        if self.circuit_breaker is not None:
            self.circuit_breaker.record_failure(now=now)

    def record_success(self) -> None:
        """Record a successful attempt against the attached circuit breaker, if enabled."""
        if self.circuit_breaker is not None:
            self.circuit_breaker.record_success()

    def is_circuit_open(self, *, now: float | None = None) -> bool:
        """Return ``True`` when the attached circuit breaker is open."""
        return self.circuit_breaker.is_open(now=now) if self.circuit_breaker is not None else False

    def reset_circuit(self) -> None:
        """Manually reset the attached circuit breaker."""
        if self.circuit_breaker is not None:
            self.circuit_breaker.reset()

    def should_retry(self, attempt: int, error: BaseException, *, now: float | None = None) -> bool:
        """Decide whether ``error`` after ``attempt`` (1-indexed) should trigger a retry."""
        if self.circuit_breaker is not None:
            self.circuit_breaker.ensure_closed("retry_policy", now=now)
        if attempt >= self.max_attempts:
            return False
        return isinstance(error, self.retryable_exceptions)

    def should_retry_result(
        self,
        attempt: int,
        result: Any,
        *,
        now: float | None = None,
    ) -> bool:
        """Decide whether a completed stage ``result`` warrants another attempt via predicate."""
        if self.retry_predicate is None:
            return False
        if self.circuit_breaker is not None:
            self.circuit_breaker.ensure_closed("retry_policy", now=now)
        if attempt >= self.max_attempts:
            return False
        return bool(self.retry_predicate(result))

    def compute_delay(self, attempt: int) -> float:
        """Compute bounded delay in seconds prior to the retry following ``attempt`` (1-indexed)."""
        step = max(1, int(attempt))
        strategy = self.backoff_strategy
        apply_jitter = False

        if strategy == BackoffStrategy.CONSTANT:
            raw = self.base_delay_seconds
        elif strategy == BackoffStrategy.LINEAR:
            raw = self.base_delay_seconds * step
        elif strategy == BackoffStrategy.EXPONENTIAL:
            raw = self.base_delay_seconds * (2.0 ** (step - 1))
            apply_jitter = self.jitter
        elif strategy == BackoffStrategy.EXPONENTIAL_JITTER:
            raw = self.base_delay_seconds * (2.0 ** (step - 1))
            apply_jitter = True
        else:
            with _REGISTRY_LOCK:
                custom = _CUSTOM_BACKOFF_REGISTRY.get(str(strategy).lower())
            raw = (
                float(custom(step, self.base_delay_seconds))
                if custom is not None
                else self.base_delay_seconds
            )
            apply_jitter = self.jitter

        bounded = min(max(0.0, raw), self.max_delay_seconds)
        if apply_jitter and bounded > 0.0:
            generator = self.rng if self.rng is not None else random
            bounded = bounded * generator.uniform(0.5, 1.0)
        return bounded


class SkipConditionType(str, Enum):
    """Canonical categories explaining why a stage skip policy triggered."""

    ALREADY_COMPLETED = "already_completed"
    LOW_PRIORITY = "low_priority"
    PRECONDITION_FAILED = "precondition_failed"
    CUSTOM = "custom"


@dataclass
class SkipPolicy:
    """Declarative predicate governing whether a stage should be skipped prior to execution."""

    skip_predicate: Callable[[WorkflowContext], bool]
    skip_reason: str
    condition_type: SkipConditionType = SkipConditionType.CUSTOM

    def should_skip(self, context: WorkflowContext) -> bool:
        """Evaluate ``skip_predicate(context)`` and return ``False`` safely on exception."""
        try:
            return bool(self.skip_predicate(context))
        except Exception as exc:
            logger.warning(
                "workflow.skip_policy.error reason=%r error=%s; proceeding with stage execution",
                self.skip_reason,
                exc,
            )
            return False


def already_completed(stage_name: str) -> SkipPolicy:
    """Skip stage when ``stage_name`` already succeeded in :class:`WorkflowContext`."""

    def _pred(ctx: WorkflowContext) -> bool:
        existing = ctx.get_result(stage_name)
        return existing is not None and existing.succeeded

    return SkipPolicy(
        skip_predicate=_pred,
        skip_reason=f"Stage '{stage_name}' already completed (idempotent skip)",
        condition_type=SkipConditionType.ALREADY_COMPLETED,
    )


def stage_result_exists(stage_name: str) -> SkipPolicy:
    """Skip stage whenever any non-skipped result exists for ``stage_name``."""

    def _pred(ctx: WorkflowContext) -> bool:
        existing = ctx.get_result(stage_name)
        return existing is not None and not existing.skipped

    return SkipPolicy(
        skip_predicate=_pred,
        skip_reason=f"Result for stage '{stage_name}' already exists",
        condition_type=SkipConditionType.ALREADY_COMPLETED,
    )


def metadata_flag_set(key: str, expected: Any = True) -> SkipPolicy:
    """Skip stage when ``context.metadata[key] == expected``."""
    return SkipPolicy(
        skip_predicate=lambda ctx: ctx.get_metadata(key) == expected,
        skip_reason=f"Metadata flag '{key}' equals {expected!r}",
        condition_type=SkipConditionType.CUSTOM,
    )


def low_priority_if(condition: Any) -> SkipPolicy:
    """Skip stage when ``context.metadata['priority'] == 'low'`` and ``condition`` holds."""

    def _pred(ctx: WorkflowContext) -> bool:
        if str(ctx.get_metadata("priority", "")).lower() != "low":
            return False
        if hasattr(condition, "evaluate") and callable(condition.evaluate):
            return bool(condition.evaluate(ctx))
        if callable(condition):
            return bool(condition(ctx))
        return bool(condition)

    desc = getattr(condition, "description", "condition met")
    return SkipPolicy(
        skip_predicate=_pred,
        skip_reason=f"Low-priority stage skipped ({desc})",
        condition_type=SkipConditionType.LOW_PRIORITY,
    )


def precondition_failed(stage_name: str) -> SkipPolicy:
    """Skip stage when upstream ``stage_name`` did not succeed (failed, skipped, or missing)."""

    def _pred(ctx: WorkflowContext) -> bool:
        upstream = ctx.get_result(stage_name)
        return upstream is None or not upstream.succeeded

    return SkipPolicy(
        skip_predicate=_pred,
        skip_reason=f"Precondition stage '{stage_name}' did not succeed",
        condition_type=SkipConditionType.PRECONDITION_FAILED,
    )


def skip_if_stage_succeeded(stage_name: str) -> SkipPolicy:
    """Skip a fallback stage when primary stage ``stage_name`` has already succeeded."""
    return SkipPolicy(
        skip_predicate=lambda ctx: (
            (res := ctx.get_result(stage_name)) is not None and res.succeeded
        ),
        skip_reason=f"Alternative stage '{stage_name}' already succeeded",
        condition_type=SkipConditionType.CUSTOM,
    )


__all__ = [
    "BackoffCalculator",
    "BackoffStrategy",
    "CircuitBreaker",
    "CircuitBreakerOpenError",
    "CircuitState",
    "RetryPolicy",
    "SkipConditionType",
    "SkipPolicy",
    "already_completed",
    "low_priority_if",
    "metadata_flag_set",
    "precondition_failed",
    "register_backoff_strategy",
    "skip_if_stage_succeeded",
    "stage_result_exists",
    "unregister_backoff_strategy",
]
