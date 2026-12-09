#!/usr/bin/env python3
"""Validate W3-01 SLO definitions YAML (syntax, count, targets, PromQL, runbooks, SHA-256)."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from product_value_system.monitoring.slo_engine import (
    HIGH_CARDINALITY_LABELS,
    SLODefinition,
    compute_slo_config_sha256,
    load_slo_definitions,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO_ROOT / "config" / "slo" / "slo_definitions.yaml"
DEFAULT_HASH = REPO_ROOT / "tests" / "fixtures" / ".slo_definitions_hash"
EXPECTED_CATEGORY_COUNTS = {"availability": 3, "latency": 4, "quality": 5, "business": 3}


def _check_balanced(expr: str) -> bool:
    pairs = {"(": ")", "[": "]", "{": "}"}
    stack: list[str] = []
    in_quote = False
    quote_char = ""
    for ch in expr:
        if in_quote:
            if ch == quote_char:
                in_quote = False
            continue
        if ch in ('"', "'"):
            in_quote = True
            quote_char = ch
        elif ch in pairs:
            stack.append(pairs[ch])
        elif ch in pairs.values():
            if not stack or stack.pop() != ch:
                return False
    return not in_quote and not stack


def validate_slo_file(
    config_path: Path,
    *,
    check_targets: bool = True,
    check_queries: bool = True,
    check_runbooks: bool = True,
    expected_count: int = 15,
    hash_path: Path | None = None,
) -> tuple[list[SLODefinition], list[str]]:
    """Return ``(definitions, errors)`` after running all selected SLO checks."""
    errors: list[str] = []
    try:
        definitions, _ = load_slo_definitions(config_path, include_disabled=True)
    except Exception as exc:
        return [], [f"Schema/syntax error: {exc}"]

    if expected_count > 0 and len(definitions) != expected_count:
        errors.append(f"Expected exactly {expected_count} SLOs, found {len(definitions)}")

    counts: dict[str, int] = {}
    for slo in definitions:
        counts[slo.category] = counts.get(slo.category, 0) + 1
        if check_targets:
            if slo.sli_unit == "ratio" and slo.comparison == "gte" and slo.target < 0.5:
                errors.append(f"{slo.id}: suspiciously low ratio target {slo.target}")
            if slo.sli_unit == "ratio" and slo.comparison == "lte" and slo.target > 0.5:
                errors.append(f"{slo.id}: suspiciously high inverted ratio target {slo.target}")
            if "total" in slo.error_budget and float(slo.error_budget["total"]) < 0.0:
                errors.append(f"{slo.id}: negative error_budget.total")
            if "tolerance" in slo.error_budget and float(slo.error_budget["tolerance"]) <= 0.0:
                errors.append(f"{slo.id}: error_budget.tolerance must be > 0")

        if check_queries:
            if not _check_balanced(slo.sli_metric_query):
                errors.append(f"{slo.id}: unbalanced brackets/quotes in metric_query")
            for bad_label in sorted(HIGH_CARDINALITY_LABELS):
                if re.search(rf"\b{bad_label}\b", slo.sli_metric_query):
                    errors.append(f"{slo.id}: forbidden high-cardinality label {bad_label!r}")

        if check_runbooks:
            if not slo.runbook_url.startswith("https://"):
                errors.append(f"{slo.id}: runbook_url must use https:// ({slo.runbook_url!r})")
            local_rb = REPO_ROOT / "docs" / "runbooks" / f"{slo.id}.md"
            if not local_rb.is_file():
                errors.append(f"{slo.id}: missing local runbook {local_rb}")

    if expected_count == 15 and counts != EXPECTED_CATEGORY_COUNTS:
        errors.append(f"Category count mismatch: got {counts}, expected {EXPECTED_CATEGORY_COUNTS}")

    if hash_path is not None:
        if not hash_path.is_file():
            errors.append(f"Missing SLO definitions SHA-256 lock file: {hash_path}")
        else:
            expected_hash = hash_path.read_text(encoding="utf-8").strip()
            actual_hash = compute_slo_config_sha256(config_path)
            if actual_hash != expected_hash:
                errors.append(
                    f"SHA-256 mismatch for {config_path}: expected {expected_hash}, "
                    f"got {actual_hash} (re-run with --update-hash after intentional edits)"
                )

    return definitions, errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate W3-01 SLO YAML definitions.")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--hash-file", type=Path, default=DEFAULT_HASH)
    parser.add_argument("--check-syntax", action="store_true", help="Parse YAML schema (always on)")
    parser.add_argument("--check-targets", action="store_true", help="Validate threshold ranges")
    parser.add_argument("--check-queries", action="store_true", help="Check PromQL syntax/labels")
    parser.add_argument("--check-runbooks", action="store_true", help="Verify local runbook files")
    parser.add_argument("--check-hash", action="store_true", help="Verify SHA-256 lock file")
    parser.add_argument("--update-hash", action="store_true", help="Write current LF SHA-256 lock")
    args = parser.parse_args(argv)

    run_all = not (
        args.check_syntax
        or args.check_targets
        or args.check_queries
        or args.check_runbooks
        or args.check_hash
    )
    definitions, errors = validate_slo_file(
        args.config,
        check_targets=run_all or args.check_targets,
        check_queries=run_all or args.check_queries,
        check_runbooks=run_all or args.check_runbooks,
        hash_path=args.hash_file if (run_all or args.check_hash) and not args.update_hash else None,
    )
    if errors:
        for err in errors:
            print(f"[FAIL] {err}", file=sys.stderr)
        return 1

    if args.update_hash:
        digest = compute_slo_config_sha256(args.config)
        args.hash_file.parent.mkdir(parents=True, exist_ok=True)
        args.hash_file.write_text(digest + "\n", encoding="utf-8", newline="\n")
        print(f"[OK] Updated {args.hash_file} -> {digest}")

    print(f"[OK] Validated {len(definitions)} SLO definitions in {args.config}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
