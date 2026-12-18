#!/usr/bin/env python3
"""Validate local developer environment readiness (W8-04 / DEVX-001)."""

from __future__ import annotations

import argparse
import importlib
import os
import subprocess
import sys
from pathlib import Path

from rich.console import Console

ROOT = Path(__file__).resolve().parents[1]


def check_python_version(console: Console) -> bool:
    """Verify Python runtime is 3.12 or higher."""
    ver = sys.version_info
    if (ver.major, ver.minor) < (3, 12):
        console.print(f"[red]FAIL[/red] Python 3.12+ required (found {ver.major}.{ver.minor})")
        return False
    console.print(f"[green]PASS[/green] Python {ver.major}.{ver.minor}.{ver.micro}")
    return True


def check_dependencies(console: Console) -> bool:
    """Verify core, testing, diagnostics, quality, and DevX packages import cleanly."""
    required = (
        "product_value_system",
        "pytest",
        "rich",
        "click",
        "radon",
        "prompt_toolkit",
    )
    missing: list[str] = []
    for mod in required:
        try:
            importlib.import_module(mod)
        except ImportError:
            missing.append(mod)
    if missing:
        console.print(f"[red]FAIL[/red] Missing packages: {', '.join(missing)}")
        console.print('  Fix: pip install -e ".[dev,docs,quality,diagnostics,devx]"')
        return False
    console.print(f"[green]PASS[/green] All {len(required)} required DevX/test packages installed")
    return True


def check_environment_variables(console: Console, *, strict_keys: bool = False) -> bool:
    """Check LLM API key availability (advisory in offline $0 mock mode by default)."""
    env_vars = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY")
    configured = [
        var for var in env_vars if os.getenv(var, "").strip() and "<your-" not in os.getenv(var, "")
    ]
    if configured:
        console.print(f"[green]PASS[/green] Live provider keys configured: {', '.join(configured)}")
        return True
    if strict_keys:
        console.print(
            "[red]FAIL[/red] No live LLM API keys configured (ANTHROPIC_API_KEY / OPENAI_API_KEY)."
        )
        console.print("  Fix: python scripts/generate_api_key_config.py")
        return False
    console.print(
        "[yellow]WARN[/yellow] No live LLM API keys set — offline $0 mock mode ready "
        "(run `python scripts/generate_api_key_config.py` to configure live providers)."
    )
    return True


def check_vscode_and_typing(console: Console) -> bool:
    """Verify IDE integration files (.vscode/) and PEP 561 py.typed marker exist."""
    expected = (
        ROOT / ".vscode" / "settings.json",
        ROOT / ".vscode" / "extensions.json",
        ROOT / ".vscode" / "launch.json",
        ROOT / ".vscode" / "tasks.json",
        ROOT / "src" / "product_value_system" / "py.typed",
    )
    missing = [p.relative_to(ROOT).as_posix() for p in expected if not p.exists()]
    if missing:
        console.print(f"[yellow]WARN[/yellow] Missing IDE files: {', '.join(missing)}")
        return False
    console.print("[green]PASS[/green] VSCode configuration and PEP 561 py.typed marker present")
    return True


def check_tests_collectible(console: Console) -> bool:
    """Verify pytest collects local DevX tests quickly without import errors."""
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "tests/devx/", "--co", "-q"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except Exception as exc:
        console.print(f"[red]FAIL[/red] Test collection error: {exc}")
        return False

    if proc.returncode == 0:
        console.print("[green]PASS[/green] Test suite collection verified (tests/devx/)")
        return True
    console.print("[red]FAIL[/red] Test collection failed")
    return False


def main(argv: list[str] | None = None) -> int:
    """Execute all local environment validation checks and return POSIX exit code."""
    parser = argparse.ArgumentParser(description="Validate local DevX environment readiness.")
    parser.add_argument(
        "--strict-keys",
        action="store_true",
        help="Fail when live LLM provider API keys are unset.",
    )
    parser.add_argument(
        "--skip-test-collect",
        action="store_true",
        help="Skip pytest collection probe for fast smoke checks.",
    )
    args = parser.parse_args(argv)

    console = Console()
    console.print("\n[bold]Validating Product Value System Developer Environment[/bold]\n")

    results = [
        check_python_version(console),
        check_dependencies(console),
        check_environment_variables(console, strict_keys=args.strict_keys),
        check_vscode_and_typing(console),
    ]
    if not args.skip_test_collect:
        results.append(check_tests_collectible(console))

    if all(results):
        console.print("\n[bold green]Environment validation PASSED.[/bold green]\n")
        return 0
    console.print("\n[bold red]Environment validation FAILED.[/bold red]\n")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
