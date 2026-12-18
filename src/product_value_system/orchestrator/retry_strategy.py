"""Configurable retry strategies with exponential backoff and jitter (W8-06).

Provides :class:`RetryConfig`, :class:`RetryAttemptRecord`, :class:`RetryOutcome`,
and :class:`RetryStrategy` for resilient stage execution inside
:class:`~product_value_system.orchestrator.conditional_state_machine.ConditionalStateMachine`.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

SleepFn = Callable[[float], Awaitable[None]]


@dataclass(slots=True)
class RetryConfig:
    """Retry configuration with exponential backoff and optional jitter.

    Controls ``max_attempts``, ``backoff_multiplier``,
    ``initial_backoff_seconds``, ``max_backoff_seconds``, ``jitter`` (±25%),
    ``retryable_exceptions``, and ``skip_on_exhaustion``.
    """

    max_attempts: int = 3
    backoff_multiplier: float = 2.0
    initial_backoff_seconds: float = 1.0
    max_backoff_seconds: float = 60.0
    jitter: bool = True
    retryable_exceptions: tuple[type[BaseException], ...] = (Exception,)
    skip_on_exhaustion: bool = False

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("RetryConfig.max_attempts must be >= 1")
        if self.backoff_multiplier < 1.0:
            raise ValueError("RetryConfig.backoff_multiplier must be >= 1.0")
        if self.initial_backoff_seconds < 0.0:
            raise ValueError("RetryConfig.initial_backoff_seconds must be >= 0.0")
        if self.max_backoff_seconds < 0.0:
            raise ValueError("RetryConfig.max_backoff_seconds must be >= 0.0")
        if self.max_backoff_seconds < self.initial_backoff_seconds:
            self.max_backoff_seconds = self.initial_backoff_seconds

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RetryConfig:
        """Build a :class:`RetryConfig` from a YAML/JSON dictionary mapping.

        Args:
            data: Mapping containing optional retry configuration fields.

        Returns:
            RetryConfig: Validated retry configuration instance.
        """
        return cls(
            max_attempts=int(data.get("max_attempts", 3)),
            backoff_multiplier=float(data.get("backoff_multiplier", 2.0)),
            initial_backoff_seconds=float(data.get("initial_backoff_seconds", 1.0)),
            max_backoff_seconds=float(data.get("max_backoff_seconds", 60.0)),
            jitter=bool(data.get("jitter", True)),
            skip_on_exhaustion=bool(data.get("skip_on_exhaustion", False)),
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize this retry configuration into a JSON-compatible dictionary.

        Returns:
            dict[str, Any]: Plain dictionary representation.
        """
        return {
            "max_attempts": self.max_attempts,
            "backoff_multiplier": self.backoff_multiplier,
            "initial_backoff_seconds": self.initial_backoff_seconds,
            "max_backoff_seconds": self.max_backoff_seconds,
            "jitter": self.jitter,
            "skip_on_exhaustion": self.skip_on_exhaustion,
        }


@dataclass(frozen=True, slots=True)
class RetryAttemptRecord:
    """Audit record describing a single retry attempt during stage execution."""

    attempt: int
    succeeded: bool
    error: str | None = None
    exception_type: str | None = None
    backoff_seconds: float = 0.0
    duration_seconds: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        """Serialize this attempt record to a dictionary.

        Returns:
            dict[str, Any]: JSON-safe representation of the attempt.
        """
        return {
            "attempt": self.attempt,
            "succeeded": self.succeeded,
            "error": self.error,
            "exception_type": self.exception_type,
            "backoff_seconds": round(self.backoff_seconds, 6),
            "duration_seconds": round(self.duration_seconds, 6),
        }


@dataclass(slots=True)
class RetryOutcome:
    """Aggregated result produced by :meth:`RetryStrategy.execute_with_retry`."""

    result: Any
    attempts: int
    total_backoff_seconds: float
    history: list[RetryAttemptRecord] = field(default_factory=list)

    def to_metadata(self) -> dict[str, Any]:
        """Convert retry execution telemetry into trace metadata.

        Returns:
            dict[str, Any]: Structured retry telemetry for execution traces.
        """
        return {
            "attempts": self.attempts,
            "retries_performed": max(0, self.attempts - 1),
            "total_backoff_seconds": round(self.total_backoff_seconds, 6),
            "attempt_history": [entry.to_dict() for entry in self.history],
        }


class RetryExhaustedError(RuntimeError):
    """Raised when all retry attempts fail, preserving attempt history."""

    def __init__(
        self,
        message: str,
        *,
        last_exception: BaseException,
        history: list[RetryAttemptRecord],
        total_backoff_seconds: float,
    ) -> None:
        super().__init__(message)
        self.last_exception = last_exception
        self.history = history
        self.total_backoff_seconds = total_backoff_seconds


