"""Unit tests for PVSMetrics W3-01 SLO Prometheus exposition and backward compatibility."""

from __future__ import annotations

import pytest

from product_value_system.monitoring.metrics import PVSMetrics

pytestmark = [pytest.mark.unit]


def test_metrics_emits_slo_compliance_and_error_budget_remaining() -> None:
    """``record_slo_compliance`` emits product_value_slo_* metrics alongside legacy pvs_* lines."""
    metrics = PVSMetrics(enable_prometheus=False)
    metrics.record_request(agent="discovery", status="success", latency_seconds=0.45, tokens=120)
    metrics.record_slo_compliance(
        slo_id="slo-availability-overall",
        slo_name="Overall Availability",
        category="availability",
        severity="critical",
        compliant=True,
        remaining=0.85,
        burn_rate=0.5,
    )
    metrics.record_slo_compliance(
        slo_id="slo-latency-p95",
        slo_name="Latency p95",
        category="latency",
        severity="critical",
        compliant=False,
        remaining=0.0,
        burn_rate=1.4,
        increment_violation=True,
    )

    body_bytes, content_type = metrics.render_prometheus_metrics()
    text = body_bytes.decode("utf-8")
    assert "text/plain" in content_type
    assert 'pvs_requests_total{status="success"} 1' in text
    assert (
        'product_value_slo_compliance{slo_id="slo-availability-overall",'
        'slo_name="Overall Availability",category="availability"} 1.0' in text
    )
    assert (
        'product_value_slo_compliance{slo_id="slo-latency-p95",'
        'slo_name="Latency p95",category="latency"} 0.0' in text
    )
    assert (
        'product_value_slo_error_budget_remaining{slo_id="slo-availability-overall"} 0.85' in text
    )
    assert 'product_value_slo_burn_rate{slo_id="slo-latency-p95"} 1.4' in text
    assert (
        'product_value_slo_violations_total{slo_id="slo-latency-p95",'
        'slo_name="Latency p95",severity="critical"} 1' in text
    )

    snap = metrics.get_snapshot()
    assert snap["slo_compliance"]["slo-availability-overall"] == 1.0
    assert snap["slo_compliance"]["slo-latency-p95"] == 0.0
    assert snap["error_budgets"]["slo-availability-overall"] == 0.85
    assert snap["slo_violations"]["slo-latency-p95"] == 1
