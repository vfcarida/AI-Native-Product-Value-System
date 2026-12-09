"""Prometheus W3-01 offline config/rule verification plus opt-in live stack checks."""

from __future__ import annotations

import os
from pathlib import Path

import httpx
import pytest
import yaml

from product_value_system.monitoring.slo_engine import HIGH_CARDINALITY_LABELS, load_slo_definitions

REPO_ROOT = Path(__file__).resolve().parents[2]
PROM_DIR = REPO_ROOT / "config" / "prometheus"
SLO_CONFIG = REPO_ROOT / "config" / "slo" / "slo_definitions.yaml"
LIVE_MONITORING = os.environ.get("RUN_REAL_MONITORING_TESTS", "").strip() == "1"


@pytest.mark.integration
def test_prometheus_config_and_rules_cover_all_15_slos() -> None:
    """Offline check: prometheus.yml, recording_rules.yml, and alerting_rules.yml match 15 SLOs."""
    prom_cfg = yaml.safe_load((PROM_DIR / "prometheus.yml").read_text(encoding="utf-8"))
    jobs = {j["job_name"] for j in prom_cfg["scrape_configs"]}
    assert {"product-value-api", "slo-engine", "prometheus"}.issubset(jobs)
    assert prom_cfg["alerting"]["alertmanagers"][0]["api_version"] == "v2"

    rec_cfg = yaml.safe_load((PROM_DIR / "recording_rules.yml").read_text(encoding="utf-8"))
    recorded = {r["record"]: r["expr"] for g in rec_cfg["groups"] for r in g["rules"]}

    alert_cfg = yaml.safe_load((PROM_DIR / "alerting_rules.yml").read_text(encoding="utf-8"))
    alerts = [r for g in alert_cfg["groups"] for r in g["rules"]]
    alert_by_slo = {a["labels"]["slo_id"]: a for a in alerts if "slo_id" in (a.get("labels") or {})}
    alert_names = {a["alert"] for a in alerts}
    assert {"SLO_Error_Budget_Warning", "SLO_Error_Budget_Critical_Freeze"}.issubset(alert_names)

    slos, _ = load_slo_definitions(SLO_CONFIG)
    assert len(slos) == 15
    for slo in slos:
        assert slo.recording_rule in recorded, f"Missing recording rule for {slo.id}"
        assert slo.id in alert_by_slo, f"Missing alerting rule for {slo.id}"
        rule = alert_by_slo[slo.id]
        assert rule["annotations"]["runbook_url"] == slo.runbook_url
        for bad in HIGH_CARDINALITY_LABELS:
            assert bad not in recorded[slo.recording_rule]


@pytest.mark.integration
@pytest.mark.integration_real
@pytest.mark.skipif(not LIVE_MONITORING, reason="Set RUN_REAL_MONITORING_TESTS=1 with live stack")
def test_prometheus_live_scrapes_slo_metrics() -> None:
    """Verify running local Prometheus serves product_value_slo_compliance series."""
    url = os.environ.get("PROMETHEUS_URL", "http://localhost:9090").rstrip("/")
    resp = httpx.get(
        f"{url}/api/v1/query", params={"query": "product_value_slo_compliance"}, timeout=5.0
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["status"] == "success"
    assert len(payload["data"]["result"]) == 15
