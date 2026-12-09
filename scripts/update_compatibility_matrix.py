#!/usr/bin/env python3
"""Update the 6-adapter Pact compatibility matrix JSON after verification (W2-03)."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MATRIX = REPO_ROOT / "tests" / "contracts" / "compatibility_matrix.json"
VALID_STATUSES = ("verified_live", "verified_consumer_only", "degraded", "incompatible", "unknown")


def load_matrix(matrix_path: Path) -> dict[str, Any]:
    """Load and lightly validate ``compatibility_matrix.json``."""
    data = json.loads(matrix_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("adapters"), dict):
        raise ValueError(f"Invalid compatibility matrix format: {matrix_path}")
    return data


def update_adapter_entry(
    matrix: dict[str, Any],
    *,
    provider: str,
    api_version: str | None = None,
    status: str = "verified_live",
    contract_version: str | None = None,
    verified_at: str | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    """Return an updated copy of ``matrix`` with the target provider entry refreshed."""
    if status not in VALID_STATUSES:
        raise ValueError(f"Unsupported status {status!r}; expected one of {VALID_STATUSES}")
    adapters = matrix["adapters"]
    key_lookup = {k.lower(): k for k in adapters}
    canonical = key_lookup.get(provider.lower())
    if canonical is None:
        raise KeyError(
            f"Unknown provider {provider!r}; valid entries: {', '.join(sorted(adapters))}"
        )

    timestamp = verified_at or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    entry = dict(adapters[canonical])
    if api_version is not None:
        entry["current_api_version"] = api_version
    if contract_version is not None:
        entry["contract_version"] = contract_version
    entry["compatibility_status"] = status
    entry["last_verified"] = timestamp
    if status == "verified_live":
        entry["last_live_verified"] = timestamp
    if notes is not None:
        entry["notes"] = notes

    # Refresh interaction count directly from pact file if present relative to repo root
    pact_rel = entry.get("pact_file")
    if isinstance(pact_rel, str):
        pact_path = REPO_ROOT / pact_rel
        if pact_path.is_file():
            pact_doc = json.loads(pact_path.read_text(encoding="utf-8"))
            entry["interaction_count"] = len(pact_doc.get("interactions", []))

    updated = dict(matrix)
    updated["last_updated"] = timestamp
    updated_adapters = dict(adapters)
    updated_adapters[canonical] = entry
    updated["adapters"] = updated_adapters
    return updated


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Update tests/contracts/compatibility_matrix.json")
    parser.add_argument("--matrix", type=Path, default=DEFAULT_MATRIX, help="Matrix JSON path")
    parser.add_argument("--provider", required=True, help="Adapter key (e.g. openai, bedrock)")
    parser.add_argument("--api-version", default=None, help="Verified provider API version")
    parser.add_argument("--contract-version", default=None, help="SemVer contract version")
    parser.add_argument("--status", default="verified_live", choices=VALID_STATUSES)
    parser.add_argument("--notes", default=None, help="Optional verification notes")
    parser.add_argument("--timestamp", default=None, help="Override UTC ISO-8601 timestamp")
    args = parser.parse_args(argv)

    try:
        matrix = load_matrix(args.matrix)
        updated = update_adapter_entry(
            matrix,
            provider=args.provider,
            api_version=args.api_version,
            status=args.status,
            contract_version=args.contract_version,
            verified_at=args.timestamp,
            notes=args.notes,
        )
    except (FileNotFoundError, KeyError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    rendered = json.dumps(updated, indent=2, ensure_ascii=False) + "\n"
    args.matrix.write_text(rendered, encoding="utf-8", newline="\n")
    print(f"Updated {args.provider} -> status={args.status} in {args.matrix}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
