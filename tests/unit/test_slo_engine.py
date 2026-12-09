"""Unit and regression tests for W3-01 SLOEngine, SLOAlertManager, hash lock, and CLIs."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest

from product_value_system.monitoring.alert_manager import SLOAlertManager
from product_value_system.monitoring.metrics import PVSMetrics
from product_value_system.monitoring.slo_engine import (
    SLIResult,
    SLODefinition,
    SLOEngine,
    compute_slo_config_sha256,
    load_slo_definitions,
    parse_window,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SLO_CONFIG = REPO_ROOT / "config" / "slo" / "slo_definitions.yaml"
HASH_FILE = REPO_ROOT / "tests" / "fixtures" / ".slo_definitions_hash"

pytestmark = [pytest.mark.unit]


def _load_script(name: str) -> ModuleType:
    path = REPO_ROOT / "scripts" / "monitoring" / f"{name}.py"
    mod_name = f"pvs_monitoring_script_{name}"
    spec = importlib.util.spec_from_file_location(mod_name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


def _prom_vector(series: list[tuple[dict[str, str], str | float]]) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "status": "success",
            "data": {
                "resultType": "vector",
                "result": [
                    {"metric": lbls, "value": [1733756400, str(val)]} for lbls, val in series
                ],
            },
        },
    )


def test_slo_engine_loads_15_definitions() -> None:
    """Engine loads exactly 15 validated SLOs across the 4 required categories."""
    defs, policy = load_slo_definitions(SLO_CONFIG)
    assert len(defs) == 15
    assert all(isinstance(d, SLODefinition) for d in defs)
    counts: dict[str, int] = {}
    for d in defs:
        counts[d.category] = counts.get(d.category, 0) + 1
    assert counts == {"availability": 3, "latency": 4, "quality": 5, "business": 3}
    assert by_id(defs, "slo-quality-hallucination").comparison == "lte"
    assert policy["freeze_threshold"] == 0.10
    assert parse_window("30d").days == 30
    assert parse_window("1h").total_seconds() == 3600
    with pytest.raises(ValueError, match="Invalid measurement window"):
        parse_window("15x")


def by_id(defs: list[SLODefinition], slo_id: str) -> SLODefinition:
    return next(d for d in defs if d.id == slo_id)


@pytest.mark.regression
def test_slo_definitions_hash() -> None:
    """Guard against accidental edits to production SLO targets/thresholds."""
    assert HASH_FILE.is_file(), f"Missing SHA-256 lock: {HASH_FILE}"
    expected = HASH_FILE.read_text(encoding="utf-8").strip()
    assert compute_slo_config_sha256(SLO_CONFIG) == expected


async def test_slo_engine_evaluates_availability_inverted_and_multiseries() -> None:
    """Evaluates normal ratio, inverted hallucination ratio, and worst-offender adapter vector."""

    def _handler(request: httpx.Request) -> httpx.Response:
        q = request.url.params.get("query", "")
        if "llm_request_total" in q:
            return _prom_vector([({"adapter": "openai"}, 0.999), ({"adapter": "bedrock"}, 0.970)])
        if "hallucination" in q:
            return _prom_vector([({}, 0.015)])
        return _prom_vector([({}, 0.9995)])

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        engine = SLOEngine(SLO_CONFIG, "http://prom.test", http_client=client, retry_base_delay=0.0)
        avail = await engine.evaluate_slo(by_id(engine.slo_definitions, "slo-availability-overall"))
        assert avail.compliant is True
        assert avail.value == pytest.approx(0.9995)
        assert avail.error_budget_remaining > 0.9

        halluc = await engine.evaluate_slo(
            by_id(engine.slo_definitions, "slo-quality-hallucination")
        )
        assert halluc.compliant is True
        assert halluc.value == pytest.approx(0.015)

        adapter = await engine.evaluate_slo(
            by_id(engine.slo_definitions, "slo-availability-per-adapter")
        )
        assert adapter.compliant is False
        assert adapter.offending_labels == {"adapter": "bedrock"}
        assert adapter.burn_rate == pytest.approx(6.0)
        violation = await engine.check_violation(
            by_id(engine.slo_definitions, "slo-availability-per-adapter"), adapter
        )
        assert violation is not None
        assert violation.severity == "high"


async def test_slo_engine_handles_empty_nan_and_transient_retry() -> None:
    """Retries transient 503s with backoff and marks empty/NaN queries unknown (no alert)."""
    attempts = {"count": 0}

    def _handler(request: httpx.Request) -> httpx.Response:
        q = request.url.params.get("query", "")
        if "hallucination" in q:
            return _prom_vector([({}, "NaN")])
        if "relevance" in q:
            return _prom_vector([])
        attempts["count"] += 1
        if attempts["count"] == 1:
            return httpx.Response(503, text="overloaded")
        return _prom_vector([({}, 0.9999)])

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        engine = SLOEngine(
            SLO_CONFIG,
            "http://prom.test",
            http_client=client,
            max_retries=3,
            retry_base_delay=0.0,
        )
        ok = await engine.evaluate_slo(by_id(engine.slo_definitions, "slo-availability-overall"))
        assert ok.status == "compliant"
        assert attempts["count"] == 2

        nan_res = await engine.evaluate_slo(
            by_id(engine.slo_definitions, "slo-quality-hallucination")
        )
        assert nan_res.status == "unknown"
        assert (
            await engine.check_violation(
                by_id(engine.slo_definitions, "slo-quality-hallucination"), nan_res
            )
            is None
        )

        empty_res = await engine.evaluate_slo(
            by_id(engine.slo_definitions, "slo-quality-relevance")
        )
        assert empty_res.status == "unknown"


async def test_slo_engine_evaluate_all_fires_alertmanager_v2_and_updates_metrics() -> None:
    """Full 15-SLO sweep completes quickly, updates PVSMetrics, and emits AlertManager v2 JSON."""
    posted_alerts: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v2/alerts":
            posted_alerts.extend(json.loads(request.content.decode("utf-8")))
            return httpx.Response(200, json={"status": "success"})
        q = request.url.params.get("query", "")
        if "histogram_quantile" in q or "max(" in q:
            return _prom_vector([({}, 1.2)])
        if "hallucination" in q:
            return _prom_vector([({}, 0.01)])
        if 'status="success"' in q and "by (use_case)" not in q and "llm_request_total" not in q:
            return _prom_vector([({}, 0.985)])  # 15x burn rate -> triggers critical alert
        return _prom_vector([({}, 0.999)])

    pvs_metrics = PVSMetrics(enable_prometheus=False)
    started = time.perf_counter()
    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        engine = SLOEngine(
            SLO_CONFIG,
            "http://prom.test",
            alertmanager_url="http://am.test",
            http_client=client,
            retry_base_delay=0.0,
            pvs_metrics=pvs_metrics,
        )
        results = await engine.evaluate_all_slos()
    elapsed = time.perf_counter() - started

    assert len(results) == 15
    assert elapsed < 2.0
    assert results["slo-availability-overall"].status == "violated"
    assert len(posted_alerts) == 1
    assert posted_alerts[0]["labels"]["slo_id"] == "slo-availability-overall"
    assert posted_alerts[0]["labels"]["severity"] == "critical"
    assert "slo-availability-overall.md" in posted_alerts[0]["annotations"]["runbook_url"]
    assert pvs_metrics.get_snapshot()["slo_compliance"]["slo-availability-overall"] == 0.0
    assert pvs_metrics.get_snapshot()["slo_violations"]["slo-availability-overall"] == 1


async def test_alertmanager_buffers_during_outage_and_flushes_on_recovery() -> None:
    """EH2: undelivered alerts queue locally while AlertManager fails, then flush on recovery."""
    state = {"up": False, "received": 0}

    def _handler(request: httpx.Request) -> httpx.Response:
        if not state["up"]:
            return httpx.Response(503)
        state["received"] += len(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200)

    sample_alert = {
        "labels": {"alertname": "SLO_Test_Violated", "slo_id": "slo-test", "severity": "critical"},
        "annotations": {"summary": "Test", "runbook_url": "https://example.test/rb"},
    }
    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        am = SLOAlertManager(
            "http://am.test", max_retries=1, retry_base_delay=0.0, http_client=client
        )
        assert await am.send_alert(sample_alert) is False
        assert am.pending_count == 1
        state["up"] = True
        flushed = await am.flush_buffer()
        assert flushed == 1
        assert am.pending_count == 0
        assert state["received"] == 1


async def test_run_forever_exits_on_stop_event_and_cli_scripts(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify cooperative shutdown of run_forever plus validate_slos & simulate_slo_violation."""
    stop = asyncio.Event()

    def _handler(_: httpx.Request) -> httpx.Response:
        stop.set()
        return _prom_vector([])

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        engine = SLOEngine(
            SLO_CONFIG, "http://prom.test", http_client=client, evaluation_interval=1
        )
        await engine.run_forever(stop_event=stop)

    # Tolerance-based violation check
    p95 = by_id(engine.slo_definitions, "slo-latency-p95")
    breach = SLIResult(p95.id, datetime.now(UTC), 6.2, 5.0, False, 0.0, 1.2, status="violated")
    assert await engine.check_violation(p95, breach) is not None

    val_mod = _load_script("validate_slos")
    assert val_mod.main(["--config", str(SLO_CONFIG), "--check-hash"]) == 0

    sim_mod = _load_script("simulate_slo_violation")
    capsys.readouterr()
    assert (
        sim_mod.main(
            ["--slo-id", "slo-quality-hallucination", "--inject-failures", "80", "--dry-run"]
        )
        == 0
    )
    sim_out = capsys.readouterr().out
    payload = json.loads(sim_out[sim_out.index("{") :])
    assert payload["labels"]["slo_id"] == "slo-quality-hallucination"
    assert payload["labels"]["simulated"] == "true"
    assert sim_mod.main(["--slo-id", "does-not-exist", "--dry-run"]) == 1
