"""Tests for TrendTracker, HTML/PNG dashboard, quality gate CLI, and W8-03 artifacts."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from product_value_system.metrics.complexity_tracker import (
    ComplexityTracker,
    FunctionComplexity,
    ModuleComplexity,
)
from product_value_system.metrics.reports import (
    ComplexityDashboardBuilder,
    render_mutation_html,
)
from product_value_system.metrics.trends import TrendSnapshot, TrendTracker

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_trend_snapshot_persistence_history_and_regression_detection(tmp_path: Path) -> None:
    """TrendTracker saves/loads snapshots, appends JSONL history, and flags regressions."""
    tracker = TrendTracker(threshold=15)
    base_mod = ModuleComplexity(
        "m.py",
        4.0,
        8,
        2,
        0,
        82.0,
        40,
        [
            FunctionComplexity("f1", "m.py", 1, 4, 2, 85.0, 20, False),
            FunctionComplexity("f2", "m.py", 25, 8, 5, 79.0, 20, False),
        ],
    )
    snap1 = tracker.create_snapshot([base_mod], commit_sha="abc123", mutation_score=84.5)
    snap_file = tmp_path / "baseline.json"
    tracker.save_snapshot(snap1, snap_file)
    loaded = tracker.load_snapshot(snap_file)
    assert loaded.commit_sha == "abc123"
    assert loaded.mutation_score == 84.5

    hist_file = tmp_path / "history.jsonl"
    assert tracker.load_history(hist_file) == []
    tracker.append_history(snap1, hist_file)
    assert len(tracker.load_history(hist_file)) == 1

    # No regression when identical
    same = tracker.compare(loaded, loaded)
    assert same.regressed is False
    assert same.reasons == []
    assert same.to_dict()["regressed"] is False

    # Regression when avg CC, complex count, max CC, MI, and debt all regress
    worse = TrendSnapshot(
        timestamp=snap1.timestamp,
        commit_sha="def456",
        total_modules=1,
        total_functions=2,
        average_complexity=11.0,
        max_complexity=18,
        complex_functions=1,
        average_mi=60.0,
        debt_person_days=0.5,
    )
    comp = tracker.compare(loaded, worse)
    assert comp.regressed is True
    assert len(comp.reasons) == 5

    # Standalone Maintainability Index drop > 2.0 points blocks regression gate
    mi_drop = TrendSnapshot(
        timestamp=snap1.timestamp,
        commit_sha="mi-drop",
        total_modules=loaded.total_modules,
        total_functions=loaded.total_functions,
        average_complexity=loaded.average_complexity,
        max_complexity=loaded.max_complexity,
        complex_functions=loaded.complex_functions,
        average_mi=loaded.average_mi - 3.5,
        debt_person_days=loaded.debt_person_days,
    )
    mi_comp = tracker.compare(loaded, mi_drop)
    assert mi_comp.regressed is True
    assert any("Maintainability Index" in r for r in mi_comp.reasons)

    # Standalone technical debt increase > 0.25 person-days blocks regression gate
    debt_jump = TrendSnapshot(
        timestamp=snap1.timestamp,
        commit_sha="debt-jump",
        total_modules=loaded.total_modules,
        total_functions=loaded.total_functions,
        average_complexity=loaded.average_complexity,
        max_complexity=loaded.max_complexity,
        complex_functions=loaded.complex_functions,
        average_mi=loaded.average_mi,
        debt_person_days=loaded.debt_person_days + 0.5,
    )
    debt_comp = tracker.compare(loaded, debt_jump)
    assert debt_comp.regressed is True
    assert any("Technical debt" in r for r in debt_comp.reasons)


def test_dashboard_builder_generates_html_and_png_charts(tmp_path: Path) -> None:
    """ComplexityDashboardBuilder writes valid HTML dashboard and PNG chart."""
    src_dir = tmp_path / "pkg"
    src_dir.mkdir()
    (src_dir / "mod.py").write_text(
        "def alpha(x):\n    return x + 1\n\n"
        "def beta(a, b, c):\n    if a:\n        if b:\n            return c\n    return 0\n",
        encoding="utf-8",
    )
    out_html = tmp_path / "reports" / "complexity_dashboard.html"
    report = ComplexityDashboardBuilder(threshold=15).build(src_dir, out_html, top_n=5)

    assert out_html.exists()
    assert (out_html.parent / "complexity_charts.png").exists()
    html_text = out_html.read_text(encoding="utf-8")
    assert "Code Complexity &amp; Technical Debt Dashboard" in html_text
    assert "beta" in html_text
    assert report["summary"]["total_functions"] == 2


def test_render_mutation_html_reflects_pass_and_fail_colors() -> None:
    """render_mutation_html formats score badge and mutant counts."""
    ok_html = render_mutation_html(
        {"target": "core.py", "mutation_score": 82.5, "killed": 33, "survived": 7, "timeout": 0}
    )
    assert "82.5%" in ok_html
    assert "#2f855a" in ok_html

    low_html = render_mutation_html(
        {"target": "weak.py", "mutation_score": 50.0, "killed": 5, "survived": 5, "timeout": 0}
    )
    assert "#c53030" in low_html


def test_quality_gates_script_blocks_complex_changed_file(tmp_path: Path) -> None:
    """scripts/check_quality_gates.py exits 1 when a changed file has CC > 15."""
    bad_file = tmp_path / "too_complex.py"
    branches = "\n".join(f"    if x == {i}:\n        return {i}" for i in range(18))
    bad_file.write_text(f"def mega(x):\n{branches}\n    return -1\n", encoding="utf-8")

    clean_file = tmp_path / "clean.py"
    clean_file.write_text("def clean(x):\n    return x + 1\n", encoding="utf-8")

    # Fails on bad_file
    fail_proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "check_quality_gates.py"),
            "--source",
            str(tmp_path),
            "--baseline",
            str(tmp_path / "nonexistent_baseline.json"),
            "--changed-files",
            str(bad_file),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert fail_proc.returncode == 1
    assert "Changed file violation" in fail_proc.stdout

    # Passes on clean_file
    ok_proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "check_quality_gates.py"),
            "--source",
            str(tmp_path),
            "--baseline",
            str(tmp_path / "nonexistent_baseline.json"),
            "--changed-files",
            str(clean_file),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert ok_proc.returncode == 0, ok_proc.stdout


def test_new_w8_03_metrics_modules_all_under_cc_threshold() -> None:
    """Every newly added W8-03 metrics module maintains CC <= 15."""
    w803_files = [
        REPO_ROOT / "src" / "product_value_system" / "metrics" / "complexity_tracker.py",
        REPO_ROOT / "src" / "product_value_system" / "metrics" / "maintainability.py",
        REPO_ROOT / "src" / "product_value_system" / "metrics" / "technical_debt.py",
        REPO_ROOT / "src" / "product_value_system" / "metrics" / "trends.py",
        REPO_ROOT / "src" / "product_value_system" / "metrics" / "reports" / "html_generator.py",
        REPO_ROOT / "src" / "product_value_system" / "metrics" / "reports" / "dashboard.py",
    ]
    tracker = ComplexityTracker(threshold=15)
    for fp in w803_files:
        mod = tracker.analyze_module(fp)
        assert mod is not None
        assert mod.max_complexity <= 15, f"{fp.name} has max CC={mod.max_complexity} > 15"


def test_refactored_top_5_hotspots_remain_at_or_below_cc_15() -> None:
    """Top 5 W8-03 hotspots and all 6 Wave 9.2 Grade-F hotspots remain <= 15 (regression lock)."""
    targets = [
        (REPO_ROOT / "src/product_value_system/harness/harness.py", "invoke_model"),
        (
            REPO_ROOT / "src/product_value_system/security/ml_secret_detector.py",
            "_score_with_ml_classifier",
        ),
        (REPO_ROOT / "src/product_value_system/integrations/slack_hitl.py", "handle_interaction"),
        (REPO_ROOT / "src/product_value_system/routing/advanced_router.py", "_route_sync"),
        (REPO_ROOT / "src/product_value_system/harness/enhanced_harness.py", "run"),
        # Wave 9.2 refactored Grade-F (CC > 40) hotspots
        (REPO_ROOT / "src/product_value_system/policy/engine.py", "_fallback_evaluate"),
        (REPO_ROOT / "src/product_value_system/feature_flags/evaluator.py", "normalize_targeting"),
        (
            REPO_ROOT / "src/product_value_system/orchestrator/workflow_engine.py",
            "execute_workflow",
        ),
        (
            REPO_ROOT / "src/product_value_system/evaluation/trajectory_evaluator.py",
            "detect_anti_patterns",
        ),
        (REPO_ROOT / "src/product_value_system/routing/complexity_analyzer.py", "analyze"),
        (
            REPO_ROOT / "src/product_value_system/evaluation/batch_runner.py",
            "_parse_single_result_line",
        ),
    ]
    tracker = ComplexityTracker(threshold=15)
    for fp, fn_name in targets:
        mod = tracker.analyze_module(fp)
        assert mod is not None
        matches = [f for f in mod.functions if f.name == fn_name]
        assert matches, f"{fn_name} not found in {fp}"
        assert matches[0].cyclomatic_complexity <= 15, (
            f"{fn_name} regressed to CC={matches[0].cyclomatic_complexity}"
        )


def test_radon_mutmut_configs_and_docs_exist() -> None:
    """Radon config, mutmut config, baseline JSON, CI workflow, and 5 docs/metrics guides exist."""
    required = [
        REPO_ROOT / ".radon.cfg",
        REPO_ROOT / ".mutmut-config.py",
        REPO_ROOT / "config" / "quality_baseline.json",
        REPO_ROOT / ".github" / "workflows" / "quality_metrics.yml",
        REPO_ROOT / "docs" / "metrics" / "index.md",
        REPO_ROOT / "docs" / "metrics" / "complexity_guide.md",
        REPO_ROOT / "docs" / "metrics" / "mutation_testing_guide.md",
        REPO_ROOT / "docs" / "metrics" / "refactoring_playbook.md",
        REPO_ROOT / "docs" / "metrics" / "quality_gates.md",
    ]
    for path in required:
        assert path.exists(), f"Missing W8-03 artifact: {path}"

    baseline = json.loads((REPO_ROOT / "config" / "quality_baseline.json").read_text("utf-8"))
    assert baseline["total_functions"] > 0
    assert baseline["max_complexity"] <= 40
