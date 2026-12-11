#!/usr/bin/env python3
"""CI gate verifying Cedar policy condition coverage, golden regression, and SemVer compliance."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from product_value_system.policy import (
    AuthorizationRequest,
    Decision,
    PolicyCoverageAnalyzer,
    PolicyEngine,
    PolicyVersionManager,
)


def _read_git_file(ref: str, rel_path: str) -> str | None:
    proc = subprocess.run(
        ["git", "show", f"{ref}:{rel_path}"],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    return proc.stdout if proc.returncode == 0 else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Cedar policy coverage and SemVer CI gate (W5-03)")
    parser.add_argument(
        "--policy-dir", default="policies", help="Directory containing .cedar files"
    )
    parser.add_argument(
        "--policy-file",
        default="policies/agent_authorization.cedar",
        help="Primary Cedar policy file to check",
    )
    parser.add_argument(
        "--golden-dataset",
        default="tests/policy/fixtures/golden_authorization_decisions.jsonl",
        help="Path to golden authorization JSONL dataset",
    )
    parser.add_argument("--min-coverage", type=float, default=100.0)
    parser.add_argument("--min-golden-size", type=int, default=200)
    parser.add_argument("--output-dir", default="coverage_reports/policy")
    parser.add_argument(
        "--base-ref",
        default="",
        help="Optional git ref (e.g. origin/main) for breaking-change SemVer enforcement",
    )
    parser.add_argument("--strict-escalation", action="store_true")
    args = parser.parse_args(argv)

    policy_file = Path(args.policy_file)
    golden_path = Path(args.golden_dataset)
    out_dir = Path(args.output_dir)

    analyzer = PolicyCoverageAnalyzer(policy_dir=args.policy_dir)
    engine = PolicyEngine(policies_dir=args.policy_dir, policies_file=policy_file)
    manager = PolicyVersionManager(policy_path=policy_file, golden_dataset_path=golden_path)

    records = manager.load_golden_requests()
    if len(records) < args.min_golden_size:
        print(
            f"[FAIL] Golden dataset has {len(records)} entries (< {args.min_golden_size}).",
            file=sys.stderr,
        )
        return 1

    mismatches: list[str] = []
    analyzer.start_tracking()
    for item in records:
        req = AuthorizationRequest.from_dict(item)
        expected = Decision(str(item["expected_decision"]).lower())
        cedar_dec = analyzer.evaluate_policy_file(policy_file, req).decision
        engine_dec = engine.is_authorized(req).decision
        if cedar_dec != expected or engine_dec != expected:
            mismatches.append(
                f"{item.get('id')}: expected={expected.value} "
                f"cedar={cedar_dec.value} engine={engine_dec.value}"
            )
    report = analyzer.stop_tracking()

    json_path = report.save_json(out_dir / "policy-coverage.json")
    html_path = report.save_html(out_dir / "index.html")
    ann_path = analyzer.annotate_policy_file(policy_file, out_dir / f"{policy_file.name}.annotated")

    print(
        f"[INFO] Evaluated {len(records)} golden decisions | "
        f"Coverage: {report.coverage_percent:.2f}% "
        f"({report.covered_conditions}/{report.total_conditions}) | "
        f"Mismatches: {len(mismatches)}"
    )
    print(f"[INFO] Reports: {json_path}, {html_path}, {ann_path}")

    failed = False
    if mismatches:
        print("[FAIL] Golden dataset mismatches detected:", file=sys.stderr)
        for line in mismatches[:20]:
            print(f"  - {line}", file=sys.stderr)
        failed = True

    if report.coverage_percent < args.min_coverage:
        print(
            f"[FAIL] Policy condition coverage {report.coverage_percent:.2f}% "
            f"< {args.min_coverage:.2f}%. Untested: {report.untested_conditions}",
            file=sys.stderr,
        )
        failed = True

    current_version = manager.get_current_version()
    if current_version == "0.0.0":
        print(f"[FAIL] {policy_file} is missing '// @version X.Y.Z' header.", file=sys.stderr)
        failed = True

    if args.base_ref:
        rel_posix = policy_file.as_posix()
        old_text = _read_git_file(args.base_ref, rel_posix)
        if old_text is not None:
            new_text = policy_file.read_text(encoding="utf-8")
            ok, msg, diff_report = manager.check_version_compliance(
                old_text,
                new_text,
                strict_privilege_escalation=args.strict_escalation,
            )
            (out_dir / "policy-diff.json").write_text(
                json.dumps(diff_report.to_dict(), indent=2), encoding="utf-8"
            )
            print(f"[{'OK' if ok else 'FAIL'}] {msg}")
            if not ok:
                failed = True

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
