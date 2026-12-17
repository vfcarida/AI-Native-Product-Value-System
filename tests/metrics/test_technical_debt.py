"""High-precision tests for SQALE TechnicalDebtCalculator (target for >= 75% mutation score)."""

from __future__ import annotations

import pytest

from product_value_system.metrics.complexity_tracker import (
    FunctionComplexity,
    ModuleComplexity,
)
from product_value_system.metrics.technical_debt import (
    MINUTES_PER_PERSON_DAY,
    DebtItem,
    TechnicalDebtCalculator,
    sqale_rating,
)


@pytest.mark.parametrize(
    ("ratio", "expected"),
    [
        (0.0, "A"),
        (0.05, "A"),
        (0.051, "B"),
        (0.10, "B"),
        (0.101, "C"),
        (0.20, "C"),
        (0.201, "D"),
        (0.50, "D"),
        (0.501, "E"),
        (1.5, "E"),
    ],
)
def test_sqale_rating_exact_boundaries(ratio: float, expected: str) -> None:
    """Every SQALE rating cutoff (5%, 10%, 20%, 50%) is pinned at exact boundaries."""
    assert sqale_rating(ratio) == expected


def test_zero_debt_for_healthy_modules() -> None:
    """Modules at or below CC=15, cognitive=15, and MI>=65 accrue exactly 0.0 debt."""
    fn = FunctionComplexity("ok", "healthy.py", 10, 15, 15, 70.0, 100, False)
    mod = ModuleComplexity("healthy.py", 15.0, 15, 1, 0, 65.0, 100, [fn])

    report = TechnicalDebtCalculator().evaluate([mod])
    assert report.total_debt_minutes == 0.0
    assert report.total_debt_person_days == 0.0
    assert report.estimated_dev_minutes == 300.0
    assert report.debt_ratio == 0.0
    assert report.sqale_grade == "A"
    assert report.items == []
    assert report.top_priorities(5) == []


def test_cyclomatic_debt_exact_minutes_and_severity_cutoff() -> None:
    """CC > 15 costs 15 + 10*(cc-15) minutes; severity flips from high to critical above 25."""
    fn_high = FunctionComplexity("high_fn", "m.py", 5, 25, 10, 80.0, 50, True, "Svc")
    fn_crit = FunctionComplexity("crit_fn", "m.py", 40, 26, 10, 80.0, 50, True, "Svc")
    mod = ModuleComplexity("m.py", 25.5, 26, 2, 2, 80.0, 100, [fn_high, fn_crit])

    report = TechnicalDebtCalculator(cc_threshold=15, cognitive_threshold=15).evaluate([mod])
    assert len(report.items) == 2

    by_symbol = {item.symbol: item for item in report.items}
    high_item = by_symbol["Svc.high_fn"]
    crit_item = by_symbol["Svc.crit_fn"]

    assert high_item.category == "cyclomatic_complexity"
    assert high_item.severity == "high"
    assert high_item.remediation_minutes == pytest.approx(115.0)
    assert "25" in high_item.reason and "15" in high_item.reason

    assert crit_item.severity == "critical"
    assert crit_item.remediation_minutes == pytest.approx(125.0)
    assert report.total_debt_minutes == pytest.approx(240.0)
    assert report.total_debt_person_days == pytest.approx(240.0 / MINUTES_PER_PERSON_DAY)


def test_cognitive_debt_exact_formula_and_180_min_cap() -> None:
    """Cognitive debt = min(180, 10 + 5*(cog-15)) with medium severity."""
    fn_mid = FunctionComplexity("mid_cog", "c.py", 1, 10, 19, 80.0, 40, False)
    fn_cap = FunctionComplexity("cap_cog", "c.py", 50, 10, 80, 80.0, 40, False)
    mod = ModuleComplexity("c.py", 10.0, 10, 2, 0, 80.0, 80, [fn_mid, fn_cap])

    report = TechnicalDebtCalculator().evaluate([mod])
    by_sym = {i.symbol: i for i in report.items}
    assert by_sym["mid_cog"].category == "cognitive_complexity"
    assert by_sym["mid_cog"].severity == "medium"
    assert by_sym["mid_cog"].remediation_minutes == pytest.approx(30.0)
    assert by_sym["cap_cog"].remediation_minutes == pytest.approx(180.0)


def test_maintainability_debt_severity_and_240_min_cap() -> None:
    """MI < 65 adds min(240, deficit * 4.0) minutes; severity high below 35, medium at 35..64.9."""
    mod_med = ModuleComplexity("med.py", 5.0, 5, 1, 0, 35.0, 20, [])
    mod_high = ModuleComplexity("low.py", 5.0, 5, 1, 0, 34.9, 20, [])
    mod_cap = ModuleComplexity("zero.py", 5.0, 5, 1, 0, 0.0, 20, [])

    report = TechnicalDebtCalculator(mi_threshold=65.0).evaluate([mod_med, mod_high, mod_cap])
    by_file = {i.file: i for i in report.items}

    assert by_file["med.py"].symbol == "<module>"
    assert by_file["med.py"].lineno == 1
    assert by_file["med.py"].category == "maintainability"
    assert by_file["med.py"].severity == "medium"
    assert by_file["med.py"].remediation_minutes == pytest.approx(120.0)

    assert by_file["low.py"].severity == "high"
    assert by_file["low.py"].remediation_minutes == pytest.approx(120.4)

    assert by_file["zero.py"].severity == "high"
    assert by_file["zero.py"].remediation_minutes == pytest.approx(240.0)


def test_top_priorities_sorting_and_limit_zero() -> None:
    """top_priorities sorts descending by minutes and respects limit <= 0."""
    mod_a = ModuleComplexity("a.py", 5.0, 5, 1, 0, 50.0, 10, [])  # 60 min
    mod_b = ModuleComplexity("b.py", 5.0, 5, 1, 0, 25.0, 10, [])  # 160 min
    report = TechnicalDebtCalculator().evaluate([mod_a, mod_b])

    top1 = report.top_priorities(1)
    assert len(top1) == 1
    assert top1[0].file == "b.py"
    assert report.top_priorities(0) == []
    assert report.top_priorities(-3) == []


def test_debt_item_and_report_to_dict_serialization() -> None:
    """DebtItem and TechnicalDebtReport serialize exact rounded fields."""
    item = DebtItem("x.py", "fn", 12, "cyclomatic_complexity", "high", 45.67, "too complex")
    d_item = item.to_dict()
    assert d_item == {
        "file": "x.py",
        "symbol": "fn",
        "lineno": 12,
        "category": "cyclomatic_complexity",
        "severity": "high",
        "remediation_minutes": 45.7,
        "reason": "too complex",
    }

    mod = ModuleComplexity("x.py", 20.0, 20, 1, 1, 60.0, 0, [])
    rep = TechnicalDebtCalculator().evaluate([mod])
    payload = rep.to_dict()
    assert payload["item_count"] == 1
    assert payload["estimated_dev_minutes"] == 3.0
    assert payload["sqale_grade"] in {"A", "B", "C", "D", "E"}
    assert len(payload["top_priorities"]) == 1
