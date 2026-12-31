"""Agent trajectory capture facade (backwards-compatible module alias).

Canonical implementation lives in :mod:`product_value_system.harness.trajectory_capture`
to eliminate the bidirectional ``evaluation <-> harness`` package cycle.
"""

from __future__ import annotations

import sys as _sys

from product_value_system.harness import trajectory_capture as _impl
from product_value_system.harness.trajectory_capture import (
    AgentTrajectory,
    TrajectoryCapture,
    TrajectoryStep,
    load_golden_trajectories,
    load_golden_trajectory,
)

__all__ = [
    "AgentTrajectory",
    "TrajectoryCapture",
    "TrajectoryStep",
    "load_golden_trajectories",
    "load_golden_trajectory",
]

_sys.modules[__name__] = _impl
