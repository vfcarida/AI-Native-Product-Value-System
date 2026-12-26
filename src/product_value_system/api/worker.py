"""Durable Asynchronous Run Worker & SSE Event Bus facade (backwards-compatible alias).

Canonical implementation lives in :mod:`product_value_system.workflows.worker`
to eliminate the bidirectional ``api <-> workflows`` package import cycle.
"""

from __future__ import annotations

import sys as _sys

from product_value_system.workflows import worker as _impl
from product_value_system.workflows.worker import (
    TERMINAL_EVENT_TYPES,
    DurableRunWorker,
    LiveAgentStageExecutor,
    PostgresRunJobQueue,
    RunEvent,
    RunEventBus,
    RunJob,
    RunJobQueue,
    SQLiteRunJobQueue,
    StageExecutor,
    _dt,
    logger,
    new_job_id,
)

__all__ = [
    "TERMINAL_EVENT_TYPES",
    "DurableRunWorker",
    "LiveAgentStageExecutor",
    "PostgresRunJobQueue",
    "RunEvent",
    "RunEventBus",
    "RunJob",
    "RunJobQueue",
    "SQLiteRunJobQueue",
    "StageExecutor",
    "_dt",
    "logger",
    "new_job_id",
]

_sys.modules[__name__] = _impl
