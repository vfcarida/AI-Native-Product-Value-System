"""Thread-safe saga lifecycle state machine and LIFO compensation stack (W5-01 / ADR-009)."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Any

from product_value_system.orchestrator.saga_exceptions import SagaStateTransitionError


class SagaState(str, Enum):
    """Lifecycle states modeled by the embedded saga orchestrator."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPENSATING = "COMPENSATING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    COMPENSATED = "COMPENSATED"
    ABANDONED = "ABANDONED"

    def can_transition_to(self, target: SagaState) -> bool:
        """Return ``True`` when moving from ``self`` to ``target`` is permitted."""
        return target in _VALID_TRANSITIONS[self]

    @property
    def is_terminal(self) -> bool:
        """Return ``True`` for terminal lifecycle states requiring no further work."""
        return self in _TERMINAL_STATES

    @property
    def is_incomplete(self) -> bool:
        """Return ``True`` when a saga may need startup discovery and recovery."""
        return self in {SagaState.RUNNING, SagaState.COMPENSATING}


_VALID_TRANSITIONS: dict[SagaState, frozenset[SagaState]] = {
    SagaState.PENDING: frozenset({SagaState.RUNNING, SagaState.COMPENSATING, SagaState.ABANDONED}),
    SagaState.RUNNING: frozenset(
        {SagaState.COMPLETED, SagaState.COMPENSATING, SagaState.FAILED, SagaState.ABANDONED}
    ),
    SagaState.COMPENSATING: frozenset(
        {SagaState.COMPENSATED, SagaState.FAILED, SagaState.ABANDONED, SagaState.COMPLETED}
    ),
    SagaState.FAILED: frozenset({SagaState.COMPENSATING, SagaState.RUNNING, SagaState.ABANDONED}),
    SagaState.COMPLETED: frozenset(),
    SagaState.COMPENSATED: frozenset(),
    SagaState.ABANDONED: frozenset({SagaState.COMPENSATING, SagaState.COMPLETED}),
}

_TERMINAL_STATES: frozenset[SagaState] = frozenset(
    {SagaState.COMPLETED, SagaState.COMPENSATED, SagaState.FAILED, SagaState.ABANDONED}
)


class StepStatus(str, Enum):
    """Execution and rollback states for an individual :class:`SagaStep`."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    COMPENSATING = "COMPENSATING"
    COMPENSATED = "COMPENSATED"
    COMPENSATION_FAILED = "COMPENSATION_FAILED"
    SKIPPED = "SKIPPED"


class RecoveryStrategy(str, Enum):
    """Determines whether failures retry forward, compensate immediately, or mix by error kind."""

    BACKWARD = "backward"
    FORWARD = "forward"
    MIXED = "mixed"


@dataclass
class SagaStep:
    """Single compensatable unit of work executed sequentially by :class:`SagaCoordinator`."""

    step_id: str
    forward_action: Callable[..., Any]
    compensation_action: Callable[..., Any] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    action_type: str | None = None
    status: StepStatus = StepStatus.PENDING
    result: Any = None
    error: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    retries: int = 0
    duration_ms: float = 0.0
    compensation_reason: str | None = None
    idempotency_key: str | None = None

    def __post_init__(self) -> None:
        if not self.step_id or not self.step_id.strip():
            raise ValueError("step_id must be a non-empty string")
        if self.metadata is None:
            self.metadata = {}
        if self.action_type is None and isinstance(self.metadata.get("action_type"), str):
            self.action_type = str(self.metadata["action_type"])


@dataclass(frozen=True, slots=True)
class StateTransitionRecord:
    """Immutable audit entry appended on every saga state transition."""

    from_state: SagaState
    to_state: SagaState
    timestamp: datetime
    reason: str | None = None


class SagaStateMachine:
    """Thread-safe state container guarding valid transitions and compensation ordering."""

    def __init__(
        self,
        saga_id: str = "",
        initial_state: SagaState = SagaState.PENDING,
    ) -> None:
        self.saga_id = saga_id
        self._state = initial_state
        self._lock = threading.RLock()
        self._compensation_stack: list[SagaStep] = []
        self._transitions: list[StateTransitionRecord] = []

    @property
    def state(self) -> SagaState:
        """Return the state attribute for ``SagaStateMachine``.

        Returns:
            SagaState: Computed result of ``state``.
        """
        with self._lock:
            return self._state

    @property
    def transitions(self) -> list[StateTransitionRecord]:
        """Return the transitions attribute for ``SagaStateMachine``.

        Returns:
            list[StateTransitionRecord]: Computed result of ``transitions``.
        """
        with self._lock:
            return list(self._transitions)

    def can_transition_to(self, target: SagaState) -> bool:
        """Return whether can transition to for ``SagaStateMachine``.

        Args:
            target: Input value for target.

        Returns:
            bool: Computed result of ``can_transition_to``.
        """
        with self._lock:
            return self._state.can_transition_to(target)

    def transition_to(
        self,
        target: SagaState,
        *,
        reason: str | None = None,
        allow_noop: bool = True,
        force: bool = False,
    ) -> SagaState:
        """Transition atomically to ``target`` after checking ``_VALID_TRANSITIONS``."""
        with self._lock:
            current = self._state
            if current == target and allow_noop:
                return current
            if not force and not current.can_transition_to(target):
                raise SagaStateTransitionError(
                    f"Invalid saga transition for '{self.saga_id}': "
                    f"{current.value} -> {target.value}"
                )
            self._state = target
            self._transitions.append(
                StateTransitionRecord(
                    from_state=current,
                    to_state=target,
                    timestamp=datetime.now(UTC),
                    reason=reason,
                )
            )
            return self._state

    def push_compensation(self, step: SagaStep) -> None:
        """Push a completed step onto the LIFO compensation stack."""
        with self._lock:
            self._compensation_stack.append(step)

    def pop_compensation(self) -> SagaStep | None:
        """Pop the most recently completed step from the stack, or ``None`` when empty."""
        with self._lock:
            if not self._compensation_stack:
                return None
            return self._compensation_stack.pop()

    def pop_all_compensations(self) -> Iterator[SagaStep]:
        """Snapshot and drain all stacked steps in reverse (LIFO) execution order."""
        with self._lock:
            items = list(reversed(self._compensation_stack))
            self._compensation_stack.clear()
        return iter(items)

    def compensation_depth(self) -> int:
        """Return the number of steps currently registered for rollback."""
        with self._lock:
            return len(self._compensation_stack)


__all__ = [
    "RecoveryStrategy",
    "SagaState",
    "SagaStateMachine",
    "SagaStep",
    "StateTransitionRecord",
    "StepStatus",
]
