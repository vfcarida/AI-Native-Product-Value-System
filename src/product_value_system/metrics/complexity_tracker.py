"""Code complexity tracking module (W8-03 / TEST-005).

Measures McCabe cyclomatic complexity (via Radon), SonarSource-style cognitive
complexity (recursive AST nesting analysis), and maintainability index across
Python functions, methods, modules, and full codebases.
"""

from __future__ import annotations

import ast
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import radon.complexity as rc
import radon.metrics as rm

logger = logging.getLogger(__name__)

_DEFAULT_EXCLUDES: tuple[str, ...] = (
    "tests",
    "__pycache__",
    ".venv",
    "venv",
    "build",
    "dist",
    "node_modules",
)

_CONTROL_FLOW_NODES = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler)
_NESTING_NODES = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.With,
    ast.AsyncWith,
    ast.Try,
    ast.ExceptHandler,
    ast.Lambda,
)


def grade_for_complexity(complexity: int) -> str:
    """Map McCabe cyclomatic complexity score to Radon-aligned grade (A-F)."""
    if complexity <= 5:
        return "A"
    if complexity <= 10:
        return "B"
    if complexity <= 15:
        return "C"
    if complexity <= 20:
        return "D"
    return "F"


@dataclass
class FunctionComplexity:
    """Complexity metrics for a single Python function or method."""

    name: str
    file: str
    lineno: int
    cyclomatic_complexity: int
    cognitive_complexity: int
    maintainability_index: float
    lines_of_code: int
    is_complex: bool
    classname: str = ""

    @property
    def qualified_name(self) -> str:
        """Return ``ClassName.method`` for methods or bare function name."""
        return f"{self.classname}.{self.name}" if self.classname else self.name

    @property
    def complexity_grade(self) -> str:
        """Return complexity letter grade (A through F)."""
        return grade_for_complexity(self.cyclomatic_complexity)

    def to_dict(self) -> dict[str, Any]:
        """Serialize function complexity metrics to a JSON-compatible dict."""
        return {
            "name": self.name,
            "qualified_name": self.qualified_name,
            "classname": self.classname,
            "file": self.file,
            "lineno": self.lineno,
            "cyclomatic_complexity": self.cyclomatic_complexity,
            "cognitive_complexity": self.cognitive_complexity,
            "maintainability_index": round(self.maintainability_index, 2),
            "lines_of_code": self.lines_of_code,
            "is_complex": self.is_complex,
            "grade": self.complexity_grade,
        }


