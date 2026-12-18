"""Tests for DevX setup scripts, VSCode integration, onboarding docs, and CC gate (W8-04)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from product_value_system.metrics.complexity_tracker import ComplexityTracker

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_setup_and_wizard_scripts_exist_and_generate_env_template(tmp_path: Path) -> None:
    """setup_dev_env.sh exists and generate_api_key_config.py generates safe .env template."""
    setup_sh = REPO_ROOT / "scripts" / "setup_dev_env.sh"
    assert setup_sh.exists()
    content = setup_sh.read_text(encoding="utf-8")
    assert "validate_dev_env.py" in content
    assert "setup_dev_env.sh" in content

    out_env = tmp_path / ".env.test"
    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "generate_api_key_config.py"),
            "--non-interactive",
            "--output",
            str(out_env),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert out_env.exists()
    env_text = out_env.read_text(encoding="utf-8")
    assert "ANTHROPIC_API_KEY=<your-anthropic-api-key>" in env_text
    assert "PVS_MODEL_PROVIDER=mock" in env_text


def test_validate_dev_env_script_passes_in_offline_mode() -> None:
    """scripts/validate_dev_env.py exits 0 with valid Python, deps, VSCode, and py.typed."""
    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "validate_dev_env.py"),
            "--skip-test-collect",
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Environment validation PASSED" in proc.stdout


def test_vscode_configuration_files_are_valid_json() -> None:
    """All 4 team VSCode config JSON files parse cleanly with expected keys."""
    settings = json.loads((REPO_ROOT / ".vscode" / "settings.json").read_text(encoding="utf-8"))
    assert settings["python.testing.pytestEnabled"] is True
    assert "${workspaceFolder}/src" in settings["python.analysis.extraPaths"]

    extensions = json.loads((REPO_ROOT / ".vscode" / "extensions.json").read_text(encoding="utf-8"))
    assert "ms-python.vscode-pylance" in extensions["recommendations"]
    assert "charliermarsh.ruff" in extensions["recommendations"]

    launch = json.loads((REPO_ROOT / ".vscode" / "launch.json").read_text(encoding="utf-8"))
    names = {cfg["name"] for cfg in launch["configurations"]}
    assert "Python: Interactive REPL (pvs-repl)" in names

    tasks = json.loads((REPO_ROOT / ".vscode" / "tasks.json").read_text(encoding="utf-8"))
    labels = {task["label"] for task in tasks["tasks"]}
    assert any("Diagnostics" in lbl for lbl in labels)


def test_pep561_py_typed_and_onboarding_guides_and_tools_exist() -> None:
    """py.typed marker, 5 onboarding guides, and tools/ wrappers exist."""
    expected = [
        REPO_ROOT / "src" / "product_value_system" / "py.typed",
        REPO_ROOT / "tools" / "pvs-debug",
        REPO_ROOT / "tools" / "pvs-dev",
        REPO_ROOT / "docs" / "onboarding" / "index.md",
        REPO_ROOT / "docs" / "onboarding" / "dev_environment_setup.md",
        REPO_ROOT / "docs" / "onboarding" / "architecture_walkthrough.md",
        REPO_ROOT / "docs" / "onboarding" / "first_contribution.md",
        REPO_ROOT / "docs" / "onboarding" / "checklist.md",
    ]
    for path in expected:
        assert path.exists(), f"Missing W8-04 file: {path}"


def test_all_new_devx_modules_satisfy_cc_15_quality_gate() -> None:
    """Every newly added W8-04 DevX Python module has max cyclomatic complexity <= 15."""
    tracker = ComplexityTracker(threshold=15)
    modules = tracker.analyze_codebase(REPO_ROOT / "src" / "product_value_system" / "devx")
    assert len(modules) >= 8
    for mod in modules:
        assert mod.max_complexity <= 15, f"{mod.file} exceeded CC 15 (max={mod.max_complexity})"
