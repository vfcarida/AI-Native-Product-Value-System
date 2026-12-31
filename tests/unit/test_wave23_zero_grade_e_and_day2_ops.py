"""Wave 23 (v6.4.0) verification tests: Zero Grade-E debt, PG16 30-table RLS & Day-2 Ops Kit."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import radon.complexity as rc
from radon.visitors import Function

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_zero_grade_e_and_max_cc_ceiling_across_entire_codebase() -> None:
    """Enforce zero Grade-D/E functions (CC > 20) and max_cc <= 20 across src/."""
    src_root = REPO_ROOT / "src" / "product_value_system"
    offenders_gt20: list[tuple[str, str, int]] = []
    max_cc = 0
    total_funcs = 0

    for py_file in sorted(src_root.rglob("*.py")):
        rel = str(py_file.relative_to(REPO_ROOT)).replace("\\", "/")
        for block in rc.cc_visit(py_file.read_text(encoding="utf-8")):
            if not isinstance(block, Function):
                continue
            total_funcs += 1
            max_cc = max(max_cc, block.complexity)
            if block.complexity > 20:
                offenders_gt20.append((rel, block.name, block.complexity))

    assert total_funcs >= 5000
    assert offenders_gt20 == [], f"Functions exceeding Wave 28 ceiling (CC > 20): {offenders_gt20}"
    assert max_cc <= 20


def test_grafana_ai_fabric_v6_dashboard_is_valid_and_complete() -> None:
    """Validate provisioned Grafana AI Fabric v6.4 dashboard JSON & Prometheus targets."""
    dash_path = REPO_ROOT / "deploy" / "monitoring" / "grafana-ai-fabric-v6-dashboard.json"
    assert dash_path.is_file()
    data = json.loads(dash_path.read_text(encoding="utf-8"))
    assert data["uid"] == "pvs-ai-fabric-v6"
    assert data["schemaVersion"] >= 39
    panels = data.get("panels", [])
    assert len(panels) >= 12
    all_exprs = " ".join(
        t.get("expr", "")
        for panel in panels
        for t in panel.get("targets", [])
        if isinstance(t, dict)
    )
    for metric in (
        "pvs_shadow_parity_ratio",
        "pvs_rule_compiler_eval_lift_pct",
        "pvs_postgres_rls_enforced_tables",
        "pvs_sre_remediation_duration_seconds_bucket",
        "pvs_finops_usd_per_pr",
        "pvs_chatops_hitl_decisions_total",
    ):
        assert metric in all_exprs, f"Missing expected Prometheus metric in Grafana v6: {metric}"


def test_day2_ops_verify_script_passes_end_to_end() -> None:
    """Execute scripts/day2-ops-verify.py --json and verify all 6 operational checks pass."""
    script = REPO_ROOT / "scripts" / "day2-ops-verify.py"
    proc = subprocess.run(
        [sys.executable, str(script), "--repo-root", str(REPO_ROOT), "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"day2-ops-verify failed:\n{proc.stdout}\n{proc.stderr}"
    payload = json.loads(proc.stdout)
    assert payload["status"] == "pass"
    checks = {c["name"]: c for c in payload["checks"]}
    assert len(checks) == 6
    for name, check in checks.items():
        assert check["passed"] is True, f"Day-2 check failed: {name} -> {check}"
    assert checks["postgres16_alembic_rls_parity"]["details"]["rls_table_count"] == 60
    assert checks["zero_grade_e_complexity_gate"]["details"]["max_cc"] <= 20


def test_postgres_rls_live_suite_covers_all_51_tables_and_ci_gates() -> None:
    """Confirm live PG16 RLS suite covers all 60 FORCE RLS tables (001->019) & CI gates."""
    from tests.integration.test_postgres_rls_live import (
        ALL_POSTGRES_RLS_TABLES,
        LEGACY_001_TO_008_RLS_TABLES,
        WAVE10_TO_12_RLS_TABLES,
        WAVE17_TO_19_RLS_TABLES,
        WAVE25_RLS_TABLES,
        WAVE26_RLS_TABLES,
    )

    assert len(LEGACY_001_TO_008_RLS_TABLES) == 21
    assert len(WAVE10_TO_12_RLS_TABLES) == 24
    assert len(WAVE17_TO_19_RLS_TABLES) == 6
    assert len(WAVE25_RLS_TABLES) == 4
    assert len(WAVE26_RLS_TABLES) == 5
    assert len(ALL_POSTGRES_RLS_TABLES) == 60
    assert len(set(ALL_POSTGRES_RLS_TABLES)) == 60

    ci_src = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    for required in (
        "pgvector/pgvector:pg16",
        "alembic upgrade head",
        "cd3456789012",
        "test_postgres_rls_live.py",
        "scripts/day2-ops-verify.py",
        "test:e2e",
        "test:e2e:oidc",
    ):
        assert required in ci_src, f"CI workflow missing required Wave 23 gate: {required}"
