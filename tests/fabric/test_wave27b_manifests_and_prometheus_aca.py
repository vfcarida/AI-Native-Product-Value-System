"""Tests for Wave 27B: GitOps Runtime Shield Manifests & Live PromQL Statistical ACA."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient

from product_value_system.api.app_factory import ProductionSettings, create_production_app
from product_value_system.api.auth import TenantContext
from product_value_system.fabric.prometheus_aca import (
    PrometheusACAConfig,
    PrometheusCanaryCollector,
    extract_promql_series_values,
)
from product_value_system.fabric.runtime_shield import RuntimeShieldController
from product_value_system.fabric.runtime_shield_manifests import (
    SUPPORTED_MANIFEST_FORMATS,
    render_runtime_shield_manifest,
)
from product_value_system.idp.executors import verify_hmac_signature


def test_runtime_shield_manifests_safe_staging_enforce_retire_and_anti_injection() -> None:
    """Manifests emit audit-only in log_and_pass, block in enforce, no-op on retire, escape YAML."""
    ctrl = RuntimeShieldController()
    shield = ctrl.create_shield(
        tenant_id="tenant-bank",
        finding_id="mythos-pix-01\nmalicious: true",
        repo="bank/pix-gateway",
        service_name="Pix Gateway",
        technology="ebpf_tetragon",
        rule_spec={"block_syscall": "execve", "path_prefix": "/api/pix/"},
        initial_stage="log_and_pass",
    )

    # In log_and_pass, ALL 4 formats must stay non-blocking (audit/count only)
    tet_log = render_runtime_shield_manifest(shield, "tetragon")
    tet_doc = yaml.safe_load(tet_log.content)
    assert tet_doc["kind"] == "TracingPolicy"
    assert tet_doc["spec"]["kprobes"][0]["selectors"][0]["matchActions"][0]["action"] == "Post"
    assert "malicious" not in tet_doc["metadata"]
    assert tet_log.enforce_active is False

    env_log = render_runtime_shield_manifest(shield, "envoy")
    env_doc = yaml.safe_load(env_log.content)
    assert env_doc["kind"] == "AuthorizationPolicy"
    assert env_doc["spec"]["action"] == "AUDIT"

    waf_log = render_runtime_shield_manifest(shield, "wafv2")
    waf_doc = json.loads(waf_log.content)
    assert "Count" in waf_doc["Action"]

    falco_log = render_runtime_shield_manifest(shield, "falco")
    falco_doc = yaml.safe_load(falco_log.content)
    assert falco_doc[0]["priority"] == "WARNING"
    assert falco_doc[0]["enabled"] is True

    # Promote to enforce -> blocking actions activate across all 4 formats
    ctrl.transition(shield.shield_id, "enforce")
    assert (
        yaml.safe_load(render_runtime_shield_manifest(shield, "tetragon").content)["spec"][
            "kprobes"
        ][0]["selectors"][0]["matchActions"][0]["action"]
        == "Sigkill"
    )
    env_enforced = yaml.safe_load(render_runtime_shield_manifest(shield, "envoy").content)
    assert env_enforced["spec"]["action"] == "DENY"
    assert "Block" in json.loads(render_runtime_shield_manifest(shield, "wafv2").content)["Action"]
    falco_enforced = yaml.safe_load(render_runtime_shield_manifest(shield, "falco").content)
    assert falco_enforced[0]["priority"] == "CRITICAL"

    # Retire -> no-op kprobes/rules & disabled Falco rule
    ctrl.transition(shield.shield_id, "retired_after_patch", retired_by_commit_sha="deadbeef1234")
    tet_ret = yaml.safe_load(render_runtime_shield_manifest(shield, "tetragon").content)
    assert tet_ret["spec"]["kprobes"] == []
    falco_ret = yaml.safe_load(render_runtime_shield_manifest(shield, "falco").content)
    assert falco_ret[0]["enabled"] is False
    assert set(SUPPORTED_MANIFEST_FORMATS) == {"tetragon", "falco", "envoy", "wafv2"}


@pytest.mark.asyncio
async def test_prometheus_canary_collector_ssrf_guard_and_rollback_webhook() -> None:
    """Collector blocks SSRF/IMDS, parses PromQL filtering NaN, and signs rollback webhooks."""
    collector = PrometheusCanaryCollector()
    imds_cfg = PrometheusACAConfig(
        prometheus_url="http://169.254.169.254/latest/meta-data",
        baseline_latency_promql="base_lat",
        canary_latency_promql="can_lat",
        baseline_error_promql="base_err",
        canary_error_promql="can_err",
    )
    with pytest.raises(ValueError, match="Blocked cloud metadata"):
        await collector.collect_and_analyze(wave_id="wave-0", config=imds_cfg)

    # Verify NaN/Inf filtering
    parsed = extract_promql_series_values(
        {
            "status": "success",
            "data": {"result": [{"values": [[1, "12.5"], [2, "NaN"], [3, "Inf"], [4, "14.2"]]}]},
        }
    )
    assert parsed == [12.5, 14.2]

    # Mock Prometheus returning degraded canary latency + error spike + Flagger rollback webhook
    hook_calls: list[tuple[bytes, str]] = []
    hook_secret = "flagger-hmac-secret-27b"

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/query_range":
            q = request.url.params.get("query", "")
            series_map = {
                "base_lat": [40.0 + i * 0.5 for i in range(10)],
                "can_lat": [185.0 + i * 2.0 for i in range(10)],
                "base_err": [0.001 + i * 0.0001 for i in range(10)],
                "can_err": [0.085 + i * 0.002 for i in range(10)],
            }
            vals = [[1700000000 + idx * 60, str(v)] for idx, v in enumerate(series_map[q])]
            return httpx.Response(
                200, json={"status": "success", "data": {"result": [{"values": vals}]}}
            )
        if request.url.path == "/flagger/rollback":
            hook_calls.append((request.content, request.headers.get("X-PVS-Signature-256", "")))
            return httpx.Response(202, json={"accepted": True})
        return httpx.Response(404)

    mock_collector = PrometheusCanaryCollector(transport=httpx.MockTransport(_handler))
    cfg = PrometheusACAConfig(
        prometheus_url="http://prometheus.internal:9090",
        baseline_latency_promql="base_lat",
        canary_latency_promql="can_lat",
        baseline_error_promql="base_err",
        canary_error_promql="can_err",
        allowed_hosts=("prometheus.internal", "flagger.internal"),
        allow_http=True,
        resolve_dns=False,
        rollback_webhook_url="http://flagger.internal/flagger/rollback",
        rollback_webhook_secret=hook_secret,
    )
    res = await mock_collector.collect_and_analyze(wave_id="wave-pix-0", config=cfg)
    assert res.report.verdict == "rollback"
    assert res.rollback_webhook_dispatched is True
    assert res.rollback_webhook_status == 202
    assert len(hook_calls) == 1
    assert verify_hmac_signature(hook_calls[0][0], hook_calls[0][1], hook_secret) is True


def test_runtime_shield_manifest_export_and_live_aca_api_routes() -> None:
    """GET /runtime-shields/{id}/manifest and POST /waves/{id}/aca/live work end-to-end."""
    cfg = ProductionSettings(
        database_url=":memory:",
        api_keys={
            "test-api-key": TenantContext(
                tenant_id="tenant-bank",
                user_id="admin@bank.com",
                role="platform_admin",
                permissions=frozenset({"*"}),
            )
        },
        enable_product_platform=True,
    )
    app = create_production_app(cfg)
    client = TestClient(app)
    headers = {"X-API-Key": "test-api-key", "X-Tenant-ID": "tenant-bank"}

    overview = client.get("/api/v1/pr-governance/overview", headers=headers).json()
    shield_id = overview["runtime_shields"][0]["shield_id"]

    for fmt in SUPPORTED_MANIFEST_FORMATS:
        r = client.get(
            f"/api/v1/pr-governance/runtime-shields/{shield_id}/manifest",
            params={"format": fmt},
            headers=headers,
        )
        assert r.status_code == 200, r.text
        data: dict[str, Any] = r.json()
        assert data["format"] == fmt
        assert data["shield_id"] == shield_id
        assert len(data["sha256"]) == 64

    # SSRF attempt against cloud IMDS on live ACA endpoint must fail-closed with 422
    wave_id = overview["waves"][0]["wave_id"]
    bad = client.post(
        f"/api/v1/pr-governance/waves/{wave_id}/aca/live",
        headers=headers,
        json={
            "prometheus_url": "http://169.254.169.254/meta",
            "baseline_latency_promql": "base_lat",
            "canary_latency_promql": "can_lat",
            "baseline_error_promql": "base_err",
            "canary_error_promql": "can_err",
        },
    )
    assert bad.status_code == 422
