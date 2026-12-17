"""Executable validation tests for all 50+ zero-cost code examples in docs/examples/ (W8-01)."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLES_DIR = REPO_ROOT / "docs" / "examples"
EXAMPLE_FILES = sorted(EXAMPLES_DIR.glob("*.py"))


def test_at_least_50_code_examples_present() -> None:
    """Confirm at least 50 standalone Python examples exist under docs/examples/."""
    assert len(EXAMPLE_FILES) >= 50, f"Expected >= 50 examples, found {len(EXAMPLE_FILES)}"


@pytest.mark.parametrize("example_file", EXAMPLE_FILES, ids=[p.name for p in EXAMPLE_FILES])
def test_example_has_module_docstring_and_executes_cleanly(example_file: Path) -> None:
    """Verify each example has a module docstring and executes with exit code 0 at $0."""
    source = example_file.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(example_file))
    assert ast.get_docstring(tree), f"Example {example_file.name} missing module docstring"

    proc = subprocess.run(
        [sys.executable, str(example_file)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, (
        f"Example {example_file.name} failed (rc={proc.returncode}):\n"
        f"STDERR:\n{proc.stderr}\nSTDOUT:\n{proc.stdout}"
    )
    assert proc.stdout.strip(), f"Example {example_file.name} produced no output"
