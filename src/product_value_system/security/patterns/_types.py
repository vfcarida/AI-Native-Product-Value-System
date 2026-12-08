"""Shared immutable dataclass for pre-compiled prompt injection rules."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PatternRule:
    """Single pre-compiled prompt injection regex rule."""

    rule_id: str
    regex: re.Pattern[str]
    weight: float
    description: str
