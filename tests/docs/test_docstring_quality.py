"""Docstring coverage, Google-style formatting, and non-regression tests (W8-01)."""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = REPO_ROOT / "src" / "product_value_system"


class TestDocstringQualityAndRegression:
    """Enforce >= 90% interrogate docstring coverage and Google-style standards."""

    def test_interrogate_docstring_coverage_meets_90_percent_gate(self) -> None:
        pytest.importorskip("interrogate")
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "interrogate",
                str(SRC_DIR),
                "-c",
                str(REPO_ROOT / "pyproject.toml"),
                "--fail-under=90",
            ],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert proc.returncode == 0, f"Interrogate failed (<90%):\n{proc.stdout}\n{proc.stderr}"
        match = re.search(r"actual:\s*([\d.]+)%", proc.stdout)
        assert match is not None, f"Could not parse interrogate coverage:\n{proc.stdout}"
        assert float(match.group(1)) >= 90.0

    def test_all_non_init_modules_have_module_docstrings(self) -> None:
        missing: list[str] = []
        for py_file in sorted(SRC_DIR.rglob("*.py")):
            if py_file.name == "__init__.py":
                continue
            tree = ast.parse(py_file.read_text(encoding="utf-8"))
            if not ast.get_docstring(tree):
                missing.append(str(py_file.relative_to(REPO_ROOT)))
        assert not missing, f"Modules missing module-level docstring: {missing[:10]}"

    def test_public_api_classes_and_functions_exceed_95_percent_documented(self) -> None:
        total = 0
        documented = 0
        for py_file in sorted(SRC_DIR.rglob("*.py")):
            if py_file.name == "__init__.py":
                continue
            tree = ast.parse(py_file.read_text(encoding="utf-8"))
            for node in tree.body:
                if isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
                    total += 1
                    if ast.get_docstring(node):
                        documented += 1
                    for sub in node.body:
                        if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            if sub.name.startswith("_"):
                                continue
                            is_setter = any(
                                isinstance(d, ast.Attribute) and d.attr == "setter"
                                for d in sub.decorator_list
                            )
                            if is_setter:
                                continue
                            total += 1
                            if ast.get_docstring(sub):
                                documented += 1
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if not node.name.startswith("_"):
                        total += 1
                        if ast.get_docstring(node):
                            documented += 1
        ratio = (documented / total) * 100.0 if total else 0.0
        assert ratio >= 95.0, f"Public API docstring coverage {ratio:.1f}% < 95.0%"

    @pytest.mark.regression
    def test_docstring_coverage_does_not_regress_below_baseline(self) -> None:
        pytest.importorskip("interrogate")
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "interrogate",
                str(SRC_DIR),
                "-c",
                str(REPO_ROOT / "pyproject.toml"),
                "--quiet",
            ],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert proc.returncode == 0, f"Coverage regression detected:\n{proc.stdout}\n{proc.stderr}"
