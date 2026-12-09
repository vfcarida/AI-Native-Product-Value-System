#!/usr/bin/env python3
"""Query the Pact Broker ``/matrix`` endpoint as a Can-I-Deploy release gate (W2-03).

Returns exit code 0 with a warning when ``PACT_BROKER_BASE_URL`` is unset unless
``--strict`` is passed. Returns exit code 0 when ``summary.deployable`` is true,
and exit code 1 when the consumer version has unverified or failed contracts.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx

REPO_ROOT = Path(__file__).resolve().parent.parent


def _default_version() -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=REPO_ROOT,
            text=True,
            stderr=subprocess.DEVNULL,
        )
        return out.strip() or "0.0.0-local"
    except (OSError, subprocess.SubprocessError):
        return "0.0.0-local"


def check_can_i_deploy(
    *,
    broker_url: str,
    pacticipant: str,
    version: str,
    to_environment: str = "production",
    token: str = "",
    client: httpx.Client | None = None,
) -> tuple[bool, str, dict[str, Any]]:
    """Query ``GET /matrix`` on a Pact Broker and return ``(deployable, reason, payload)``."""
    base = broker_url.rstrip("/")
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    params = (
        ("q[][pacticipant]", pacticipant),
        ("q[][version]", version),
        ("latestby", "cvp"),
        ("environment", to_environment),
    )
    own_client = client is None
    http = client or httpx.Client(timeout=20.0)
    try:
        resp = http.get(f"{base}/matrix", headers=headers, params=params)
        resp.raise_for_status()
        payload = resp.json()
    finally:
        if own_client:
            http.close()

    summary = payload.get("summary") or {}
    deployable = bool(summary.get("deployable", False))
    reason = str(summary.get("reason") or ("All contracts verified" if deployable else "Blocked"))
    return deployable, reason, payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pact Broker can-i-deploy verification gate.")
    parser.add_argument("--pacticipant", default="ProductValueSystem")
    parser.add_argument(
        "--version", default="", help="Consumer version (defaults to short git SHA)"
    )
    parser.add_argument("--to-environment", default="production")
    parser.add_argument(
        "--broker-url",
        default=os.environ.get("PACT_BROKER_BASE_URL", "").strip(),
    )
    parser.add_argument(
        "--token",
        default=os.environ.get("PACT_BROKER_TOKEN", "").strip(),
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail with exit code 1 when PACT_BROKER_BASE_URL is unset",
    )
    args = parser.parse_args(argv)

    if not args.broker_url:
        print(
            "WARNING: PACT_BROKER_BASE_URL is not set; skipping remote can-i-deploy broker gate.",
            file=sys.stderr,
        )
        return 1 if args.strict else 0

    version = args.version or _default_version()
    try:
        deployable, reason, _ = check_can_i_deploy(
            broker_url=args.broker_url,
            pacticipant=args.pacticipant,
            version=version,
            to_environment=args.to_environment,
            token=args.token,
        )
    except httpx.HTTPError as exc:
        print(f"ERROR: Failed querying Pact Broker matrix: {exc}", file=sys.stderr)
        return 1

    status_label = "YES (deployable)" if deployable else "NO (blocked)"
    print(f"can-i-deploy {args.pacticipant}@{version} -> {args.to_environment}: {status_label}")
    print(f"Reason: {reason}")
    return 0 if deployable else 1


if __name__ == "__main__":
    raise SystemExit(main())
