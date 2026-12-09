#!/usr/bin/env python3
"""Record, re-record, or clean VCR.py YAML cassettes for W2-02 adapter integration tests.

Usage:
    python scripts/record_cassettes.py --provider openai --mode all
    python scripts/record_cassettes.py --provider anthropic --mode success_only
    python scripts/record_cassettes.py --provider gemini --mode errors_only --record-mode once
    python scripts/record_cassettes.py --clean --provider openai
    python scripts/record_cassettes.py --update-hashes
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from tests.integration_real.vcr_transport import (  # noqa: E402
    DEFAULT_CASSETTE_DIR,
    DEFAULT_HASHES_PATH,
    write_cassette_hashes,
)

_PROVIDER_FILES: dict[str, list[str]] = {
    "openai": ["tests/integration_real/test_openai_adapter_real.py"],
    "anthropic": ["tests/integration_real/test_anthropic_adapter_real.py"],
    "gemini": ["tests/integration_real/test_gemini_adapter_real.py"],
    "all": [
        "tests/integration_real/test_openai_adapter_real.py",
        "tests/integration_real/test_anthropic_adapter_real.py",
        "tests/integration_real/test_gemini_adapter_real.py",
        "tests/integration_real/test_adapter_parity.py",
    ],
}


def clean_cassettes(provider: str, cassette_dir: Path = DEFAULT_CASSETTE_DIR) -> int:
    """Remove recorded YAML cassettes matching ``provider`` (or all providers)."""
    if not cassette_dir.is_dir():
        print(f"Cassette directory does not exist: {cassette_dir}")
        return 0
    pattern = "*.yaml" if provider == "all" else f"{provider}_*.yaml"
    removed = 0
    for file_path in sorted(cassette_dir.glob(pattern)):
        file_path.unlink()
        removed += 1
    print(f"[OK] Removed {removed} cassette(s) matching {pattern!r} in {cassette_dir}")
    return removed


def build_pytest_command(provider: str, mode: str) -> list[str]:
    """Build deterministic pytest CLI invocation for cassette recording."""
    marker_parts = ["integration_real"]
    if provider != "all":
        marker_parts.append(provider)
    if mode == "success_only":
        marker_parts.append("not error")
    elif mode == "errors_only":
        marker_parts.append("error")
    marker_expr = " and ".join(marker_parts)
    return [
        sys.executable,
        "-m",
        "pytest",
        *_PROVIDER_FILES[provider],
        "-m",
        marker_expr,
        "-v",
        "--tb=short",
    ]


def record_cassettes(
    provider: str,
    mode: str,
    *,
    vcr_record_mode: str = "all",
    dry_run: bool = False,
    update_hashes: bool = True,
) -> int:
    """Execute pytest in VCR recording mode and optionally refresh ``.hashes.json``."""
    cmd = build_pytest_command(provider, mode)
    env = os.environ.copy()
    env["VCR_RECORD_MODE"] = vcr_record_mode

    print(
        f"Recording cassettes for provider={provider} mode={mode} "
        f"(VCR_RECORD_MODE={vcr_record_mode})"
    )
    print(f"Command: {' '.join(cmd)}")
    if dry_run:
        return 0

    proc = subprocess.run(cmd, cwd=str(REPO_ROOT), env=env, check=False)
    if proc.returncode != 0:
        print(
            "[FAIL] Cassette recording failed. Check provider API keys and network connectivity.",
            file=sys.stderr,
        )
        return proc.returncode

    if update_hashes and DEFAULT_CASSETTE_DIR.is_dir():
        hashes = write_cassette_hashes(DEFAULT_CASSETTE_DIR, DEFAULT_HASHES_PATH)
        print(f"[OK] Updated {len(hashes)} cassette digest(s) in {DEFAULT_HASHES_PATH}")

    print("[OK] Cassettes recorded successfully. Run `python scripts/validate_cassettes.py` next.")
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Record or clean VCR.py YAML cassettes (W2-02).")
    parser.add_argument(
        "--provider",
        choices=["openai", "anthropic", "gemini", "all"],
        default="all",
        help="Target LLM provider subset",
    )
    parser.add_argument(
        "--mode",
        choices=["all", "success_only", "errors_only"],
        default="all",
        help="Subset of integration tests to record",
    )
    parser.add_argument(
        "--record-mode",
        choices=["once", "new_episodes", "all", "none"],
        default="all",
        help="VCR_RECORD_MODE passed to pytest (default: all)",
    )
    parser.add_argument("--clean", action="store_true", help="Delete matching cassettes and exit")
    parser.add_argument(
        "--update-hashes",
        action="store_true",
        help="Only recompute tests/cassettes/.hashes.json and exit",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Print pytest command without running"
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.clean:
        clean_cassettes(args.provider)
        return 0
    if args.update_hashes:
        hashes = write_cassette_hashes(DEFAULT_CASSETTE_DIR, DEFAULT_HASHES_PATH)
        print(f"[OK] Wrote {len(hashes)} cassette SHA-256 hash(es) -> {DEFAULT_HASHES_PATH}")
        return 0
    return record_cassettes(
        args.provider,
        args.mode,
        vcr_record_mode=args.record_mode,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    raise SystemExit(main())
