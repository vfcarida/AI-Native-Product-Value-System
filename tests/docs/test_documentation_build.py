"""Sphinx API documentation build, structure, search index, and coverage tests (W8-01)."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"


class TestSphinxDocumentationBuild:
    """Validate Sphinx infrastructure, API reference hierarchy, and HTML output."""

    def test_sphinx_infrastructure_files_present(self) -> None:
        for rel in (
            "docs/conf.py",
            "docs/Makefile",
            "docs/make.bat",
            "docs/index.rst",
            "docs/getting-started.rst",
            "docs/installation.rst",
            "docs/examples_index.rst",
            "docs/api/index.rst",
            "docs/guides/index.rst",
            ".readthedocs.yml",
            ".github/workflows/docs.yml",
        ):
            assert (REPO_ROOT / rel).exists(), f"Missing required documentation file: {rel}"

    def test_all_7_major_api_layers_documented_with_50_plus_autoclass(self) -> None:
        api_dir = DOCS_DIR / "api"
        expected = [
            "core",
            "orchestrator",
            "adapters",
            "security",
            "evaluation",
            "observability",
            "deployment",
        ]
        autoclass_count = 0
        for layer in expected:
            rst = api_dir / f"{layer}.rst"
            assert rst.exists(), f"Missing API layer reference: {rst}"
            text = rst.read_text(encoding="utf-8")
            autoclass_count += len(re.findall(r"^\.\.\s+autoclass::", text, flags=re.MULTILINE))
        assert autoclass_count >= 50, f"Expected >= 50 autoclass directives, got {autoclass_count}"

    def test_sphinx_html_build_succeeds_with_search_index(self, tmp_path: Path) -> None:
        pytest.importorskip("sphinx")
        out_dir = tmp_path / "html"
        doctree_dir = tmp_path / "doctrees"
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "sphinx",
                "-W",
                "--keep-going",
                "-b",
                "html",
                "-d",
                str(doctree_dir),
                str(DOCS_DIR),
                str(out_dir),
            ],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        assert proc.returncode == 0, f"Sphinx build failed:\n{proc.stderr}\n{proc.stdout}"
        assert (out_dir / "index.html").exists()
        assert (out_dir / "search.html").exists()
        assert (out_dir / "searchindex.js").exists()
        assert (out_dir / "api" / "index.html").exists()
        for layer in (
            "core",
            "orchestrator",
            "adapters",
            "security",
            "evaluation",
            "observability",
            "deployment",
        ):
            assert (out_dir / "api" / f"{layer}.html").exists()

        # Verify generated search index actually indexes documented classes
        search_js = (out_dir / "searchindex.js").read_text(encoding="utf-8")
        assert "outcometrackerservice" in search_js.lower()
        assert "advancedrouter" in search_js.lower()
        assert "owaspcompletecontroller" in search_js.lower()
