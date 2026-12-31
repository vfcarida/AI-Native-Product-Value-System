"""ReAct trajectory data models facade (backwards-compatible module alias).

Canonical implementation lives in :mod:`product_value_system.harness.trajectory`
to eliminate the bidirectional ``agents <-> evaluation`` package cycle.
"""

from __future__ import annotations

import sys as _sys

from product_value_system.harness import trajectory as _impl
from product_value_system.harness.trajectory import (
    NON_TOOL_ACTIONS,
    Trajectory,
    TrajectoryStep,
)

__all__ = [
    "NON_TOOL_ACTIONS",
    "Trajectory",
    "TrajectoryStep",
]

_sys.modules[__name__] = _impl