@dataclass
class ModuleComplexity:
    """Aggregated complexity and maintainability metrics for a Python module."""

    file: str
    average_complexity: float
    max_complexity: int
    total_functions: int
    complex_functions: int
    maintainability_index: float
    lines_of_code: int
    functions: list[FunctionComplexity] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize module complexity metrics to a JSON-compatible dict."""
        return {
            "file": self.file,
            "average_complexity": round(self.average_complexity, 2),
            "max_complexity": self.max_complexity,
            "total_functions": self.total_functions,
            "complex_functions": self.complex_functions,
            "maintainability_index": round(self.maintainability_index, 2),
            "lines_of_code": self.lines_of_code,
            "functions": [fn.to_dict() for fn in self.functions],
        }


@dataclass
class CodebaseComplexitySummary:
    """Portfolio-level complexity statistics across an analyzed codebase."""

    total_modules: int
    total_functions: int
    complex_functions: int
    average_complexity: float
    max_complexity: int
    average_maintainability_index: float
    grade_distribution: dict[str, int]
    threshold: int = 15

    def to_dict(self) -> dict[str, Any]:
        """Serialize summary statistics to a JSON-compatible dict."""
        return {
            "total_modules": self.total_modules,
            "total_functions": self.total_functions,
            "complex_functions": self.complex_functions,
            "average_complexity": round(self.average_complexity, 2),
            "max_complexity": self.max_complexity,
            "average_maintainability_index": round(self.average_maintainability_index, 2),
            "grade_distribution": dict(self.grade_distribution),
            "threshold": self.threshold,
        }


def _cognitive_walk(node: ast.AST, nesting: int) -> int:
    """Recursively compute cognitive complexity with exact nesting increments."""
    score = 0
    for child in ast.iter_child_nodes(node):
        score += _score_child_node(child, nesting)
    return score


def _score_child_node(child: ast.AST, nesting: int) -> int:
    """Compute cognitive complexity contribution of a single AST child subtree."""
    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
        # Nested function increases nesting level for its body
        return _cognitive_walk(child, nesting + 1)

    increment = 0
    next_nesting = nesting

    if isinstance(child, _CONTROL_FLOW_NODES):
        increment += 1 + nesting
        next_nesting = nesting + 1
    elif isinstance(child, ast.BoolOp):
        increment += max(1, len(child.values) - 1)
    elif isinstance(child, ast.IfExp):
        increment += 1 + nesting
        next_nesting = nesting + 1
    elif isinstance(child, _NESTING_NODES):
        next_nesting = nesting + 1

    return increment + _cognitive_walk(child, next_nesting)


def _iter_functions(
    tree: ast.AST,
    classname: str = "",
) -> list[tuple[ast.FunctionDef | ast.AsyncFunctionDef, str]]:
    """Collect all top-level functions and class methods preserving class names."""
    found: list[tuple[ast.FunctionDef | ast.AsyncFunctionDef, str]] = []
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, ast.ClassDef):
            nested_name = f"{classname}.{node.name}" if classname else node.name
            found.extend(_iter_functions(node, nested_name))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found.append((node, classname))
    return found


def _should_skip_path(path: Path, exclude_dirs: tuple[str, ...]) -> bool:
    """Return True if any path segment matches excluded directory names."""
    excluded = set(exclude_dirs)
    return any(part in excluded for part in path.parts)


class ComplexityTracker:
    """Track McCabe cyclomatic, cognitive, and maintainability complexity metrics."""

    def __init__(self, threshold: int = 15) -> None:
        self.threshold = max(1, int(threshold))

    def analyze_function(
        self,
        node: ast.FunctionDef | ast.AsyncFunctionDef,
        file_path: str,
        *,
        classname: str = "",
    ) -> FunctionComplexity:
        """Analyze complexity metrics for a single AST function or method node.

        Args:
            node: Parsed ``ast.FunctionDef`` or ``ast.AsyncFunctionDef`` node.
            file_path: Path string identifying the owning module.
            classname: Optional enclosing class name for methods.

        Returns:
            Populated ``FunctionComplexity`` metrics dataclass.
        """
        source = ast.unparse(node)
        cyclomatic = self._compute_cyclomatic(source)
        cognitive = self._calculate_cognitive_complexity(node)
        mi_score = self._calculate_maintainability_index(source)
        loc = len(source.splitlines())

        return FunctionComplexity(
            name=node.name,
            file=file_path,
            lineno=getattr(node, "lineno", 1),
            cyclomatic_complexity=cyclomatic,
            cognitive_complexity=cognitive,
            maintainability_index=mi_score,
            lines_of_code=loc,
            is_complex=cyclomatic > self.threshold,
            classname=classname,
        )

    def analyze_module(self, file_path: Path) -> ModuleComplexity | None:
        """Analyze complexity of an entire Python module.

        Skips files with syntax errors gracefully (logging a warning) and returns
        ``None`` when a module defines no functions or methods.
        """
        try:
            source = file_path.read_text(encoding="utf-8")
            tree = ast.parse(source)
        except (OSError, UnicodeDecodeError, SyntaxError) as exc:
            logger.warning("Skipping %s during complexity analysis: %s", file_path, exc)
            return None

        raw_funcs = _iter_functions(tree)
        if not raw_funcs:
            return None

        normalized_path = file_path.as_posix()
        functions = [
            self.analyze_function(fn_node, normalized_path, classname=cls_name)
            for fn_node, cls_name in raw_funcs
        ]

        avg_cc = sum(f.cyclomatic_complexity for f in functions) / len(functions)
        max_cc = max(f.cyclomatic_complexity for f in functions)
        complex_count = sum(1 for f in functions if f.is_complex)
        module_mi = self._compute_module_mi(source)
        total_loc = sum(f.lines_of_code for f in functions)

        return ModuleComplexity(
            file=normalized_path,
            average_complexity=avg_cc,
            max_complexity=max_cc,
            total_functions=len(functions),
            complex_functions=complex_count,
            maintainability_index=module_mi,
            lines_of_code=total_loc,
            functions=functions,
        )

    def analyze_codebase(
        self,
        root_path: Path,
        *,
        exclude_dirs: tuple[str, ...] = _DEFAULT_EXCLUDES,
    ) -> list[ModuleComplexity]:
        """Analyze all Python modules recursively under ``root_path``."""
        results: list[ModuleComplexity] = []
        for py_file in sorted(root_path.rglob("*.py")):
            if _should_skip_path(py_file, exclude_dirs):
                continue
            mod = self.analyze_module(py_file)
            if mod is not None:
                results.append(mod)
        return results

    def get_hotspots(
        self,
        results: list[ModuleComplexity],
        top_n: int = 10,
    ) -> list[FunctionComplexity]:
        """Return the top ``top_n`` functions sorted by cyclomatic complexity descending."""
        all_funcs = [fn for mod in results for fn in mod.functions]
        all_funcs.sort(
            key=lambda fn: (-fn.cyclomatic_complexity, -fn.cognitive_complexity, fn.file, fn.lineno)
        )
        return all_funcs[: max(0, top_n)]

    def get_violations(
        self,
        results: list[ModuleComplexity],
        *,
        threshold: int | None = None,
    ) -> list[FunctionComplexity]:
        """Return all functions whose cyclomatic complexity exceeds ``threshold``."""
        limit = self.threshold if threshold is None else threshold
        violators = [
            fn for mod in results for fn in mod.functions if fn.cyclomatic_complexity > limit
        ]
        violators.sort(key=lambda fn: (-fn.cyclomatic_complexity, fn.file, fn.lineno))
        return violators

    def summarize(self, results: list[ModuleComplexity]) -> CodebaseComplexitySummary:
        """Compute aggregate complexity statistics across analyzed modules."""
        all_funcs = [fn for mod in results for fn in mod.functions]
        grades: dict[str, int] = {"A": 0, "B": 0, "C": 0, "D": 0, "F": 0}
        for fn in all_funcs:
            grades[fn.complexity_grade] = grades.get(fn.complexity_grade, 0) + 1

        total_funcs = len(all_funcs)
        avg_cc = (
            sum(fn.cyclomatic_complexity for fn in all_funcs) / total_funcs if total_funcs else 0.0
        )
        max_cc = max((fn.cyclomatic_complexity for fn in all_funcs), default=0)
        complex_count = sum(1 for fn in all_funcs if fn.cyclomatic_complexity > self.threshold)
        avg_mi = (
            sum(mod.maintainability_index for mod in results) / len(results) if results else 0.0
        )

        return CodebaseComplexitySummary(
            total_modules=len(results),
            total_functions=total_funcs,
            complex_functions=complex_count,
            average_complexity=avg_cc,
            max_complexity=max_cc,
            average_maintainability_index=avg_mi,
            grade_distribution=grades,
            threshold=self.threshold,
        )

    @staticmethod
    def _compute_cyclomatic(source: str) -> int:
        """Compute McCabe cyclomatic complexity for a Python function source snippet."""
        blocks = rc.cc_visit(source)
        return int(blocks[0].complexity) if blocks else 1

    @staticmethod
    def _calculate_cognitive_complexity(node: ast.FunctionDef | ast.AsyncFunctionDef) -> int:
        """Compute recursive nesting-aware cognitive complexity for a function node."""
        return _cognitive_walk(node, nesting=0)

    @staticmethod
    def _calculate_maintainability_index(source: str) -> float:
        """Compute bounded maintainability index (0-100) for a function snippet."""
        try:
            score = float(rm.mi_visit(source, multi=False))
            return max(0.0, min(100.0, score))
        except Exception:
            return 0.0

    @staticmethod
    def _compute_module_mi(source: str) -> float:
        """Compute bounded maintainability index (0-100) for a full module."""
        try:
            score = float(rm.mi_visit(source, multi=True))
            return max(0.0, min(100.0, score))
        except Exception:
            return 0.0


__all__ = [
    "CodebaseComplexitySummary",
    "ComplexityTracker",
    "FunctionComplexity",
    "ModuleComplexity",
    "grade_for_complexity",
]
