#!/usr/bin/env python3
"""Publish generated Pact v3 JSON contracts to a Pact Broker via HTTP (W2-03).

Exits cleanly with status 0 and a clear warning when ``PACT_BROKER_BASE_URL`` is
unset unless ``--strict`` is passed, keeping local and unconfigured fork workflows safe.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PACTS_DIR = REPO_ROOT / "tests" / "contracts" / "pacts"


def _default_git_ref(args: list[str], fallback: str) -> str:
    try:
        out = subprocess.check_output(
            ["git", *args], cwd=REPO_ROOT, text=True, stderr=subprocess.DEVNULL
        )
        return out.strip() or fallback
    except (OSError, subprocess.SubprocessError):
        return fallback


def publish_pact_file(
    pact_file: Path,
    *,
    broker_url: str,
    consumer_version: str,
    branch: str | None = None,
    tag: str | None = None,
    token: str = "",
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Upload one Pact v3 contract file and optionally associate branch/tag metadata."""
    doc = json.loads(pact_file.read_text(encoding="utf-8"))
    consumer = str(doc["consumer"]["name"])
    provider = str(doc["provider"]["name"])
    base = broker_url.rstrip("/")

    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    own_client = client is None
    http = client or httpx.Client(timeout=20.0)
    try:
        put_url = f"{base}/pacts/provider/{provider}/consumer/{consumer}/version/{consumer_version}"
        resp = http.put(put_url, headers=headers, json=doc)
        resp.raise_for_status()

        if branch:
            branch_url = (
                f"{base}/pacticipants/{consumer}/branches/{branch}/versions/{consumer_version}"
            )
            b_resp = http.put(branch_url, headers=headers, json={})
            b_resp.raise_for_status()

        if tag:
            tag_url = f"{base}/pacticipants/{consumer}/versions/{consumer_version}/tags/{tag}"
            t_resp = http.put(tag_url, headers=headers, json={})
            t_resp.raise_for_status()
    finally:
        if own_client:
            http.close()

    return {
        "file": pact_file.name,
        "consumer": consumer,
        "provider": provider,
        "version": consumer_version,
        "branch": branch,
        "tag": tag,
        "status_code": resp.status_code,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Publish Pact v3 contracts to a Pact Broker.")
    parser.add_argument("--pact-dir", type=Path, default=DEFAULT_PACTS_DIR)
    parser.add_argument(
        "--broker-url",
        default=os.environ.get("PACT_BROKER_BASE_URL", "").strip(),
        help="Pact Broker base URL (defaults to $PACT_BROKER_BASE_URL)",
    )
    parser.add_argument(
        "--token",
        default=os.environ.get("PACT_BROKER_TOKEN", "").strip(),
        help="Optional Bearer token (defaults to $PACT_BROKER_TOKEN)",
    )
    parser.add_argument(
        "--version",
        default="",
        help="Consumer application version (defaults to short git SHA)",
    )
    parser.add_argument("--branch", default="", help="Optional consumer VCS branch")
    parser.add_argument("--tag", default="", help="Optional consumer version tag")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit with code 1 instead of 0 when broker URL is not configured",
    )
    args = parser.parse_args(argv)

    if not args.broker_url:
        msg = "WARNING: PACT_BROKER_BASE_URL is not set; skipping Pact contract publication."
        print(msg, file=sys.stderr)
        return 1 if args.strict else 0

    pact_files = sorted(args.pact_dir.glob("*.json"))
    if not pact_files:
        print(f"ERROR: No Pact JSON files found in {args.pact_dir}", file=sys.stderr)
        return 1

    version = args.version or _default_git_ref(["rev-parse", "--short", "HEAD"], "0.0.0-local")
    branch = args.branch or _default_git_ref(["rev-parse", "--abbrev-ref", "HEAD"], "")

    published: list[dict[str, Any]] = []
    with httpx.Client(timeout=20.0) as client:
        for pf in pact_files:
            result = publish_pact_file(
                pf,
                broker_url=args.broker_url,
                consumer_version=version,
                branch=branch or None,
                tag=args.tag or None,
                token=args.token,
                client=client,
            )
            published.append(result)
            print(
                f"Published {result['file']} "
                f"({result['consumer']} -> {result['provider']} @ {version}) "
                f"[HTTP {result['status_code']}]"
            )
    print(f"Successfully published {len(published)} contract(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
