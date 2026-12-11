"""Unit tests for SagaStateMachine, SagaState, StepStatus, and saga exceptions (W5-01)."""

from __future__ import annotations

import threading

import pytest

from product_value_system.orchestrator import (
    RecoveryStrategy,
    SagaAlreadyExistsError,
    SagaCompensationError,
    SagaError,
    SagaFailedError,
    SagaNotFoundError,
    SagaOptimisticLockError,
    SagaPersistenceError,
    SagaRecoveryError,
    SagaState,
    SagaStateMachine,
    SagaStateTransitionError,
    SagaStep,
    StepStatus,
    TransientError,
    TransientSagaError,
)
from product_value_system.orchestrator.saga_exceptions import SagaStepTimeoutError

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("src", "dst"),
    [
        (SagaState.PENDING, SagaState.RUNNING),
        (SagaState.PENDING, SagaState.COMPENSATING),
        (SagaState.PENDING, SagaState.ABANDONED),
        (SagaState.RUNNING, SagaState.COMPLETED),
        (SagaState.RUNNING, SagaState.COMPENSATING),
        (SagaState.RUNNING, SagaState.FAILED),
        (SagaState.RUNNING, SagaState.ABANDONED),
        (SagaState.COMPENSATING, SagaState.COMPENSATED),
        (SagaState.COMPENSATING, SagaState.FAILED),
        (SagaState.COMPENSATING, SagaState.ABANDONED),
        (SagaState.COMPENSATING, SagaState.COMPLETED),
        (SagaState.FAILED, SagaState.COMPENSATING),
        (SagaState.FAILED, SagaState.RUNNING),
        (SagaState.FAILED, SagaState.ABANDONED),
        (SagaState.ABANDONED, SagaState.COMPENSATING),
        (SagaState.ABANDONED, SagaState.COMPLETED),
    ],
)
def test_valid_transitions(src: SagaState, dst: SagaState) -> None:
    sm = SagaStateMachine("s-valid", initial_state=src)
    assert sm.can_transition_to(dst) is True
    assert sm.transition_to(dst, reason="ok") == dst
    assert sm.state == dst
    assert len(sm.transitions) == 1
    assert sm.transitions[0].from_state == src
    assert sm.transitions[0].to_state == dst
    assert sm.transitions[0].reason == "ok"


@pytest.mark.parametrize(
    ("src", "dst"),
    [
        (SagaState.PENDING, SagaState.COMPLETED),
        (SagaState.PENDING, SagaState.COMPENSATED),
        (SagaState.RUNNING, SagaState.PENDING),
        (SagaState.RUNNING, SagaState.COMPENSATED),
        (SagaState.COMPLETED, SagaState.RUNNING),
        (SagaState.COMPLETED, SagaState.COMPENSATING),
        (SagaState.COMPENSATED, SagaState.RUNNING),
        (SagaState.COMPENSATED, SagaState.COMPLETED),
    ],
)
def test_invalid_transitions_raise(src: SagaState, dst: SagaState) -> None:
    sm = SagaStateMachine("s-invalid", initial_state=src)
    assert sm.can_transition_to(dst) is False
    with pytest.raises(SagaStateTransitionError, match="s-invalid"):
        sm.transition_to(dst)


def test_transition_noop_allowed_by_default() -> None:
    sm = SagaStateMachine("s-noop", initial_state=SagaState.RUNNING)
    assert sm.transition_to(SagaState.RUNNING) == SagaState.RUNNING
    assert sm.transitions == []


def test_transition_noop_disallowed_raises() -> None:
    sm = SagaStateMachine("s-noop-err", initial_state=SagaState.RUNNING)
    with pytest.raises(SagaStateTransitionError):
        sm.transition_to(SagaState.RUNNING, allow_noop=False)


def test_transition_force_overrides_guard() -> None:
    sm = SagaStateMachine("s-force", initial_state=SagaState.COMPLETED)
    assert sm.transition_to(SagaState.COMPENSATING, force=True, reason="override") == (
        SagaState.COMPENSATING
    )
    assert len(sm.transitions) == 1


def test_state_terminal_and_incomplete_properties() -> None:
    assert SagaState.COMPLETED.is_terminal is True
    assert SagaState.COMPENSATED.is_terminal is True
    assert SagaState.FAILED.is_terminal is True
    assert SagaState.ABANDONED.is_terminal is True
    assert SagaState.PENDING.is_terminal is False
    assert SagaState.RUNNING.is_incomplete is True
    assert SagaState.COMPENSATING.is_incomplete is True
    assert SagaState.PENDING.is_incomplete is False
    assert SagaState.COMPLETED.is_incomplete is False


def test_compensation_stack_lifo_order() -> None:
    sm = SagaStateMachine("s-lifo")
    for idx in range(5):
        sm.push_compensation(SagaStep(f"step-{idx}", lambda: None))
    assert sm.compensation_depth() == 5
    popped = [step.step_id for step in sm.pop_all_compensations()]
    assert popped == ["step-4", "step-3", "step-2", "step-1", "step-0"]
    assert sm.compensation_depth() == 0


def test_pop_single_compensation_and_empty() -> None:
    sm = SagaStateMachine("s-pop")
    assert sm.pop_compensation() is None
    sm.push_compensation(SagaStep("a", lambda: None))
    sm.push_compensation(SagaStep("b", lambda: None))
    first = sm.pop_compensation()
    assert first is not None and first.step_id == "b"
    second = sm.pop_compensation()
    assert second is not None and second.step_id == "a"
    assert sm.pop_compensation() is None


def test_compensation_stack_thread_safety() -> None:
    sm = SagaStateMachine("s-threads")

    def _push_batch(prefix: int) -> None:
        for i in range(50):
            sm.push_compensation(SagaStep(f"{prefix}-{i}", lambda: None))

    threads = [threading.Thread(target=_push_batch, args=(t,)) for t in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sm.compensation_depth() == 200
    assert len(list(sm.pop_all_compensations())) == 200


def test_saga_step_validation_and_metadata_action_type() -> None:
    with pytest.raises(ValueError, match="non-empty"):
        SagaStep("   ", lambda: None)
    step = SagaStep("s1", lambda: None, metadata={"action_type": "db.insert"})
    assert step.action_type == "db.insert"
    step_none_meta = SagaStep("s2", lambda: None, metadata=None)  # type: ignore[arg-type]
    assert step_none_meta.metadata == {}
    assert StepStatus.PENDING.value == "PENDING"
    assert RecoveryStrategy.MIXED.value == "mixed"


def test_exception_hierarchy_and_attributes() -> None:
    root_cause = RuntimeError("boom")
    failed = SagaFailedError(
        "failed",
        saga_id="s1",
        failed_step_id="step-2",
        original_error=root_cause,
        compensated_steps=["step-1"],
    )
    assert isinstance(failed, SagaError)
    assert failed.saga_id == "s1"
    assert failed.failed_step_id == "step-2"
    assert failed.original_error is root_cause
    assert failed.compensated_steps == ["step-1"]

    comp_err = SagaCompensationError(
        "comp failed",
        saga_id="s2",
        failed_compensations={"step-1": "timeout"},
        compensated_steps=["step-2"],
    )
    assert comp_err.failed_compensations == {"step-1": "timeout"}
    assert comp_err.compensated_steps == ["step-2"]
    assert TransientError is TransientSagaError
    assert issubclass(SagaStepTimeoutError, TransientSagaError)
    assert issubclass(SagaOptimisticLockError, SagaPersistenceError)
    for cls in (SagaNotFoundError, SagaAlreadyExistsError, SagaRecoveryError):
        assert issubclass(cls, SagaError)