class RetryStrategy:
    """Executes async or sync callables with bounded exponential backoff and jitter.

    Args:
        config: Retry schedule parameters. Defaults to :class:`RetryConfig`.
        rng: Optional :class:`random.Random` instance for deterministic jitter
            in tests.
        sleep_fn: Optional async sleep coroutine (defaults to ``asyncio.sleep``).
    """

    def __init__(
        self,
        config: RetryConfig | None = None,
        *,
        rng: random.Random | None = None,
        sleep_fn: SleepFn | None = None,
    ) -> None:
        self.config = config or RetryConfig()
        self._rng = rng
        self._sleep: SleepFn = sleep_fn or asyncio.sleep

    def compute_backoff(self, attempt_index: int) -> float:
        """Compute bounded exponential backoff delay for zero-based ``attempt_index``.

        Args:
            attempt_index: Zero-based failed attempt index (``0`` before first retry).

        Returns:
            float: Delay in seconds (clamped to ``>= 0.0`` and ``max_backoff_seconds``).
        """
        step = max(0, int(attempt_index))
        raw = self.config.initial_backoff_seconds * (self.config.backoff_multiplier**step)
        bounded = min(raw, self.config.max_backoff_seconds)
        if self.config.jitter and bounded > 0.0:
            generator = self._rng if self._rng is not None else random
            # Randomize within ±25% around the bounded exponential backoff.
            bounded = bounded * (0.75 + generator.random() * 0.5)
        return max(0.0, bounded)

    def is_retryable(self, exc: BaseException) -> bool:
        """Return ``True`` if ``exc`` matches configured retryable exception types.

        Args:
            exc: Exception raised by the stage callable.

        Returns:
            bool: Whether another retry attempt is permitted for this error.
        """
        if not self.config.retryable_exceptions:
            return False
        return isinstance(exc, self.config.retryable_exceptions)

    async def execute_with_retry(
        self,
        func: Callable[..., Any],
        *args: Any,
        stage_name: str = "stage",
        **kwargs: Any,
    ) -> RetryOutcome:
        """Execute ``func(*args, **kwargs)`` with configured exponential backoff retries.

        Args:
            func: Async or sync callable to invoke.
            *args: Positional arguments forwarded to ``func``.
            stage_name: Logical stage identifier used in structured logs.
            **kwargs: Keyword arguments forwarded to ``func``.

        Returns:
            RetryOutcome: Return value along with attempt count and backoff history.

        Raises:
            RetryExhaustedError: When all configured attempts fail or a non-retryable
                exception is encountered.
        """
        history: list[RetryAttemptRecord] = []
        total_backoff = 0.0

        for attempt_idx in range(self.config.max_attempts):
            attempt_num = attempt_idx + 1
            started = time.perf_counter()
            try:
                raw = func(*args, **kwargs)
                value = await raw if inspect.isawaitable(raw) else raw
                duration = time.perf_counter() - started
                history.append(
                    RetryAttemptRecord(
                        attempt=attempt_num,
                        succeeded=True,
                        duration_seconds=duration,
                    )
                )
                return RetryOutcome(
                    result=value,
                    attempts=attempt_num,
                    total_backoff_seconds=total_backoff,
                    history=history,
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                duration = time.perf_counter() - started
                can_retry = attempt_num < self.config.max_attempts and self.is_retryable(exc)
                delay = self.compute_backoff(attempt_idx) if can_retry else 0.0
                history.append(
                    RetryAttemptRecord(
                        attempt=attempt_num,
                        succeeded=False,
                        error=str(exc),
                        exception_type=type(exc).__name__,
                        backoff_seconds=delay,
                        duration_seconds=duration,
                    )
                )
                if not can_retry:
                    raise RetryExhaustedError(
                        f"Stage '{stage_name}' failed after {attempt_num} attempt(s): {exc}",
                        last_exception=exc,
                        history=history,
                        total_backoff_seconds=total_backoff,
                    ) from exc

                logger.warning(
                    "workflow.retry stage=%s attempt=%d/%d backoff_s=%.3f error=%s",
                    stage_name,
                    attempt_num,
                    self.config.max_attempts,
                    delay,
                    exc,
                )
                total_backoff += delay
                if delay > 0.0:
                    await self._sleep(delay)

        raise RuntimeError(f"Unexpected retry loop exit for stage '{stage_name}'")


__all__ = [
    "RetryAttemptRecord",
    "RetryConfig",
    "RetryExhaustedError",
    "RetryOutcome",
    "RetryStrategy",
    "SleepFn",
]
