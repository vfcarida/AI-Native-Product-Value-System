"""Offline simulated comparative benchmark validation (W4-02).

NOTE: This test validates the deterministic ``mode=simulated`` benchmark pipeline and paired
``scipy.stats.ttest_rel`` statistics over 50 samples from ``product_value_v1.jsonl``. It is
NOT a live LLM capability evaluation.
"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from tests.benchmarks.pattern_comparison import run_benchmark

PERF_CSV = Path("tests/benchmarks/results/pattern_performance.csv")
AFFINITY_CSV = Path("tests/benchmarks/results/task_affinity_matrix.csv")


@pytest.mark.eval
async def test_simulated_comparative_benchmark_and_csv_artifacts(tmp_path: Path) -> None:
    report = await run_benchmark(mode="simulated", limit=50, results_dir=tmp_path)
    assert report["mode"] == "simulated"
    assert report["sample_count"] == 50

    by_pattern = {row["pattern"]: row for row in report["summary"]}
    assert set(by_pattern) == {"baseline", "react", "reflexion", "tree_of_thoughts"}
    for row in by_pattern.values():
        assert row["mode"] == "simulated"
        assert row["sample_count"] == 50
        assert 0.0 <= row["pass_rate"] <= 1.0
        assert 0.0 <= row["p_value"] <= 1.0

    # Verify simulated complex-task comparisons show positive deltas and valid paired p-values.
    for pat in ("react", "reflexion", "tree_of_thoughts"):
        assert by_pattern[pat]["complex_relative_gain_pct"] >= 15.0
        assert by_pattern[pat]["complex_p_value"] < 0.05

    affinity = {row["category"]: row for row in report["affinity"]}
    assert affinity["simple_qa"]["best_pattern"] == "react"
    assert affinity["multi_step"]["best_pattern"] == "react"
    assert affinity["exploration"]["best_pattern"] == "tree_of_thoughts"
    assert affinity["error_recovery"]["best_pattern"] == "reflexion"

    # Confirm committed CSV artifacts exist and are transparently tagged mode=simulated.
    assert PERF_CSV.is_file()
    assert AFFINITY_CSV.is_file()
    with PERF_CSV.open("r", encoding="utf-8", newline="") as handle:
        perf_rows = list(csv.DictReader(handle))
    assert len(perf_rows) == 4
    assert all(r["mode"] == "simulated" for r in perf_rows)

    with AFFINITY_CSV.open("r", encoding="utf-8", newline="") as handle:
        aff_rows = list(csv.DictReader(handle))
    assert len(aff_rows) == 4
    assert all(r["mode"] == "simulated" for r in aff_rows)
