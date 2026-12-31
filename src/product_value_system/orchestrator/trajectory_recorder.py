"""Async-safe trajectory recorder facade (backwards-compatible module alias).

Canonical implementation lives in :mod:`product_value_system.harness.trajectory_recorder`
to eliminate bidirectional ``agents <-> orchestrator`` and ``harness <-> orchestrator`` cycles.
"""

from __future__ import annotations

import sys as _sys

from product_value_system.harness import trajectory_recorder as _impl
from product_value_system.harness.trajectory_recorder import (
    TrajectoryRecorder,
    get_active_recorder,
    is_trajectory_capture_enabled,
)

__all__ = [
    "TrajectoryRecorder",
    "get_active_recorder",
    "is_trajectory_capture_enabled",
]

_sys.modules[__name__] = _impl
