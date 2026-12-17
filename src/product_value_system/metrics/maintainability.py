"""Maintainability index, Halstead volume, and raw LOC analysis (W8-03)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import radon.metrics as rm
import radon.raw as rr

logger = logging.getLogger(__name__)


def maintainability_grade(score: float) -> str:
    """Map maintainability index (0-100) to SEI/Radon letter grade."""
    if score >= 85.0:
        return "A"
    if score >= 65.0:
        return "B"
    return "C"


@dataclass(frozen=True)
class HalsteadSummary:
    """Halstead software-science complexity summary for a Python module."""

    volume: float
    difficulty: float
    effort: float
    bugs_estimate: float
    time_seconds: float

    def to_dict(self) -> dict[str, float]:
        """Serialize Halstead metrics to rounded JSON-compatible values."""
        return {
            "volume": round(self.volume, 2),
            "difficulty": round(self.difficulty, 2),
            "effort": round(self.effort, 2),
            "bugs_estimate": round(self.bugs_estimate, 4),
            "time_seconds": round(self.time_seconds, 2),
        }


@dataclass(frozen=True)
class MaintainabilityReport:
    """Maintainability Index and raw structural metrics for a single module."""

    file: str
    maintainability_index: float
    grade: str
    sloc: int
    lloc: int
    comments: int
    comment_ratio: float
    halstead: HalsteadSummary
    needs_refactoring: bool

    def to_dict(self) -> dict[str, Any]:
        """Serialize this maintainability report to a JSON-compatible dictionary."""
        return {
            "file": self.file,
            "maintainability_index": round(self.maintainability_index, 2),
            "grade": self.grade,
            "sloc": self.sloc,
            "lloc": self.lloc,
            "comments": self.comments,
            "comment_ratio": round(self.comment_ratio, 3),
            "halstead": self.halstead.to_dict(),
            "needs_refactoring": self.needs_refactoring,
        }


class MaintainabilityAnalyzer:
    """Compute Maintainability Index, Halstead metrics, and LOC statistics."""

    def __init__(self, threshold: float = 65.0) -> None:
        self.threshold = float(threshold)

    def analyze_file(self, file_path: Path) -> MaintainabilityReport | None:
        """Analyze maintainability and Halstead metrics for one Python source file."""
        try:
            source = file_path.read_text(encoding="utf-8")
            mi_score = max(0.0, min(100.0, float(rm.mi_visit(source, multi=True))))
            raw = rr.analyze(source)
            h_res = rm.h_visit(source).total
        except (OSError, UnicodeDecodeError, SyntaxError, ValueError) as exc:
            logger.warning("Skipping %s during maintainability analysis: %s", file_path, exc)
            return None

        sloc = int(raw.sloc)
        comments = int(raw.comments) + int(raw.multi)
        comment_ratio = (comments / sloc) if sloc > 0 else 0.0
        halstead = HalsteadSummary(
            volume=float(h_res.volume),
            difficulty=float(h_res.difficulty),
            effort=float(h_res.effort),
            bugs_estimate=float(h_res.bugs),
            time_seconds=float(h_res.time),
        )
        return MaintainabilityReport(
            file=file_path.as_posix(),
            maintainability_index=mi_score,
            grade=maintainability_grade(mi_score),
            sloc=sloc,
            lloc=int(raw.lloc),
            comments=comments,
            comment_ratio=comment_ratio,
            halstead=halstead,
            needs_refactoring=mi_score < self.threshold,
        )

    def analyze_codebase(
        self,
        root_path: Path,
        *,
        exclude_dirs: tuple[str, ...] = ("tests", "__pycache__", ".venv", "build", "dist"),
    ) -> list[MaintainabilityReport]:
        """Analyze maintainability across all Python files under ``root_path``."""
        excluded = set(exclude_dirs)
        reports: list[MaintainabilityReport] = []
        for py_file in sorted(root_path.rglob("*.py")):
            if any(part in excluded for part in py_file.parts):
                continue
            rep = self.analyze_file(py_file)
            if rep is not None:
                reports.append(rep)
        return reports

    def get_low_maintainability(
        self,
        reports: list[MaintainabilityReport],
    ) -> list[MaintainabilityReport]:
        """Return modules below the maintainability threshold sorted worst-first."""
        flagged = [rep for rep in reports if rep.maintainability_index < self.threshold]
        flagged.sort(key=lambda rep: (rep.maintainability_index, rep.file))
        return flagged


__all__ = [
    "HalsteadSummary",
    "MaintainabilityAnalyzer",
    "MaintainabilityReport",
    "maintainability_grade",
]
