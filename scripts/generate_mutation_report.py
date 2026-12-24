#!/usr/bin/env python3
"""Run mutmut mutation testing and generate HTML + JSON reports (W8-03 / TEST-006)."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from product_value_system.metrics.reports.html_generator import render_mutation_html  # noqa: E402


def parse_mutmut_output(text: str) -> dict[str, Any]:
    """Parse killed/survived/timeout/suspicious counts from mutmut CLI output."""
    # mutmut 2.x status summary line format:
    # "🎉 42  ⏰ 1  🤔 0  🙁 5  🔇 0" OR text labels in `mutmut results`
    killed = 0
    survived = 0
    timeout = 0
    suspicious = 0

    for line in text.splitlines():
        m_k = re.search(r"Killed\s*\((\d+)\)", line, re.IGNORECASE)
        m_s = re.search(r"Survived\s*\((\d+)\)", line, re.IGNORECASE)
        m_t = re.search(r"Timed out\s*\((\d+)\)", line, re.IGNORECASE)
        m_u = re.search(r"Suspicious\s*\((\d+)\)", line, re.IGNORECASE)
        if m_k:
            killed = int(m_k.group(1))
        if m_s:
            survived = int(m_s.group(1))
        if m_t:
            timeout = int(m_t.group(1))
        if m_u:
            suspicious = int(m_u.group(1))

    # Fallback: parse mutmut progress counters (`killed/total` or emoji summary)
    if killed == 0 and survived == 0:
        emoji_match = re.search(
            r"(\d+)/(\d+)\s+🎉\s+(\d+)\s+⏰\s+(\d+)\s+🤔\s+(\d+)\s+🙁\s+(\d+)", text
        )
        if emoji_match:
            killed = int(emoji_match.group(3))
            timeout = int(emoji_match.group(4))
            suspicious = int(emoji_match.group(5))
            survived = int(emoji_match.group(6))

    total = killed + survived + timeout + suspicious
    effective_killed = killed + timeout
    denom = effective_killed + survived
    score = (effective_killed / denom * 100.0) if denom > 0 else 0.0
    return {
        "total": total,
        "killed": killed,
        "survived": survived,
        "timeout": timeout,
        "suspicious": suspicious,
        "mutation_score": round(score, 2),
    }


def compute_counts_from_cache(cache_path: Path) -> dict[str, Any] | None:
    """Read exact mutant status counts directly from `.mutmut-cache` SQLite DB."""
    if not cache_path.exists():
        return None
    import sqlite3

    conn = sqlite3.connect(str(cache_path))
    try:
        rows = conn.execute("SELECT status, COUNT(*) FROM mutant GROUP BY status").fetchall()
    except sqlite3.Error:
        return None
    finally:
        conn.close()

    counts = {str(status): int(cnt) for status, cnt in rows}
    killed = counts.get("ok_killed", 0)
    survived = counts.get("bad_survived", 0)
    timeout = counts.get("bad_timeout", 0)
    suspicious = counts.get("ok_suspicious", 0)
    total = sum(counts.values())
    denom = killed + timeout + survived
    score = ((killed + timeout) / denom * 100.0) if denom > 0 else 0.0
    return {
        "total": total,
        "killed": killed,
        "survived": survived,
        "timeout": timeout,
        "suspicious": suspicious,
        "mutation_score": round(score, 2),
    }


def main(argv: list[str] | None = None) -> int:
    """Execute mutmut against target modules and emit HTML + JSON reports."""
    parser = argparse.ArgumentParser(description="Run mutmut mutation testing and report score.")
    parser.add_argument(
        "--paths-to-mutate",
        default="src/product_value_system/metrics/complexity_tracker.py",
        help="Comma-separated paths to mutate.",
    )
    parser.add_argument(
        "--tests-dir",
        default="tests/metrics/",
        help="Test path or pytest argument passed to mutmut runner.",
    )
    parser.add_argument(
        "--min-score",
        type=float,
        default=75.0,
        help="Minimum required mutation score percentage (default: 75.0).",
    )
    parser.add_argument(
        "--html-output",
        type=Path,
        default=ROOT / "docs" / "metrics" / "_reports" / "mutation_report.html",
        help="Output HTML summary report path.",
    )
    parser.add_argument(
        "--json-output",
        type=Path,
        default=ROOT / "docs" / "metrics" / "_reports" / "mutation_report.json",
        help="Output JSON summary report path.",
    )
    parser.add_argument(
        "--skip-run",
        action="store_true",
        help="Skip executing mutmut run and read existing .mutmut-cache directly.",
    )
    parser.add_argument(
        "--clean-cache",
        action="store_true",
        help="Remove existing .mutmut-cache before running so sequential targets stay isolated.",
    )
    args = parser.parse_args(argv)

    run_output = ""
    if not args.skip_run:
        cache_file = ROOT / ".mutmut-cache"
        if args.clean_cache and cache_file.exists():
            cache_file.unlink()
        first_test_arg = args.tests_dir.split()[0]
        test_target = Path(first_test_arg)
        tests_folder = str(test_target.parent if test_target.suffix == ".py" else test_target)
        runner_cmd = f"{sys.executable} -m pytest -x -q {args.tests_dir}"
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "mutmut",
                "run",
                f"--paths-to-mutate={args.paths_to_mutate}",
                f"--tests-dir={tests_folder}",
                f"--runner={runner_cmd}",
                "--CI",
            ],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        run_output = proc.stdout + "\n" + proc.stderr
        if proc.returncode not in (0, 2) and "Traceback" in run_output:
            print(run_output, file=sys.stderr)

    summary = compute_counts_from_cache(ROOT / ".mutmut-cache")
    if summary is None:
        res_proc = subprocess.run(
            [sys.executable, "-m", "mutmut", "results"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        summary = parse_mutmut_output(run_output + "\n" + res_proc.stdout)

    summary["target"] = args.paths_to_mutate
    summary["min_score"] = args.min_score
    summary["passed"] = summary["mutation_score"] >= args.min_score

    args.html_output.parent.mkdir(parents=True, exist_ok=True)
    args.html_output.write_text(render_mutation_html(summary), encoding="utf-8")
    args.json_output.parent.mkdir(parents=True, exist_ok=True)
    args.json_output.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    print(
        f"Mutation score for {args.paths_to_mutate}: {summary['mutation_score']:.2f}% "
        f"(killed={summary['killed']}, survived={summary['survived']}, "
        f"timeout={summary['timeout']}, min={args.min_score:.1f}%)"
    )
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
