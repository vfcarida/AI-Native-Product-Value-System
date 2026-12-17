"""Mutmut configuration hooks for W8-03 mutation testing (TEST-006).

Focuses mutations on executable business logic by skipping pure logging lines,
docstring/comment-only lines, ``__all__`` export declarations, and type-only
annotations.
"""

from __future__ import annotations

from typing import Any


def pre_mutation(context: Any) -> None:
    """Filter out low-value equivalent mutants before executing test runner."""
    line = str(getattr(context, "current_source_line", "")).strip()

    if not line or line.startswith("#"):
        context.skip = True
        return

    if any(token in line for token in ("logger.", "logging.", "print(", "__all__")):
        context.skip = True
        return

    if line.startswith(("from __future__", "TYPE_CHECKING")):
        context.skip = True
        return


def post_mutation(context: Any) -> None:
    """Post-mutation hook reserved for optional custom telemetry."""
    _ = context
