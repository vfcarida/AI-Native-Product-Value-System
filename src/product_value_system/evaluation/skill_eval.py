"""Empirical Skill Task Evaluator facade (backwards-compatible module alias).

Canonical implementation lives in :mod:`product_value_system.fabric.skill_eval`
to avoid a bidirectional ``evaluation <-> fabric`` package cycle.
"""

from __future__ import annotations

import sys as _sys

from product_value_system.fabric import skill_eval as _impl
from product_value_system.fabric.skill_eval import (
    _KIND_SCENARIOS,
    SkillBenchmarkScenario,
    SkillTaskEvaluator,
    _score_scenario_with_tile,
)

__all__ = [
    "_KIND_SCENARIOS",
    "SkillBenchmarkScenario",
    "SkillTaskEvaluator",
    "_score_scenario_with_tile",
]

_sys.modules[__name__] = _impl
