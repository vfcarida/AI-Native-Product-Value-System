"""Tests for MaintainabilityAnalyzer and Halstead summaries (W8-03)."""

from __future__ import annotations

from pathlib import Path

import pytest

from product_value_system.metrics.maintainability import (
    MaintainabilityAnalyzer,
    maintainability_grade,
)


@pytest.mark.parametrize(
    ("score", "expected"),
    [
        (95.0, "A"),
        (85.0, "A"),
        (84.9, "B"),
        (65.0, "B"),
        (64.9, "C"),
        (0.0, "C"),
    ],
)
def test_maintainability_grade_thresholds(score: float, expected: str) -> None:
    """SEI/Radon Maintainability Index letter grades match exact boundaries."""
    assert maintainability_grade(score) == expected


def test_analyze_file_computes_mi_halstead_and_raw_loc(tmp_path: Path) -> None:
    """Clean documented module yields high MI, Halstead metrics, and comment ratio."""
    sample = tmp_path / "clean_mod.py"
    sample.write_text(
        '"""Well documented helper module."""\n\n'
        "# Compute sum safely\n"
        "def add(a: int, b: int) -> int:\n"
        '    """Return a + b."""\n'
        "    return a + b\n",
        encoding="utf-8",
    )

    analyzer = MaintainabilityAnalyzer(threshold=65.0)
    report = analyzer.analyze_file(sample)
    assert report is not None
    assert report.maintainability_index >= 65.0
    assert report.grade in {"A", "B"}
    assert report.needs_refactoring is False
    assert report.sloc > 0
    assert report.halstead.volume >= 0.0
    payload = report.to_dict()
    assert "halstead" in payload
    assert payload["grade"] == report.grade


def test_analyze_file_handles_syntax_error_gracefully(tmp_path: Path) -> None:
    """Syntax errors return None without raising."""
    bad = tmp_path / "bad.py"
    bad.write_text("def broken(:\n", encoding="utf-8")
    assert MaintainabilityAnalyzer().analyze_file(bad) is None


def test_analyze_codebase_and_low_maintainability_filter(tmp_path: Path) -> None:
    """Flags modules below configured MI threshold sorted worst-first."""
    (tmp_path / "a.py").write_text("def a(x):\n    return x + 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("def b(x):\n    return x * 2\n", encoding="utf-8")

    analyzer = MaintainabilityAnalyzer(threshold=101.0)
    reports = analyzer.analyze_codebase(tmp_path)
    assert len(reports) == 2
    low = analyzer.get_low_maintainability(reports)
    assert len(low) == 2
    assert low[0].maintainability_index <= low[1].maintainability_index
