"""SQALE-inspired technical debt quantification driven by complexity metrics (W8-03)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from product_value_system.metrics.complexity_tracker import (
    FunctionComplexity,
    ModuleComplexity,
)

MINUTES_PER_PERSON_DAY = 480.0
DEVELOPMENT_MINUTES_PER_LOC = 3.0


def sqale_rating(debt_ratio: float) -> str:
    """Classify SQALE technical debt ratio into standard A-E maintainability ratings."""
    if debt_ratio <= 0.05:
        return "A"
    if debt_ratio <= 0.10:
        return "B"
    if debt_ratio <= 0.20:
        return "C"
    if debt_ratio <= 0.50:
        return "D"
    return "E"


@dataclass(frozen=True)
class DebtItem:
    """Single quantified refactoring debt item with estimated remediation minutes."""

    file: str
    symbol: str
    lineno: int
    category: str
    severity: str
    remediation_minutes: float
    reason: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize this debt item to a JSON-compatible dictionary."""
        return {
            "file": self.file,
            "symbol": self.symbol,
            "lineno": self.lineno,
            "category": self.category,
            "severity": self.severity,
            "remediation_minutes": round(self.remediation_minutes, 1),
            "reason": self.reason,
        }


@dataclass
class TechnicalDebtReport:
    """Portfolio-level SQALE technical debt summary and prioritized backlog."""

    total_debt_minutes: float
    total_debt_person_days: float
    estimated_dev_minutes: float
    debt_ratio: float
    sqale_grade: str
    items: list[DebtItem] = field(default_factory=list)

    def top_priorities(self, limit: int = 10) -> list[DebtItem]:
        """Return highest-impact debt items sorted by remediation cost descending."""
        return sorted(
            self.items,
            key=lambda item: (-item.remediation_minutes, item.file, item.lineno),
        )[: max(0, limit)]

    def to_dict(self) -> dict[str, Any]:
        """Serialize technical debt report to a JSON-compatible dictionary."""
        return {
            "total_debt_minutes": round(self.total_debt_minutes, 1),
            "total_debt_person_days": round(self.total_debt_person_days, 2),
            "estimated_dev_minutes": round(self.estimated_dev_minutes, 1),
            "debt_ratio": round(self.debt_ratio, 4),
            "sqale_grade": self.sqale_grade,
            "item_count": len(self.items),
            "top_priorities": [item.to_dict() for item in self.top_priorities(10)],
        }


class TechnicalDebtCalculator:
    """Quantify technical debt in remediation minutes and person-days using SQALE rules."""

    def __init__(
        self,
        *,
        cc_threshold: int = 15,
        cognitive_threshold: int = 15,
        mi_threshold: float = 65.0,
    ) -> None:
        self.cc_threshold = cc_threshold
        self.cognitive_threshold = cognitive_threshold
        self.mi_threshold = mi_threshold

    def evaluate(self, modules: list[ModuleComplexity]) -> TechnicalDebtReport:
        """Compute SQALE technical debt across analyzed complexity modules."""
        items: list[DebtItem] = []
        total_loc = 0

        for mod in modules:
            total_loc += max(1, mod.lines_of_code)
            self._collect_module_debt(mod, items)
            for fn in mod.functions:
                self._collect_function_debt(fn, items)

        total_minutes = sum(item.remediation_minutes for item in items)
        dev_minutes = max(1.0, total_loc * DEVELOPMENT_MINUTES_PER_LOC)
        ratio = total_minutes / dev_minutes

        return TechnicalDebtReport(
            total_debt_minutes=total_minutes,
            total_debt_person_days=total_minutes / MINUTES_PER_PERSON_DAY,
            estimated_dev_minutes=dev_minutes,
            debt_ratio=ratio,
            sqale_grade=sqale_rating(ratio),
            items=items,
        )

    def _collect_module_debt(self, mod: ModuleComplexity, items: list[DebtItem]) -> None:
        """Append module-level maintainability debt when MI falls below threshold."""
        if mod.maintainability_index >= self.mi_threshold:
            return
        deficit = self.mi_threshold - mod.maintainability_index
        minutes = min(240.0, round(deficit * 4.0, 1))
        severity = "high" if mod.maintainability_index < 35.0 else "medium"
        items.append(
            DebtItem(
                file=mod.file,
                symbol="<module>",
                lineno=1,
                category="maintainability",
                severity=severity,
                remediation_minutes=minutes,
                reason=(
                    f"Maintainability index {mod.maintainability_index:.1f} below "
                    f"target {self.mi_threshold:.0f}"
                ),
            )
        )

    def _collect_function_debt(self, fn: FunctionComplexity, items: list[DebtItem]) -> None:
        """Append function-level cyclomatic and cognitive complexity debt items."""
        if fn.cyclomatic_complexity > self.cc_threshold:
            excess = fn.cyclomatic_complexity - self.cc_threshold
            minutes = 15.0 + excess * 10.0
            severity = "critical" if fn.cyclomatic_complexity > 25 else "high"
            items.append(
                DebtItem(
                    file=fn.file,
                    symbol=fn.qualified_name,
                    lineno=fn.lineno,
                    category="cyclomatic_complexity",
                    severity=severity,
                    remediation_minutes=minutes,
                    reason=(
                        f"Cyclomatic complexity {fn.cyclomatic_complexity} exceeds "
                        f"threshold {self.cc_threshold}"
                    ),
                )
            )

        if fn.cognitive_complexity > self.cognitive_threshold:
            cog_excess = fn.cognitive_complexity - self.cognitive_threshold
            cog_minutes = min(180.0, 10.0 + cog_excess * 5.0)
            items.append(
                DebtItem(
                    file=fn.file,
                    symbol=fn.qualified_name,
                    lineno=fn.lineno,
                    category="cognitive_complexity",
                    severity="medium",
                    remediation_minutes=cog_minutes,
                    reason=(
                        f"Cognitive complexity {fn.cognitive_complexity} exceeds "
                        f"threshold {self.cognitive_threshold}"
                    ),
                )
            )


__all__ = [
    "DebtItem",
    "TechnicalDebtCalculator",
    "TechnicalDebtReport",
    "sqale_rating",
]
