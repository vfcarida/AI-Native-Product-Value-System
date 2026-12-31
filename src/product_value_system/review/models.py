"""Structured review data models facade (backwards-compatible module alias).

Canonical implementation lives in :mod:`product_value_system.core.review_models`
to eliminate the bidirectional ``agents <-> review`` package cycle.
"""

from __future__ import annotations

import sys as _sys

from product_value_system.core import review_models as _impl
from product_value_system.core.review_models import (
    FindingCategory,
    FindingSeverity,
    ReviewConflict,
    ReviewFinding,
    ReviewResult,
)

__all__ = [
    "FindingCategory",
    "FindingSeverity",
    "ReviewConflict",
    "ReviewFinding",
    "ReviewResult",
]

_sys.modules[__name__] = _impl
