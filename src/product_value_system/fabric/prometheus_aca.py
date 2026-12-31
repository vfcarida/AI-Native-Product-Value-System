"""Live Prometheus / OpenTelemetry PromQL Collector for Statistical ACA (Wave 27B).

Bridges live Prometheus / OTel metric series into
:class:`~product_value_system.fabric.canary_wave_controller.StatisticalCanaryAnalyzer`
(Mann-Whitney U for non-normal p99 latency + Welch's t-test for error rates +
Cohen's d effect size), with strict SSRF defense via
:func:`~product_value_system.idp.executors.validate_outbound_url` and optional
HMAC-SHA256-signed Flagger / Argo Rollouts webhook dispatch on ``rollback``.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from product_value_system.fabric.canary_wave_controller import (
    CanaryAnalysisReport,
    StatisticalCanaryAnalyzer,
)
from product_value_system.idp.executors import (
    compute_hmac_signature,
    validate_outbound_url,
)


@dataclass(frozen=True)
class PrometheusACAConfig:
    """Configuration for live PromQL-backed Automated Canary Analysis."""

    prometheus_url: str
    baseline_latency_promql: str
    canary_latency_promql: str
    baseline_error_promql: str
    canary_error_promql: str
    window_minutes: int = 15
    step_seconds: int = 60
    allowed_hosts: tuple[str, ...] = ()
    allow_http: bool = False
    resolve_dns: bool = True
    bearer_token: str = ""
    timeout_seconds: float = 10.0
    rollback_webhook_url: str = ""
    rollback_webhook_secret: str = ""


@dataclass(frozen=True)
class LiveACAResult:
    """Outcome returned from live Prometheus-backed Statistical ACA execution."""

    wave_id: str
    prometheus_url: str
    sample_counts: dict[str, int]
    report: CanaryAnalysisReport
    rollback_webhook_dispatched: bool = False
    rollback_webhook_status: int | None = None
    collected_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def to_dict(self) -> dict[str, Any]:
        """Serialize live ACA execution result to a JSON-safe dictionary."""
        return {
            "wave_id": self.wave_id,
            "prometheus_url": self.prometheus_url,
            "sample_counts": dict(self.sample_counts),
            "report": self.report.to_dict(),
            "rollback_webhook_dispatched": self.rollback_webhook_dispatched,
            "rollback_webhook_status": self.rollback_webhook_status,
            "collected_at": self.collected_at,
        }


def extract_promql_series_values(payload: dict[str, Any]) -> list[float]:
    """Extract finite numeric float samples from a Prometheus ``query_range`` JSON payload."""
    if payload.get("status") != "success":
        err = payload.get("error") or "unknown Prometheus error"
        raise RuntimeError(f"Prometheus query_range returned non-success status: {err}")
    data = payload.get("data")
    results = data.get("result") if isinstance(data, dict) else None
    if not isinstance(results, list):
        return []
    samples: list[float] = []
    for series in results:
        if not isinstance(series, dict):
            continue
        raw_vals = series.get("values")
        if not isinstance(raw_vals, list):
            continue
        for pair in raw_vals:
            if not isinstance(pair, (list, tuple)) or len(pair) < 2:
                continue
            try:
                num = float(pair[1])
            except (TypeError, ValueError):
                continue
            if math.isfinite(num):
                samples.append(num)
    return samples


class PrometheusCanaryCollector:
    """SSRF-guarded PromQL collector feeding live telemetry to Statistical ACA."""

    def __init__(
        self,
        *,
        analyzer: StatisticalCanaryAnalyzer | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._analyzer = analyzer or StatisticalCanaryAnalyzer()
        self._transport = transport

    async def _query_range(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        promql: str,
        *,
        start_ts: float,
        end_ts: float,
        step_seconds: int,
    ) -> list[float]:
        resp = await client.get(
            f"{base_url.rstrip('/')}/api/v1/query_range",
            params={
                "query": promql,
                "start": f"{start_ts:.3f}",
                "end": f"{end_ts:.3f}",
                "step": str(max(1, int(step_seconds))),
            },
        )
        resp.raise_for_status()
        body = resp.json()
        if not isinstance(body, dict):
            raise RuntimeError("Prometheus response payload was not a JSON object")
        return extract_promql_series_values(body)

    async def _dispatch_rollback_webhook(
        self,
        *,
        wave_id: str,
        report: CanaryAnalysisReport,
        config: PrometheusACAConfig,
    ) -> tuple[bool, int | None]:
        """Dispatch an HMAC-SHA256-signed Flagger/Argo Rollouts rollback webhook."""
        if not config.rollback_webhook_url.strip():
            return False, None
        safe_hook = validate_outbound_url(
            config.rollback_webhook_url,
            allowed_hosts=config.allowed_hosts,
            allow_http=config.allow_http,
            resolve_dns=config.resolve_dns,
        )
        body_bytes = json.dumps(
            {
                "event": "pvs.canary.rollback",
                "wave_id": wave_id,
                "verdict": report.verdict,
                "violated_metrics": list(report.violated_metrics),
                "summary": report.summary,
                "evaluated_at": report.evaluated_at,
            },
            sort_keys=True,
        ).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if config.rollback_webhook_secret:
            headers["X-PVS-Signature-256"] = compute_hmac_signature(
                body_bytes, config.rollback_webhook_secret
            )
        client_kwargs: dict[str, Any] = {"timeout": httpx.Timeout(config.timeout_seconds)}
        if self._transport is not None:
            client_kwargs["transport"] = self._transport
        async with httpx.AsyncClient(**client_kwargs) as hook_client:
            resp = await hook_client.post(safe_hook, content=body_bytes, headers=headers)
            return resp.status_code < 400, resp.status_code

    async def collect_and_analyze(
        self,
        *,
        wave_id: str,
        config: PrometheusACAConfig,
        now_utc: datetime | None = None,
    ) -> LiveACAResult:
        """Query live Prometheus series, run Statistical ACA, and optionally notify rollback."""
        safe_url = validate_outbound_url(
            config.prometheus_url,
            allowed_hosts=config.allowed_hosts,
            allow_http=config.allow_http,
            resolve_dns=config.resolve_dns,
        )
        end_dt = now_utc or datetime.now(UTC)
        start_dt = end_dt - timedelta(minutes=max(1, int(config.window_minutes)))
        headers: dict[str, str] = {"Accept": "application/json"}
        if config.bearer_token.strip():
            headers["Authorization"] = f"Bearer {config.bearer_token.strip()}"

        client_kwargs: dict[str, Any] = {
            "headers": headers,
            "timeout": httpx.Timeout(config.timeout_seconds),
        }
        if self._transport is not None:
            client_kwargs["transport"] = self._transport

        async with httpx.AsyncClient(**client_kwargs) as client:
            base_lat = await self._query_range(
                client,
                safe_url,
                config.baseline_latency_promql,
                start_ts=start_dt.timestamp(),
                end_ts=end_dt.timestamp(),
                step_seconds=config.step_seconds,
            )
            canary_lat = await self._query_range(
                client,
                safe_url,
                config.canary_latency_promql,
                start_ts=start_dt.timestamp(),
                end_ts=end_dt.timestamp(),
                step_seconds=config.step_seconds,
            )
            base_err = await self._query_range(
                client,
                safe_url,
                config.baseline_error_promql,
                start_ts=start_dt.timestamp(),
                end_ts=end_dt.timestamp(),
                step_seconds=config.step_seconds,
            )
            canary_err = await self._query_range(
                client,
                safe_url,
                config.canary_error_promql,
                start_ts=start_dt.timestamp(),
                end_ts=end_dt.timestamp(),
                step_seconds=config.step_seconds,
            )

        report = self._analyzer.analyze(
            baseline_latency_ms=base_lat,
            canary_latency_ms=canary_lat,
            baseline_error_rates=base_err,
            canary_error_rates=canary_err,
        )
        dispatched = False
        hook_status: int | None = None
        if report.verdict == "rollback":
            dispatched, hook_status = await self._dispatch_rollback_webhook(
                wave_id=wave_id,
                report=report,
                config=config,
            )

        return LiveACAResult(
            wave_id=wave_id,
            prometheus_url=safe_url,
            sample_counts={
                "baseline_latency_ms": len(base_lat),
                "canary_latency_ms": len(canary_lat),
                "baseline_error_rates": len(base_err),
                "canary_error_rates": len(canary_err),
            },
            report=report,
            rollback_webhook_dispatched=dispatched,
            rollback_webhook_status=hook_status,
        )


__all__ = [
    "LiveACAResult",
    "PrometheusACAConfig",
    "PrometheusCanaryCollector",
    "extract_promql_series_values",
]
