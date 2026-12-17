#!/usr/bin/env python3
"""Generate HTML + PNG complexity and technical debt dashboard (W8-03).

Usage:
    python scripts/generate_complexity_report.py \
        --output docs/metrics/_reports/complexity_dashboard.html
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from product_value_system.metrics.reports.dashboard import ComplexityDashboardBuilder  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and generate the HTML complexity dashboard."""
    parser = argparse.ArgumentParser(description="Generate HTML code complexity dashboard.")
    parser.add_argument(
        "--codebase",
        type=Path,
        default=ROOT,
        help="Repository root or Python source directory.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "docs" / "metrics" / "_reports" / "complexity_dashboard.html",
        help="Output HTML dashboard file path.",
    )
    parser.add_argument(
        "--json-output",
        type=Path,
        default=None,
        help="Optional path to save machine-readable JSON report.",
    )
    parser.add_argument("--threshold", type=int, default=15, help="Cyclomatic CC threshold.")
    parser.add_argument("--top-n", type=int, default=10, help="Number of hotspots to highlight.")
    args = parser.parse_args(argv)

    source_root = args.codebase
    if (source_root / "src" / "product_value_system").is_dir():
        source_root = source_root / "src" / "product_value_system"

    builder = ComplexityDashboardBuilder(threshold=args.threshold)
    report = builder.build(source_root, args.output, top_n=args.top_n)

    if args.json_output is not None:
        args.json_output.parent.mkdir(parents=True, exist_ok=True)
        args.json_output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    summary = report["summary"]
    print(
        f"Complexity dashboard generated: {args.output} "
        f"(modules={summary['total_modules']}, functions={summary['total_functions']}, "
        f"avg_cc={summary['average_complexity']:.2f}, complex={summary['complex_functions']}, "
        f"debt_days={report['debt']['total_debt_person_days']:.1f})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
