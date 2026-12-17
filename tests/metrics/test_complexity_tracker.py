"""Tests for ComplexityTracker covering McCabe CC, cognitive complexity, and edge cases (W8-03)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from product_value_system.metrics.complexity_tracker import (
    ComplexityTracker,
    FunctionComplexity,
    ModuleComplexity,
    grade_for_complexity,
)


@pytest.mark.parametrize(
    ("score", "expected"),
    [
        (1, "A"),
        (5, "A"),
        (6, "B"),
        (10, "B"),
        (11, "C"),
        (15, "C"),
        (16, "D"),
        (20, "D"),
        (21, "F"),
        (70, "F"),
    ],
)
def test_grade_for_complexity_boundaries(score: int, expected: str) -> None:
    """Exact McCabe grade boundary checks (A-F)."""
    assert grade_for_complexity(score) == expected


def test_analyze_empty_and_simple_function() -> None:
    """Empty and single-statement functions have baseline CC=1, cognitive=0, Grade A."""
    source = "def empty_fn():\n    pass\n"
    node = ast.parse(source).body[0]
    assert isinstance(node, ast.FunctionDef)

    tracker = ComplexityTracker(threshold=15)
    res = tracker.analyze_function(node, "sample.py")
    assert res.name == "empty_fn"
    assert res.qualified_name == "empty_fn"
    assert res.cyclomatic_complexity == 1
    assert res.cognitive_complexity == 0
    assert res.is_complex is False
    assert res.complexity_grade == "A"
    assert res.to_dict()["grade"] == "A"


def test_analyze_nested_and_async_function_cognitive_complexity() -> None:
    """Nested conditionals and async functions incur cognitive nesting penalties."""
    source = """
async def complex_fn(x, y, z):
    if x > 0:
        for item in y:
            if item and z > 0:
                return item
    return None
"""
    node = ast.parse(source).body[0]
    assert isinstance(node, ast.AsyncFunctionDef)

    tracker = ComplexityTracker(threshold=4)
    res = tracker.analyze_function(node, "async_mod.py", classname="Service")
    assert res.qualified_name == "Service.complex_fn"
    assert res.cyclomatic_complexity >= 5
    assert res.cognitive_complexity >= 6
    assert res.is_complex is True


def test_edge_cases_decorators_lambdas_generators_unicode_dynamic_code(tmp_path: Path) -> None:
    """Handles decorators, lambdas, generator expressions, Unicode identifiers, and eval/exec."""
    src = """# -*- coding: utf-8 -*-
def deco(fn):
    return fn

@deco
def process_café(items):
    \"\"\"Handle Unicode docstrings: ação, naïve, 日本語.\"\"\"
    mapper = lambda v: v * 2 if v > 0 else 0
    total = sum(mapper(x) for x in items if x is not None)
    _ = eval("1 + 1")
    return total
"""
    mod_file = tmp_path / "unicode_mod.py"
    mod_file.write_text(src, encoding="utf-8")

    tracker = ComplexityTracker(threshold=15)
    mod = tracker.analyze_module(mod_file)
    assert mod is not None
    assert mod.total_functions == 2
    target = [f for f in mod.functions if f.name == "process_café"][0]
    assert target.cyclomatic_complexity >= 3
    assert target.cognitive_complexity >= 1


def test_very_large_function_analysis_performance(tmp_path: Path) -> None:
    """Handles 500+ LOC functions cleanly without error or excessive runtime."""
    lines = ["def giant_fn(x):"]
    for idx in range(520):
        lines.append(f"    v_{idx} = x + {idx}")
    lines.append("    return v_519")
    big_file = tmp_path / "giant.py"
    big_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    mod = ComplexityTracker().analyze_module(big_file)
    assert mod is not None
    assert mod.functions[0].lines_of_code >= 500
    assert mod.functions[0].cyclomatic_complexity == 1


def test_syntax_error_and_empty_module_skipped_safely(tmp_path: Path) -> None:
    """Syntax errors and function-less files return None without crashing."""
    bad = tmp_path / "broken.py"
    bad.write_text("def oops(:\n    pass\n", encoding="utf-8")
    assert ComplexityTracker().analyze_module(bad) is None

    constants_only = tmp_path / "constants.py"
    constants_only.write_text("X = 42\n", encoding="utf-8")
    assert ComplexityTracker().analyze_module(constants_only) is None


def test_analyze_codebase_hotspots_violations_and_summary(tmp_path: Path) -> None:
    """Codebase scan skips tests/, ranks hotspots descending, and summarizes cleanly."""
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_ignored.py").write_text("def t():\n    pass\n", encoding="utf-8")
    (tmp_path / "pkg.py").write_text(
        "class Worker:\n"
        "    def easy(self, x):\n"
        "        return x\n"
        "    def hard(self, a, b, c, d, e, f):\n"
        "        if a and b:\n"
        "            if c or d:\n"
        "                if e and f:\n"
        "                    return 1\n"
        "        return 0\n",
        encoding="utf-8",
    )

    tracker = ComplexityTracker(threshold=5)
    mods = tracker.analyze_codebase(tmp_path)
    assert len(mods) == 1
    summary = tracker.summarize(mods)
    assert summary.total_modules == 1
    assert summary.total_functions == 2
    assert summary.complex_functions == 1
    assert summary.max_complexity >= 6

    hotspots = tracker.get_hotspots(mods, top_n=1)
    assert len(hotspots) == 1
    assert hotspots[0].qualified_name == "Worker.hard"

    violations = tracker.get_violations(mods)
    assert len(violations) == 1
    assert violations[0].name == "hard"


def test_zero_division_protection_on_empty_codebase() -> None:
    """Empty module list produces zeroed summary without ZeroDivisionError."""
    summary = ComplexityTracker().summarize([])
    assert summary.total_modules == 0
    assert summary.total_functions == 0
    assert summary.average_complexity == 0.0
    assert summary.average_maintainability_index == 0.0
    assert summary.to_dict()["max_complexity"] == 0


def test_module_complexity_serialization() -> None:
    """ModuleComplexity.to_dict serializes nested functions cleanly."""
    fn = FunctionComplexity("f", "m.py", 1, 16, 12, 70.0, 40, True, "Cls")
    mod = ModuleComplexity("m.py", 16.0, 16, 1, 1, 70.0, 40, [fn])
    payload = mod.to_dict()
    assert payload["complex_functions"] == 1
    assert payload["functions"][0]["qualified_name"] == "Cls.f"
