"""Historical code-quality trend tracking and regression gate comparison (W8-03)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from product_value_system.metrics.complexity_tracker import (
    ComplexityTracker,
    ModuleComplexity,
)
from product_value_system.metrics.technical_debt import (
    TechnicalDebtCalculator,
    TechnicalDebtReport,
)


@dataclass(frozen=True)
class TrendSnapshot:
    """Point-in-time snapshot of codebase complexity, maintainability, and debt."""

    timestamp: str
    commit_sha: str
    total_modules: int
    total_functions: int
    average_complexity: float
    max_complexity: int
    complex_functions: int
    average_mi: float
    debt_person_days: float
    mutation_score: float | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize snapshot to a JSON-compatible dictionary."""
        return {
            "timestamp": self.timestamp,
            "commit_sha": self.commit_sha,
            "total_modules": self.total_modules,
            "total_functions": self.total_functions,
            "average_complexity": round(self.average_complexity, 3),
            "max_complexity": self.max_complexity,
            "complex_functions": self.complex_functions,
            "average_mi": round(self.average_mi, 2),
            "debt_person_days": round(self.debt_person_days, 2),
            "mutation_score": (
                round(self.mutation_score, 2) if self.mutation_score is not None else None
            ),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TrendSnapshot:
        """Reconstruct a ``TrendSnapshot`` from parsed JSON metadata."""
        raw_mut = data.get("mutation_score")
        return cls(
            timestamp=str(data.get("timestamp", "")),
            commit_sha=str(data.get("commit_sha", "unknown")),
            total_modules=int(data["total_modules"]),
            total_functions=int(data["total_functions"]),
            average_complexity=float(data["average_complexity"]),
            max_complexity=int(data["max_complexity"]),
            complex_functions=int(data["complex_functions"]),
            average_mi=float(data["average_mi"]),
            debt_person_days=float(data.get("debt_person_days", 0.0)),
            mutation_score=float(raw_mut) if raw_mut is not None else None,
        )


@dataclass
class TrendComparison:
    """Comparison between a committed baseline snapshot and current measurements."""

    baseline: TrendSnapshot
    current: TrendSnapshot
    delta_avg_complexity: float
    delta_max_complexity: int
    delta_complex_functions: int
    delta_avg_mi: float
    delta_debt_days: float
    regressed: bool
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize trend comparison outcome to a JSON-compatible dictionary."""
        return {
            "regressed": self.regressed,
            "reasons": list(self.reasons),
            "delta_avg_complexity": round(self.delta_avg_complexity, 3),
            "delta_max_complexity": self.delta_max_complexity,
            "delta_complex_functions": self.delta_complex_functions,
            "delta_avg_mi": round(self.delta_avg_mi, 2),
            "delta_debt_days": round(self.delta_debt_days, 2),
            "baseline": self.baseline.to_dict(),
            "current": self.current.to_dict(),
        }


class TrendTracker:
    """Create, persist, and compare historical code-quality trend snapshots."""

    def __init__(self, threshold: int = 15) -> None:
        self._tracker = ComplexityTracker(threshold=threshold)
        self._debt = TechnicalDebtCalculator(cc_threshold=threshold)

    def create_snapshot(
        self,
        modules: list[ModuleComplexity],
        *,
        debt_report: TechnicalDebtReport | None = None,
        commit_sha: str = "local",
        mutation_score: float | None = None,
    ) -> TrendSnapshot:
        """Build a timestamped ``TrendSnapshot`` from analyzed complexity modules."""
        summary = self._tracker.summarize(modules)
        resolved_debt = debt_report if debt_report is not None else self._debt.evaluate(modules)
        return TrendSnapshot(
            timestamp=datetime.now(UTC).isoformat(),
            commit_sha=commit_sha,
            total_modules=summary.total_modules,
            total_functions=summary.total_functions,
            average_complexity=summary.average_complexity,
            max_complexity=summary.max_complexity,
            complex_functions=summary.complex_functions,
            average_mi=summary.average_maintainability_index,
            debt_person_days=resolved_debt.total_debt_person_days,
            mutation_score=mutation_score,
        )

    @staticmethod
    def save_snapshot(snapshot: TrendSnapshot, path: Path) -> None:
        """Write a single ``TrendSnapshot`` JSON file to disk."""
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(snapshot.to_dict(), indent=2) + "\n", encoding="utf-8")

    @staticmethod
    def load_snapshot(path: Path) -> TrendSnapshot:
        """Load a ``TrendSnapshot`` from a JSON file."""
        return TrendSnapshot.from_dict(json.loads(path.read_text(encoding="utf-8")))

    @staticmethod
    def append_history(snapshot: TrendSnapshot, history_path: Path) -> None:
        """Append a ``TrendSnapshot`` as a JSONL record to a trend history log."""
        history_path.parent.mkdir(parents=True, exist_ok=True)
        with history_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(snapshot.to_dict()) + "\n")

    @staticmethod
    def load_history(history_path: Path) -> list[TrendSnapshot]:
        """Load all historical ``TrendSnapshot`` records from a JSONL file."""
        if not history_path.exists():
            return []
        entries: list[TrendSnapshot] = []
        for raw_line in history_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if line:
                entries.append(TrendSnapshot.from_dict(json.loads(line)))
        return entries

    @staticmethod
    def compare(
        baseline: TrendSnapshot,
        current: TrendSnapshot,
        *,
        avg_tolerance_pct: float = 5.0,
        allow_complex_increase: int = 0,
        mi_drop_tolerance: float = 2.0,
        debt_increase_tolerance_days: float = 0.25,
    ) -> TrendComparison:
        """Evaluate whether ``current`` regressed compared to ``baseline``.

        Blocks regressions on average complexity, complex function count,
        maximum complexity (> 15), Maintainability Index drops exceeding
        ``mi_drop_tolerance`` points, and SQALE technical debt increases
        exceeding ``debt_increase_tolerance_days`` person-days.
        """
        delta_avg = current.average_complexity - baseline.average_complexity
        delta_max = current.max_complexity - baseline.max_complexity
        delta_complex = current.complex_functions - baseline.complex_functions
        delta_mi = current.average_mi - baseline.average_mi
        delta_debt = current.debt_person_days - baseline.debt_person_days

        reasons: list[str] = []
        allowed_avg = baseline.average_complexity * (1.0 + avg_tolerance_pct / 100.0)
        if baseline.average_complexity > 0 and current.average_complexity > allowed_avg:
            reasons.append(
                f"Average complexity increased from {baseline.average_complexity:.2f} "
                f"to {current.average_complexity:.2f} (>{avg_tolerance_pct:.1f}% tolerance)"
            )
        if delta_complex > allow_complex_increase:
            reasons.append(
                f"Complex functions (>threshold) increased by +{delta_complex} "
                f"({baseline.complex_functions} -> {current.complex_functions})"
            )
        if delta_max > 0 and current.max_complexity > 15:
            reasons.append(
                f"Maximum function complexity increased from {baseline.max_complexity} "
                f"to {current.max_complexity}"
            )
        if baseline.average_mi > 0 and delta_mi < -mi_drop_tolerance:
            reasons.append(
                f"Average Maintainability Index dropped from {baseline.average_mi:.2f} "
                f"to {current.average_mi:.2f} (delta={delta_mi:.2f}, "
                f"tolerance=-{mi_drop_tolerance:.2f})"
            )
        if delta_debt > debt_increase_tolerance_days:
            reasons.append(
                f"Technical debt increased from {baseline.debt_person_days:.2f}d "
                f"to {current.debt_person_days:.2f}d (+{delta_debt:.2f}d > "
                f"{debt_increase_tolerance_days:.2f}d tolerance)"
            )

        return TrendComparison(
            baseline=baseline,
            current=current,
            delta_avg_complexity=delta_avg,
            delta_max_complexity=delta_max,
            delta_complex_functions=delta_complex,
            delta_avg_mi=delta_mi,
            delta_debt_days=delta_debt,
            regressed=bool(reasons),
            reasons=reasons,
        )


__all__ = [
    "TrendComparison",
    "TrendSnapshot",
    "TrendTracker",
]
