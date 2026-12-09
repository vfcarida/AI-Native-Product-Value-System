#!/usr/bin/env python3
"""Orchestrate opt-in live provider Pact v3 verification across 1 or all 6 adapters (W2-03)."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PROVIDER_DIR = REPO_ROOT / "tests" / "contracts" / "provider"
MATRIX_SCRIPT = REPO_ROOT / "scripts" / "update_compatibility_matrix.py"

PROVIDER_TEST_FILES: dict[str, Path] = {
    "openai": PROVIDER_DIR / "test_verify_openai.py",
    "anthropic": PROVIDER_DIR / "test_verify_anthropic.py",
    "gemini": PROVIDER_DIR / "test_verify_gemini.py",
    "bedrock": PROVIDER_DIR / "test_verify_bedrock.py",
    "azure_openai": PROVIDER_DIR / "test_verify_azure_openai.py",
    "ollama": PROVIDER_DIR / "test_verify_ollama.py",
}


def build_pytest_command(providers: list[str], extra_args: list[str] | None = None) -> list[str]:
    """Build the ``pytest`` command targeting the selected provider verification files."""
    targets = [str(PROVIDER_TEST_FILES[p]) for p in providers]
    cmd = [sys.executable, "-m", "pytest", *targets, "-v", "-m", "contract_provider"]
    if extra_args:
        cmd.extend(extra_args)
    return cmd


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Pact v3 provider verification suites.")
    parser.add_argument(
        "--provider",
        default="all",
        choices=["all", *sorted(PROVIDER_TEST_FILES)],
        help="Target LLM provider or 'all'",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Set RUN_REAL_INTEGRATION_TESTS=1 for this run",
    )
    parser.add_argument(
        "--publish",
        action="store_true",
        help="Set PUBLISH_VERIFICATION_RESULTS=1 when publishing to Pact Broker",
    )
    parser.add_argument(
        "--update-matrix",
        action="store_true",
        help="Update compatibility_matrix.json with verified_live/degraded result per provider",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print resolved pytest command(s) without executing",
    )
    args = parser.parse_args(argv)

    selected = sorted(PROVIDER_TEST_FILES) if args.provider == "all" else [args.provider]
    env = dict(os.environ)
    if args.live:
        env["RUN_REAL_INTEGRATION_TESTS"] = "1"
    if args.publish:
        env["PUBLISH_VERIFICATION_RESULTS"] = "1"

    overall_rc = 0
    for provider in selected:
        cmd = build_pytest_command([provider])
        if args.dry_run:
            print("DRY-RUN:", " ".join(cmd))
            continue

        proc = subprocess.run(cmd, cwd=REPO_ROOT, env=env, check=False)
        # pytest exit code 5 means all selected tests were deselected; skipped yields exit 0
        if proc.returncode != 0:
            overall_rc = proc.returncode
        if args.update_matrix and env.get("RUN_REAL_INTEGRATION_TESTS") == "1":
            status = "verified_live" if proc.returncode == 0 else "degraded"
            subprocess.run(
                [sys.executable, str(MATRIX_SCRIPT), "--provider", provider, "--status", status],
                cwd=REPO_ROOT,
                check=False,
            )
    return overall_rc


if __name__ == "__main__":
    raise SystemExit(main())
