"""Grafana W3-01 offline dashboard JSON validation plus opt-in live stack check."""

from __future__ import annotations

import json
import os
from pathlib import Path

import httpx
import pytest

from product_value_system.monitoring.slo_engine import load_slo_definitions

REPO_ROOT = Path(__file__).resolve().parents[2]
DASH_DIR = REPO_ROOT / "dashboards"
SLO_CONFIG = REPO_ROOT / "config" / "slo" / "slo_definitions.yaml"
LIVE_MONITORING = os.environ.get("RUN_REAL_MONITORING_TESTS", "").strip() == "1"

EXPECTED_DASHBOARDS = {
    "slo_overview.json": ("slo-overview", "SLO Overview"),
    "slo_availability.json": ("slo-availability", "SLO Detail — Availability"),
    "slo_latency.json": ("slo-latency", "SLO Detail — Latency"),
    "slo_quality.json": ("slo-quality", "SLO Detail — Quality"),
    "slo_business.json": ("slo-business", "SLO Detail — Business Outcomes"),
    "error_budget_tracking.json": ("slo-error-budget", "SLO Error Budget Tracking"),
    "alert_dashboard.json": ("slo-alerts", "SLO Active Alerts"),
}


@pytest.mark.integration
def test_all_seven_grafana_dashboards_valid_and_reference_15_slos() -> None:
    """Every dashboard is valid Grafana v39 JSON with unique panel IDs and complete gridPos."""
    for filename, (exp_uid, exp_title) in EXPECTED_DASHBOARDS.items():
        path = DASH_DIR / filename
        assert path.is_file(), f"Missing Grafana dashboard: {path}"
        doc = json.loads(path.read_text(encoding="utf-8"))
        assert doc["uid"] == exp_uid
        assert doc["title"] == exp_title
        assert doc["schemaVersion"] >= 39
        panel_ids = [p["id"] for p in doc["panels"]]
        assert len(panel_ids) == len(set(panel_ids)), f"{filename}: duplicate panel IDs"
        for panel in doc["panels"]:
            gp = panel["gridPos"]
            assert gp["x"] >= 0 and gp["w"] > 0 and gp["x"] + gp["w"] <= 24, (
                f"{filename} panel {panel['id']}: gridPos exceeds 24 columns ({gp})"
            )

    overview_raw = (DASH_DIR / "slo_overview.json").read_text(encoding="utf-8")
    overview = json.loads(overview_raw)
    assert len(overview["panels"]) > 15
    slos, _ = load_slo_definitions(SLO_CONFIG)
    for slo in slos:
        assert slo.id in overview_raw, f"slo_overview.json missing panel for {slo.id}"
        assert slo.runbook_url in overview_raw, (
            f"slo_overview.json missing runbook link for {slo.id}"
        )


@pytest.mark.integration
@pytest.mark.integration_real
@pytest.mark.skipif(not LIVE_MONITORING, reason="Set RUN_REAL_MONITORING_TESTS=1 with live stack")
def test_grafana_live_slo_overview_loads() -> None:
    """Confirm imported slo-overview dashboard responds HTTP 200 on live Grafana."""
    url = os.environ.get("GRAFANA_URL", "http://localhost:3000").rstrip("/")
    token = os.environ.get("GRAFANA_API_TOKEN", "").strip()
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    resp = httpx.get(f"{url}/api/dashboards/uid/slo-overview", headers=headers, timeout=5.0)
    assert resp.status_code == 200
    assert resp.json()["dashboard"]["title"] == "SLO Overview"
