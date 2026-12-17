#!/usr/bin/env python3
"""Enforce complexity, maintainability, and trend regression quality gates (W8-03)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from product_value_system.metrics.complexity_tracker import ComplexityTracker  # noqa: E402
from product_value_system.metrics.technical_debt import TechnicalDebtCalculator  # noqa: E402
from product_value_system.metrics.trends import TrendTracker  # noqa: E402


def evaluate_changed_files(
    changed_files: list[str],
    *,
    threshold: int,
) -> list[dict[str, Any]]:
    """Return complexity violations strictly exceeding ``threshold`` in changed Python files."""
    tracker = ComplexityTracker(threshold=threshold)
    violations: list[dict[str, Any]] = []
    for raw in changed_files:
        path = Path(raw)
        if not path.is_absolute():
            path = ROOT / path
        if not path.exists() or path.suffix != ".py":
            continue
        if "tests" in path.parts:
            continue
        mod = tracker.analyze_module(path)
        if mod is None:
            continue
        for fn in mod.functions:
            if fn.cyclomatic_complexity > threshold:
                violations.append(fn.to_dict())
    return violations


def main(argv: list[str] | None = None) -> int:
    """Run complexity quality gates and return POSIX exit code (0=pass, 1=fail)."""
    parser = argparse.ArgumentParser(description="Enforce code complexity & trend quality gates.")
    parser.add_argument(
        "--source",
        type=Path,
        default=ROOT / "src" / "product_value_system",
        help="Source package root to analyze.",
    )
    parser.add_argument("--threshold", type=int, default=15, help="Max cyclomatic complexity.")
    parser.add_argument(
        "--mi-threshold",
        type=float,
        default=65.0,
        help="Maintainability index advisory warning threshold.",
    )
    parser.add_argument(
        "--baseline",
        type=Path,
        default=ROOT / "config" / "quality_baseline.json",
        help="Baseline trend snapshot JSON path.",
    )
    parser.add_argument(
        "--changed-files",
        nargs="*",
        default=[],
        help="Changed Python files in PR subject to strict CC <= threshold enforcement.",
    )
    parser.add_argument(
        "--strict-all",
        action="store_true",
        help="Fail if ANY function across the entire codebase exceeds --threshold.",
    )
    parser.add_argument(
        "--write-baseline",
        action="store_true",
        help="Write the current measurement snapshot to --baseline and exit 0.",
    )
    parser.add_argument(
        "--commit-sha",
        default="local",
        help="Optional git commit SHA recorded in snapshot metadata.",
    )
    parser.add_argument(
        "--json-report",
        type=Path,
        default=None,
        help="Optional path to write full JSON quality gate report.",
    )
    args = parser.parse_args(argv)

    tracker = ComplexityTracker(threshold=args.threshold)
    debt_calc = TechnicalDebtCalculator(cc_threshold=args.threshold, mi_threshold=args.mi_threshold)
    trend_tracker = TrendTracker(threshold=args.threshold)

    modules = tracker.analyze_codebase(args.source)
    summary = tracker.summarize(modules)
    debt_report = debt_calc.evaluate(modules)
    snapshot = trend_tracker.create_snapshot(
        modules,
        debt_report=debt_report,
        commit_sha=args.commit_sha,
    )

    if args.write_baseline:
        trend_tracker.save_snapshot(snapshot, args.baseline)
        print(f"Saved quality baseline snapshot to {args.baseline}: {snapshot.to_dict()}")
        return 0

    failures: list[str] = []
    warnings: list[str] = []

    changed_violations = evaluate_changed_files(args.changed_files, threshold=args.threshold)
    if changed_violations:
        for v in changed_violations:
            failures.append(
                f"Changed file violation: {v['file']}:{v['lineno']} {v['qualified_name']} "
                f"CC={v['cyclomatic_complexity']} > {args.threshold}"
            )

    if args.strict_all:
        for fn in tracker.get_violations(modules):
            failures.append(
                f"Global violation: {fn.file}:{fn.lineno} {fn.qualified_name} "
                f"CC={fn.cyclomatic_complexity} > {args.threshold}"
            )

    comparison_dict: dict[str, Any] | None = None
    if args.baseline.exists():
        baseline = trend_tracker.load_snapshot(args.baseline)
        comp = trend_tracker.compare(baseline, snapshot)
        comparison_dict = comp.to_dict()
        if comp.regressed:
            failures.extend(comp.reasons)

    low_mi = [m for m in modules if m.maintainability_index < args.mi_threshold]
    if low_mi:
        warnings.append(
            f"{len(low_mi)}/{len(modules)} modules have Maintainability Index < "
            f"{args.mi_threshold:.0f} (advisory)."
        )

    report = {
        "passed": len(failures) == 0,
        "summary": summary.to_dict(),
        "debt": debt_report.to_dict(),
        "snapshot": snapshot.to_dict(),
        "trend_comparison": comparison_dict,
        "changed_file_violations": changed_violations,
        "failures": failures,
        "warnings": warnings,
    }
    if args.json_report is not None:
        args.json_report.parent.mkdir(parents=True, exist_ok=True)
        args.json_report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print(
        f"Quality Gate: {'PASS' if not failures else 'FAIL'} | "
        f"modules={summary.total_modules} funcs={summary.total_functions} "
        f"avg_cc={summary.average_complexity:.2f} max_cc={summary.max_complexity} "
        f"complex(>{args.threshold})={summary.complex_functions} "
        f"avg_mi={summary.average_maintainability_index:.2f} "
        f"debt={debt_report.total_debt_person_days:.1f}d ({debt_report.sqale_grade})"
    )
    for w in warnings:
        print(f"  [WARN] {w}")
    for f in failures:
        print(f"  [FAIL] {f}")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
