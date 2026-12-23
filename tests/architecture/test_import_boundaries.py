"""Evolutionary architecture fitness function: package import boundaries & cycle ratchet."""

from __future__ import annotations

import ast
import sys
from collections import defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_PKG = REPO_ROOT / "src" / "product_value_system"

# Tightened ratchet after cutting >= 5 bidirectional package cycles from baseline 17 in Task 07
MAX_BIDIRECTIONAL_PACKAGE_CYCLES = 13


def _collect_internal_package_edges() -> dict[str, set[str]]:
    edges: dict[str, set[str]] = defaultdict(set)
    for py_file in sorted(SRC_PKG.rglob("*.py")):
        rel = py_file.relative_to(SRC_PKG)
        if len(rel.parts) < 2:
            continue
        src_pkg = rel.parts[0]
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [
                    alias.name
                    for alias in node.names
                    if alias.name.startswith("product_value_system.")
                ]
            elif (
                isinstance(node, ast.ImportFrom)
                and node.module
                and node.module.startswith("product_value_system.")
            ):
                modules = [node.module]
            for mod in modules:
                dst_pkg = mod.split(".")[1]
                if dst_pkg != src_pkg:
                    edges[src_pkg].add(dst_pkg)
    return edges


def test_security_and_policy_never_import_outer_layers() -> None:
    """Core security/ and policy/ packages must never import api/, cli/, or adapters/."""
    edges = _collect_internal_package_edges()
    forbidden = {"api", "cli", "adapters"}
    for core_pkg in ("security", "policy"):
        violations = sorted(edges.get(core_pkg, set()) & forbidden)
        assert violations == [], f"{core_pkg}/ imported forbidden outer layers: {violations}"


def test_core_ports_is_pure_python_stdlib() -> None:
    """src/product_value_system/core/ports.py must contain zero third-party or app imports."""
    ports_file = SRC_PKG / "core" / "ports.py"
    assert ports_file.is_file(), "src/product_value_system/core/ports.py missing"
    tree = ast.parse(ports_file.read_text(encoding="utf-8"), filename=str(ports_file))
    stdlib = set(sys.stdlib_module_names)
    non_stdlib: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                if top not in stdlib:
                    non_stdlib.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                non_stdlib.append(f".{node.module or ''}")
            elif node.module:
                top = node.module.split(".")[0]
                if top not in stdlib:
                    non_stdlib.append(node.module)

    assert non_stdlib == [], f"core/ports.py must be stdlib-only, found: {non_stdlib}"


def test_bidirectional_package_import_cycles_below_ratchet() -> None:
    """Enforce architectural cycle ratchet strictly below legacy baseline of 17."""
    edges = _collect_internal_package_edges()
    pairs = sorted(
        {
            tuple(sorted((a, b)))
            for a, targets in edges.items()
            for b in targets
            if a in edges.get(b, set())
        }
    )
    assert len(pairs) <= MAX_BIDIRECTIONAL_PACKAGE_CYCLES, (
        f"Bidirectional package cycles ({len(pairs)}) exceeded ratchet "
        f"({MAX_BIDIRECTIONAL_PACKAGE_CYCLES}): {pairs}"
    )
