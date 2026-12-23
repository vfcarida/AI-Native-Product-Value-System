"""Task 04 TDD tests: clean-venv extras, Makefile integrity, bump-version CLI, and DevEx scripts."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _pkg_names(entries: list[str]) -> set[str]:
    return {req.split(">=")[0].split("<")[0].split("[")[0].strip().lower() for req in entries}


def test_pyproject_defines_api_and_complete_dev_extras_while_preserving_slim_core() -> None:
    """[api] & [dev] extras cover control-plane, CLI, and QA tools; core stays slim."""
    data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    core = _pkg_names(data["project"]["dependencies"])
    for heavy in ("numpy", "pandas", "scipy", "scikit-learn", "spacy", "presidio-analyzer"):
        assert heavy not in core, f"Heavy dependency {heavy} leaked into core dependencies"

    extras = data["project"]["optional-dependencies"]
    assert "api" in extras, "Missing [api] optional dependency group"
    api_pkgs = _pkg_names(extras["api"])
    for pkg in ("fastapi", "uvicorn", "pyjwt", "cryptography"):
        assert pkg in api_pkgs, f"Missing {pkg} in [api] extra"

    dev_pkgs = _pkg_names(extras["dev"])
    for pkg in (
        "fastapi",
        "uvicorn",
        "pyjwt",
        "cryptography",
        "click",
        "rich",
        "psutil",
        "radon",
        "interrogate",
        "pytest",
        "ruff",
        "mypy",
    ):
        assert pkg in dev_pkgs, f"Missing {pkg} in [dev] extra for clean-venv onboarding"

    web_pkg = json.loads((REPO_ROOT / "web" / "package.json").read_text(encoding="utf-8"))
    assert "engines" in web_pkg and "24" in str(web_pkg["engines"].get("node", ""))


def test_makefile_has_zero_dead_tools_and_aligned_lint() -> None:
    """Makefile removes mkdocs/poetry/pytest_watch references and aligns line-length 100."""
    mk = (REPO_ROOT / "Makefile").read_text(encoding="utf-8")
    assert "mkdocs serve" not in mk
    assert "install-poetry:" not in mk
    assert "poetry install" not in mk
    assert "pytest_watch" not in mk
    assert "sphinx-autobuild" in mk
    assert "--line-length 100" in mk


def test_bump_version_cli_check_and_roundtrip_on_temp_copy(tmp_path: Path) -> None:
    """scripts/bump-version.py verifies live parity and atomically syncs a copied repo to 7.0.0."""
    script = REPO_ROOT / "scripts" / "bump-version.py"
    assert script.is_file(), "scripts/bump-version.py missing"

    check_proc = subprocess.run(
        [sys.executable, str(script), "--repo-root", str(REPO_ROOT), "--check"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert check_proc.returncode == 0, f"check failed:\n{check_proc.stdout}\n{check_proc.stderr}"

    # Mirror tracked version files into tmp_path and exercise bump to 7.0.0
    rel_files = (
        "src/product_value_system/__version__.py",
        "pyproject.toml",
        "web/package.json",
        "web/package-lock.json",
        "CITATION.cff",
        "deploy/helm/product-value-system/Chart.yaml",
        "deploy/helm/product-value-system/values-security-enhanced.yaml",
        "docs/conf.py",
    )
    for rel in rel_files:
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / rel, dst)

    bump_proc = subprocess.run(
        [sys.executable, str(script), "--repo-root", str(tmp_path), "7.0.0"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bump_proc.returncode == 0, f"bump failed:\n{bump_proc.stdout}\n{bump_proc.stderr}"

    recheck = subprocess.run(
        [sys.executable, str(script), "--repo-root", str(tmp_path), "--check"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert recheck.returncode == 0, f"recheck failed:\n{recheck.stdout}\n{recheck.stderr}"
    ver_py = (tmp_path / "src/product_value_system/__version__.py").read_text(encoding="utf-8")
    assert '__version__ = "7.0.0"' in ver_py
    pkg_json = json.loads((tmp_path / "web/package.json").read_text(encoding="utf-8"))
    assert pkg_json["version"] == "7.0.0"
    lock_data = json.loads((tmp_path / "web/package-lock.json").read_text(encoding="utf-8"))
    assert lock_data["version"] == "7.0.0"
    assert lock_data["packages"][""]["version"] == "7.0.0"


def test_powershell_devx_and_precommit_alignment() -> None:
    """PowerShell dev scripts resolve version dynamically & pre-commit keeps HybridDetector."""
    dev_ps1 = (REPO_ROOT / "scripts" / "dev-platform.ps1").read_text(encoding="utf-8")
    assert "v5.4.0" not in dev_ps1
    assert "__version__.py" in dev_ps1

    setup_ps1 = REPO_ROOT / "scripts" / "setup_dev_env.ps1"
    assert setup_ps1.is_file(), "scripts/setup_dev_env.ps1 missing"
    setup_text = setup_ps1.read_text(encoding="utf-8")
    assert ".[dev]" in setup_text or "dev," in setup_text

    precommit = (REPO_ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")
    assert "--line-length 100" in precommit
    assert "bump-version.py" in precommit

    hook_script = (REPO_ROOT / "scripts" / "pre-commit-secret-scan.py").read_text(encoding="utf-8")
    assert "HybridSecretDetector" in hook_script
