"""Custom exception hierarchy for Saga Pattern orchestration (W5-01 / ADR-009)."""

from __future__ import annotations


class SagaError(Exception):
    """Base exception raised by saga orchestration components."""


class TransientSagaError(SagaError):
    """Retryable transient error eligible for forward saga recovery."""


TransientError = TransientSagaError


class SagaStateTransitionError(SagaError):
    """Raised when an invalid transition is attempted on :class:`SagaStateMachine`."""


class SagaFailedError(SagaError):
    """Raised when a saga step fails and backward compensation completes cleanly."""

    def __init__(
        self,
        message: str,
        *,
        saga_id: str = "",
        failed_step_id: str | None = None,
        original_error: BaseException | None = None,
        compensated_steps: list[str] | None = None,
    ) -> None:
        super().__init__(message)
        self.saga_id = saga_id
        self.failed_step_id = failed_step_id
        self.original_error = original_error
        self.compensated_steps = list(compensated_steps or ())


class SagaCompensationError(SagaError):
    """Raised when one or more compensations fail after exhausting retry attempts."""

    def __init__(
        self,
        message: str,
        *,
        saga_id: str = "",
        failed_compensations: dict[str, str] | None = None,
        compensated_steps: list[str] | None = None,
    ) -> None:
        super().__init__(message)
        self.saga_id = saga_id
        self.failed_compensations = dict(failed_compensations or {})
        self.compensated_steps = list(compensated_steps or ())


class SagaStepTimeoutError(TransientSagaError):
    """Raised when a single saga forward step exceeds its configured timeout."""


class SagaNotFoundError(SagaError):
    """Raised when querying or recovering an unknown saga identifier."""


class SagaAlreadyExistsError(SagaError):
    """Raised when creating a duplicate saga record with the same identifier."""


class SagaPersistenceError(SagaError):
    """Raised when durable saga state storage is unavailable or fails an operation."""


class SagaOptimisticLockError(SagaPersistenceError):
    """Raised when concurrent updates collide on the saga row version counter."""


class SagaRecoveryError(SagaError):
    """Raised when automated or manual recovery cannot complete safely."""


__all__ = [
    "SagaAlreadyExistsError",
    "SagaCompensationError",
    "SagaError",
    "SagaFailedError",
    "SagaNotFoundError",
    "SagaOptimisticLockError",
    "SagaPersistenceError",
    "SagaRecoveryError",
    "SagaStateTransitionError",
    "SagaStepTimeoutError",
    "TransientError",
    "TransientSagaError",
]
