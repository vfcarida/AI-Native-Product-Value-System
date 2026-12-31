"""Dependency-inversion hook decoupling ``harness/`` from ``orchestrator/`` sagas.

Pure Python stdlib registry in ``core/`` allowing ``orchestrator.saga_coordinator``
to register its saga runner while ``harness.enhanced_harness`` invokes it without
importing ``orchestrator`` directly (eliminating the ``harness <-> orchestrator`` cycle).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

SagaRunnerFn = Callable[..., Awaitable[Any]]

_DEFAULT_SAGA_RUNNER: SagaRunnerFn | None = None


def register_saga_runner(runner: SagaRunnerFn) -> None:
    """Register the active saga execution runner (called by ``saga_coordinator``)."""
    global _DEFAULT_SAGA_RUNNER
    _DEFAULT_SAGA_RUNNER = runner


def get_saga_runner() -> SagaRunnerFn | None:
    """Return the registered saga runner, or ``None`` if not yet registered."""
    return _DEFAULT_SAGA_RUNNER


__all__ = ["SagaRunnerFn", "get_saga_runner", "register_saga_runner"]
