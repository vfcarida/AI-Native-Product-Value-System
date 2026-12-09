"""AlertManager v2 W3-01 offline routing & dispatch tests plus opt-in live stack check."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

from product_value_system.monitoring.alert_manager import (
    SLOAlertManager,
    format_alertmanager_payload,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
AM_CONFIG = REPO_ROOT / "config" / "alertmanager" / "alertmanager.yml"
LIVE_MONITORING = os.environ.get("RUN_REAL_MONITORING_TESTS", "").strip() == "1"


@pytest.mark.integration
def test_alertmanager_routing_receivers_and_secret_hygiene() -> None:
    """Validate AlertManager 0.27+ routing tree, PagerDuty/Slack receivers, and *_file secrets."""
    raw = AM_CONFIG.read_text(encoding="utf-8")
    cfg = yaml.safe_load(raw)
    receivers = {r["name"]: r for r in cfg["receivers"]}
    assert {"default", "pagerduty-critical", "slack-sre-alerts", "slack-sre-warnings"} <= set(
        receivers
    )
    assert "service_key_file" in receivers["pagerduty-critical"]["pagerduty_configs"][0]
    assert "service_key" not in receivers["pagerduty-critical"]["pagerduty_configs"][0]
    assert "api_url_file" in receivers["slack-sre-alerts"]["slack_configs"][0]

    routes = cfg["route"]["routes"]
    crit_route = next(r for r in routes if r["receiver"] == "pagerduty-critical")
    assert crit_route.get("continue") is True
    assert len(cfg["inhibit_rules"]) >= 1
    assert any(m["name"] == "off-hours-low-priority" for m in cfg["mute_time_intervals"])


@pytest.mark.integration
async def test_alertmanager_v2_dispatch_mock() -> None:
    """Verify SLOAlertManager submits a valid IC2 batch array to /api/v2/alerts."""
    captured: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/v2/alerts"
        captured.extend(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200)

    payload = format_alertmanager_payload(
        slo_id="slo-availability-overall",
        slo_name="Overall Availability",
        category="availability",
        severity="critical",
        current_value=0.988,
        target_value=0.999,
        degradation_pct=0.011,
        runbook_url="https://github.com/vfcarida/AI-Native-Product-Value-System/blob/main/docs/runbooks/slo-availability-overall.md",
        error_budget_remaining=0.0,
        burn_rate=12.0,
        starts_at_iso=datetime.now(UTC).isoformat(),
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        am = SLOAlertManager("http://alertmanager.test:9093", http_client=client)
        assert await am.send_alert(payload) is True
        assert len(captured) == 1
        assert captured[0]["annotations"]["burn_rate"] == "12.00x"


@pytest.mark.integration
@pytest.mark.integration_real
@pytest.mark.skipif(not LIVE_MONITORING, reason="Set RUN_REAL_MONITORING_TESTS=1 with live stack")
def test_alertmanager_live_ready() -> None:
    """Confirm live AlertManager reports ready on /-/ready."""
    url = os.environ.get("ALERTMANAGER_URL", "http://localhost:9093").rstrip("/")
    assert httpx.get(f"{url}/-/ready", timeout=5.0).status_code == 200
