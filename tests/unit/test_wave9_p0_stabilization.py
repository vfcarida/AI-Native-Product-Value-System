"""Regression tests verifying all Wave 9.1 P0 stabilization fixes (v4.34.0)."""

from __future__ import annotations

import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from product_value_system.monitoring.metrics import PVSMetrics

REPO_ROOT = Path(__file__).resolve().parents[2]
pytestmark = [pytest.mark.unit]


def test_slim_asgi_boot_without_optional_dev_or_ml_packages() -> None:
    """api.app_factory boots with all optional/dev packages blocked (Docker runtime parity)."""
    probe = (
        "import sys\n"
        "for mod in ('temporalio', 'boto3', 'numpy', 'scipy', 'sklearn', 'pandas', "
        "'hypothesis', 'radon', 'msgpack', 'jinja2'):\n"
        "    sys.modules[mod] = None\n"
        "import product_value_system.api.app_factory as af\n"
        "assert af.app is not None\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert proc.returncode == 0, f"Slim ASGI boot failed:\n{proc.stderr}"


def test_prometheus_renders_request_duration_histogram_buckets() -> None:
    """PVSMetrics exposes pvs_request_duration_seconds histogram matching Flagger queries."""
    metrics = PVSMetrics(enable_prometheus=False)
    metrics.record_request(agent="discovery", status="success", latency_seconds=0.12)
    metrics.record_request(agent="build", status="error", latency_seconds=1.8, error_type="Timeout")

    payload, _ = metrics.render_prometheus_metrics()
    text = payload.decode("utf-8")
    assert "# TYPE pvs_request_duration_seconds histogram" in text
    assert 'pvs_request_duration_seconds_bucket{le="0.25"} 1' in text
    assert 'pvs_request_duration_seconds_bucket{le="2.5"} 2' in text
    assert 'pvs_request_duration_seconds_bucket{le="+Inf"} 2' in text
    assert "pvs_request_duration_seconds_count 2" in text

    canary_tpl = (
        REPO_ROOT
        / "deploy"
        / "helm"
        / "product-value-system"
        / "templates"
        / "slo"
        / "slo-canary-analysis.yaml"
    ).read_text(encoding="utf-8")
    assert "pvs_requests_total" in canary_tpl
    assert "pvs_errors_total" in canary_tpl
    assert "pvs_request_duration_seconds_bucket" in canary_tpl
    assert "product_value_request_" not in canary_tpl


def test_eks_terraform_and_helm_gvisor_scheduling_parity() -> None:
    """Terraform EKS sandbox labels/taints match Helm gVisor RuntimeClass and Deployment."""
    eks_tf = (REPO_ROOT / "deploy" / "terraform" / "modules" / "eks" / "main.tf").read_text(
        encoding="utf-8"
    )
    assert '"pvs.io/node-role" = "sandbox"' in eks_tf
    assert '"gvisor-enabled"' in eks_tf
    assert 'key    = "pvs.io/sandbox"' in eks_tf

    chart_dir = REPO_ROOT / "deploy" / "helm" / "product-value-system"
    rc_raw = (chart_dir / "templates" / "gvisor-runtime-class.yaml").read_text(encoding="utf-8")
    dep_raw = (chart_dir / "templates" / "deployment-secure.yaml").read_text(encoding="utf-8")
    sec_vals = yaml.safe_load((chart_dir / "values-security-enhanced.yaml").read_text("utf-8"))

    for raw in (rc_raw, dep_raw):
        assert 'pvs.io/node-role: "sandbox"' in raw
        assert 'key: "pvs.io/sandbox"' in raw
    assert "appArmorProfile:" in dep_raw
    assert "container.apparmor.security.beta.kubernetes.io" not in dep_raw
    assert sec_vals["service"]["port"] == 8000


def test_alembic_upgrade_head_creates_feature_flags_saga_and_outcome_tables(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Alembic revision graph extends continuously through 008 (and runs live when installed)."""
    import ast
    import re

    versions_dir = REPO_ROOT / "alembic" / "versions"
    revisions: dict[str, str | None] = {}
    combined_source = ""
    for py_file in sorted(versions_dir.glob("*.py")):
        src = py_file.read_text(encoding="utf-8")
        ast.parse(src, filename=str(py_file))
        rev_m = re.search(r'^revision(?:\s*:\s*[^=]+)?\s*=\s*["\']([^"\']+)["\']', src, re.M)
        down_m = re.search(
            r'^down_revision(?:\s*:\s*[^=]+)?\s*=\s*(?:None|["\']([^"\']+)["\'])', src, re.M
        )
        assert rev_m is not None, f"Missing revision in {py_file.name}"
        assert down_m is not None, f"Missing down_revision in {py_file.name}"
        revisions[rev_m.group(1)] = down_m.group(1)
        combined_source += "\n" + src

    # Unbroken single-head linear chain from 000 through 012
    roots = [rev for rev, parent in revisions.items() if parent is None]
    assert len(roots) == 1
    parent_set = {p for p in revisions.values() if p is not None}
    heads = [rev for rev in revisions if rev not in parent_set]
    assert heads == ["5c6d7e8f9012"]
    assert len(revisions) >= 13

    expected_tables = {
        "feature_flags",
        "flag_targeting_rules",
        "flag_rollouts",
        "flag_variants",
        "flag_evaluations",
        "flag_audit_log",
        "sagas",
        "saga_steps",
        "saga_idempotency_keys",
        "outcome_definitions",
        "ai_recommendations",
        "outcome_checkpoints",
        "outcome_measurements",
        "outcome_attributions",
        "learning_loop_feedback",
        "learning_config_updates",
    }
    for tbl in expected_tables:
        assert f'"{tbl}"' in combined_source, f"Table {tbl!r} missing from Alembic revisions"

    # Execute live upgrade head when optional [postgres] alembic extra is installed
    try:
        from alembic import command
        from alembic.config import Config
    except ImportError:
        return

    db_file = tmp_path / "alembic_wave9.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("PVS_DATABASE_URL", db_url)
    monkeypatch.setenv("DATABASE_URL", db_url)

    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    conn = sqlite3.connect(str(db_file))
    try:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
    finally:
        conn.close()

    missing = expected_tables - tables
    assert not missing, f"Missing migrated tables: {sorted(missing)}"
