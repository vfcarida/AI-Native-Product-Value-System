"""Prometheus-backed SLO/SLI evaluation engine with error-budget tracking (W3-01).

Evaluates the 15 declarative SLOs loaded from ``config/slo/slo_definitions.yaml``,
computes remaining error budgets and Google SRE burn rates via :class:`ErrorBudgetTracker`,
exposes low-cardinality Prometheus metrics on an optional isolated :class:`CollectorRegistry`,
and dispatches violations through :class:`SLOAlertManager` (AlertManager v2 API).
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import logging
import math
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import httpx
import yaml
from prometheus_client import CollectorRegistry, Counter, Gauge, start_http_server

from product_value_system.monitoring.alert_manager import (
    SLOAlertManager,
    format_alertmanager_payload,
)
from product_value_system.monitoring.error_budget import ComparisonOp, ErrorBudgetTracker
from product_value_system.monitoring.metrics import PVSMetrics

logger = logging.getLogger(__name__)

_WINDOW_RE = re.compile(r"^(\d+)([smhdw])$")
VALID_CATEGORIES = frozenset({"availability", "latency", "quality", "business"})
VALID_SEVERITIES = frozenset({"critical", "high", "medium", "low"})
VALID_UNITS = frozenset({"ratio", "seconds"})
HIGH_CARDINALITY_LABELS = frozenset(
    {"user_id", "run_id", "request_id", "trace_id", "session_id", "email", "ip"}
)
EvaluationState = Literal["compliant", "violated", "unknown"]


@dataclass(frozen=True, slots=True)
class SLODefinition:
    """Validated declarative SLO specification parsed from YAML."""

    id: str
    name: str
    category: str
    description: str
    sli_metric_query: str
    sli_unit: str
    target: float
    measurement_window: timedelta
    error_budget: dict[str, Any]
    severity: str
    runbook_url: str
    enabled: bool = True
    comparison: ComparisonOp = "gte"
    recording_rule: str = ""
    business_impact: str = ""

    def build_budget_tracker(
        self,
        *,
        warning_remaining: float = 0.50,
        critical_remaining: float = 0.10,
        freeze_threshold: float = 0.10,
    ) -> ErrorBudgetTracker:
        """Create an :class:`ErrorBudgetTracker` tailored to this SLO's unit and comparison."""
        total = self.error_budget.get("total")
        tolerance = self.error_budget.get("tolerance")
        return ErrorBudgetTracker(
            target=self.target,
            total_error_budget=float(total) if total is not None else None,
            tolerance=float(tolerance) if tolerance is not None else None,
            comparison=self.comparison,
            warning_remaining=warning_remaining,
            critical_remaining=critical_remaining,
            freeze_threshold=freeze_threshold,
        )


@dataclass(frozen=True, slots=True)
class SLIResult:
    """Outcome of evaluating a single SLO against Prometheus."""

    slo_id: str
    timestamp: datetime
    value: float
    target: float
    compliant: bool
    error_budget_remaining: float
    burn_rate: float
    status: EvaluationState = "compliant"
    offending_labels: dict[str, str] = field(default_factory=dict)
    freeze_deploys: bool = False
    reason: str = ""


@dataclass(frozen=True, slots=True)
class SLOViolation:
    """Actionable SLO breach payload forwarded to AlertManager."""

    slo_id: str
    slo_name: str
    timestamp: datetime
    current_value: float
    target_value: float
    degradation_pct: float
    severity: str
    runbook_url: str
    details: dict[str, Any]


def parse_window(window_str: str) -> timedelta:
    """Parse duration literals (``30s``, ``5m``, ``1h``, ``7d``, ``4w``) into ``timedelta``."""
    cleaned = window_str.strip()
    match = _WINDOW_RE.match(cleaned)
    if not match:
        raise ValueError(f"Invalid measurement window format: {window_str!r}")
    amount = int(match.group(1))
    if amount <= 0:
        raise ValueError(f"Measurement window must be positive: {window_str!r}")
    unit = match.group(2)
    unit_map = {
        "s": timedelta(seconds=amount),
        "m": timedelta(minutes=amount),
        "h": timedelta(hours=amount),
        "d": timedelta(days=amount),
        "w": timedelta(weeks=amount),
    }
    return unit_map[unit]


def compute_slo_config_sha256(config_path: str | Path) -> str:
    """Return cross-platform LF-normalized SHA-256 hex digest of ``slo_definitions.yaml``."""
    raw = Path(config_path).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(raw).hexdigest()


def _infer_comparison(raw_slo: dict[str, Any], unit: str) -> ComparisonOp:
    explicit = raw_slo.get("comparison")
    if explicit in ("gte", "lte"):
        return "gte" if explicit == "gte" else "lte"
    if explicit is not None:
        raise ValueError(f"SLO {raw_slo.get('id')!r}: invalid comparison {explicit!r}")
    if unit == "seconds" or "hallucination" in str(raw_slo.get("id", "")).lower():
        return "lte"
    return "gte"


def _validate_slo_fields(
    slo_id: str,
    category: str,
    severity: str,
    unit: str,
    query: str,
    target: float,
) -> None:
    """Validate category, severity, unit, query, and numeric target bounds for an SLO."""
    if category not in VALID_CATEGORIES:
        raise ValueError(f"SLO {slo_id!r}: unsupported category {category!r}")
    if severity not in VALID_SEVERITIES:
        raise ValueError(f"SLO {slo_id!r}: unsupported severity {severity!r}")
    if unit not in VALID_UNITS:
        raise ValueError(f"SLO {slo_id!r}: unsupported SLI unit {unit!r}")
    if not query:
        raise ValueError(f"SLO {slo_id!r}: empty metric_query")
    if unit == "ratio" and not (0.0 <= target <= 1.0):
        raise ValueError(f"SLO {slo_id!r}: ratio target {target} outside [0.0, 1.0]")
    if unit == "seconds" and target <= 0.0:
        raise ValueError(f"SLO {slo_id!r}: latency target {target} must be > 0")


def _parse_slo_item(item: Any, seen_ids: set[str]) -> SLODefinition:
    """Validate and convert one raw YAML SLO mapping into an ``SLODefinition``."""
    if not isinstance(item, dict):
        raise ValueError("Each SLO entry must be a YAML mapping")
    slo_id = str(item["id"]).strip()
    if not slo_id or slo_id in seen_ids:
        raise ValueError(f"Empty or duplicate SLO id: {slo_id!r}")
    seen_ids.add(slo_id)

    enabled = bool(item.get("enabled", True))
    category = str(item["category"]).strip()
    severity = str(item["severity"]).strip()
    sli = item["sli"]
    unit = str(sli["unit"]).strip()
    query = str(sli["metric_query"]).strip()
    target = float(item["target"])
    _validate_slo_fields(slo_id, category, severity, unit, query, target)

    budget = dict(item["error_budget"])
    if "total" not in budget and "tolerance" not in budget:
        raise ValueError(f"SLO {slo_id!r}: error_budget must declare 'total' or 'tolerance'")

    return SLODefinition(
        id=slo_id,
        name=str(item["name"]).strip(),
        category=category,
        description=str(item["description"]).strip(),
        sli_metric_query=query,
        sli_unit=unit,
        target=target,
        measurement_window=parse_window(str(item["measurement_window"])),
        error_budget=budget,
        severity=severity,
        runbook_url=str(item["runbook_url"]).strip(),
        enabled=enabled,
        comparison=_infer_comparison(item, unit),
        recording_rule=str(item.get("recording_rule", "")).strip(),
        business_impact=str(item.get("business_impact", "")).strip(),
    )


def load_slo_definitions(
    config_path: str | Path, *, include_disabled: bool = False
) -> tuple[list[SLODefinition], dict[str, float]]:
    """Load and validate declarative SLO definitions and policy defaults from YAML."""
    path = Path(config_path)
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("slos"), list):
        raise ValueError(f"Invalid SLO config (expected mapping with 'slos' list): {path}")

    policy_raw = raw.get("error_budget_policy") or {}
    policy = {
        "warning_remaining": float(policy_raw.get("warning_remaining_threshold", 0.50)),
        "critical_remaining": float(policy_raw.get("critical_remaining_threshold", 0.10)),
        "freeze_threshold": float(policy_raw.get("freeze_deploys_below_remaining", 0.10)),
    }

    definitions: list[SLODefinition] = []
    seen_ids: set[str] = set()
    for item in raw["slos"]:
        definition = _parse_slo_item(item, seen_ids)
        if definition.enabled or include_disabled:
            definitions.append(definition)

    return definitions, policy


class SLOEngine:
    """Asynchronous Prometheus SLO evaluation engine with retry and AlertManager v2 routing."""

    def __init__(
        self,
        config_path: str | Path,
        prometheus_url: str,
        alertmanager_url: str | None = None,
        *,
        evaluation_interval: int = 60,
        timeout_seconds: float = 30.0,
        max_retries: int = 3,
        retry_base_delay: float = 0.25,
        registry: CollectorRegistry | None = None,
        http_client: httpx.AsyncClient | None = None,
        alert_manager: SLOAlertManager | None = None,
        pvs_metrics: PVSMetrics | None = None,
    ) -> None:
        self.config_path = Path(config_path)
        self.prometheus_url = prometheus_url.rstrip("/")
        self.alertmanager_url = alertmanager_url.rstrip("/") if alertmanager_url else None
        self.evaluation_interval = max(1, evaluation_interval)
        self.max_retries = max(1, max_retries)
        self.retry_base_delay = max(0.0, retry_base_delay)
        self.pvs_metrics = pvs_metrics

        self.slo_definitions, self.policy = load_slo_definitions(self.config_path)
        self._owns_client = http_client is None
        self.http_client = http_client or httpx.AsyncClient(timeout=timeout_seconds)
        self.alert_manager = alert_manager or SLOAlertManager(
            self.alertmanager_url,
            timeout_seconds=min(timeout_seconds, 10.0),
            max_retries=self.max_retries,
            retry_base_delay=self.retry_base_delay,
            http_client=self.http_client,
        )

        # Default isolated CollectorRegistry avoids duplicate timeseries errors across instances.
        self.registry = registry if registry is not None else CollectorRegistry()
        self.slo_compliance_gauge = Gauge(
            "product_value_slo_compliance",
            "SLO compliance status (1 = compliant, 0 = violated)",
            ["slo_id", "slo_name", "category"],
            registry=self.registry,
        )
        self.error_budget_remaining_gauge = Gauge(
            "product_value_slo_error_budget_remaining",
            "Error budget remaining fraction (0.0 to 1.0)",
            ["slo_id", "slo_name", "category"],
            registry=self.registry,
        )
        self.slo_burn_rate_gauge = Gauge(
            "product_value_slo_burn_rate",
            "Instantaneous SLO error budget burn rate multiplier",
            ["slo_id", "slo_name", "category"],
            registry=self.registry,
        )
        self.slo_violations_counter = Counter(
            "product_value_slo_violations_total",
            "Total SLO violations detected",
            ["slo_id", "slo_name", "severity"],
            registry=self.registry,
        )

    async def __aenter__(self) -> SLOEngine:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close owned async HTTP clients cleanly."""
        await self.alert_manager.aclose()
        if self._owns_client:
            await self.http_client.aclose()

    async def query_prometheus_samples(self, query: str) -> list[tuple[dict[str, str], float]]:
        """Query Prometheus instant API with exponential backoff retry (EH1)."""
        endpoint = f"{self.prometheus_url}/api/v1/query"
        last_exc: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                response = await self.http_client.get(endpoint, params={"query": query})
                response.raise_for_status()
                payload = response.json()
                break
            except (httpx.HTTPError, OSError, ValueError) as exc:
                last_exc = exc
                if attempt + 1 < self.max_retries and self.retry_base_delay > 0.0:
                    await asyncio.sleep(self.retry_base_delay * (2**attempt))
        else:
            raise RuntimeError(
                f"Prometheus query failed after {self.max_retries} attempts: {last_exc}"
            ) from last_exc

        if payload.get("status") != "success":
            raise ValueError(f"Prometheus returned non-success status: {payload}")

        data = payload.get("data") or {}
        result_type = data.get("resultType", "vector")
        result = data.get("result")
        if not result:
            return []
        if result_type == "scalar":
            return [({}, float(result[1]))]

        samples: list[tuple[dict[str, str], float]] = []
        for series in result:
            raw_val = series.get("value")
            if not raw_val or len(raw_val) < 2:
                continue
            metric_labels = {str(k): str(v) for k, v in (series.get("metric") or {}).items()}
            samples.append((metric_labels, float(raw_val[1])))
        return samples

    async def query_prometheus(self, query: str, *, comparison: ComparisonOp = "gte") -> float:
        """Query Prometheus and return the worst-performing finite sample value."""
        samples = await self.query_prometheus_samples(query)
        finite = [val for _, val in samples if math.isfinite(val)]
        if not finite:
            raise ValueError(f"No finite data returned for PromQL query: {query}")
        return min(finite) if comparison == "gte" else max(finite)

    async def evaluate_slo(self, slo: SLODefinition) -> SLIResult:
        """Evaluate one SLO definition and select the worst offending label series."""
        now = datetime.now(UTC)
        samples = await self.query_prometheus_samples(slo.sli_metric_query)
        finite = [(labels, val) for labels, val in samples if math.isfinite(val)]
        if not finite:
            # EH1: empty traffic / NaN division-by-zero marks SLO unknown (never fires bogus alert).
            return SLIResult(
                slo_id=slo.id,
                timestamp=now,
                value=0.0,
                target=slo.target,
                compliant=True,
                error_budget_remaining=1.0,
                burn_rate=0.0,
                status="unknown",
                reason="no_finite_samples",
            )

        worst_labels, current_value = (
            min(finite, key=lambda item: item[1])
            if slo.comparison == "gte"
            else max(finite, key=lambda item: item[1])
        )
        tracker = slo.build_budget_tracker(**self.policy)
        snap = tracker.evaluate(slo.id, current_value, timestamp=now)
        return SLIResult(
            slo_id=slo.id,
            timestamp=now,
            value=current_value,
            target=slo.target,
            compliant=snap.compliant,
            error_budget_remaining=snap.budget_remaining,
            burn_rate=snap.burn_rate,
            status="compliant" if snap.compliant else "violated",
            offending_labels=worst_labels,
            freeze_deploys=snap.freeze_deploys,
        )

    async def check_violation(self, slo: SLODefinition, result: SLIResult) -> SLOViolation | None:
        """Return an :class:`SLOViolation` when ``result`` breaches target and burn threshold."""
        if result.status == "unknown" or result.compliant:
            return None

        if "alert_on_burn_rate" in slo.error_budget:
            threshold = float(slo.error_budget["alert_on_burn_rate"])
            if result.burn_rate < threshold:
                return None
        else:
            # Tolerance-based SLO: alert once tolerance ceiling is crossed (burn_rate >= 1.0x).
            if result.burn_rate < 1.0:
                return None

        denom = slo.target if slo.target > 0.0 else 1.0
        if slo.comparison == "gte":
            degradation_pct = max(0.0, (slo.target - result.value) / denom)
        else:
            degradation_pct = max(0.0, (result.value - slo.target) / denom)

        return SLOViolation(
            slo_id=slo.id,
            slo_name=slo.name,
            timestamp=result.timestamp,
            current_value=result.value,
            target_value=slo.target,
            degradation_pct=degradation_pct,
            severity=slo.severity,
            runbook_url=slo.runbook_url,
            details={
                "error_budget_remaining": result.error_budget_remaining,
                "burn_rate": result.burn_rate,
                "category": slo.category,
                "unit": slo.sli_unit,
                "offending_labels": dict(result.offending_labels),
                "freeze_deploys": result.freeze_deploys,
                "business_impact": slo.business_impact,
            },
        )

    async def fire_alert(self, violation: SLOViolation) -> bool:
        """Deliver a detected violation through :class:`SLOAlertManager`."""
        payload = format_alertmanager_payload(
            slo_id=violation.slo_id,
            slo_name=violation.slo_name,
            category=str(violation.details.get("category", "unknown")),
            severity=violation.severity,
            current_value=violation.current_value,
            target_value=violation.target_value,
            degradation_pct=violation.degradation_pct,
            runbook_url=violation.runbook_url,
            error_budget_remaining=float(violation.details.get("error_budget_remaining", 0.0)),
            burn_rate=float(violation.details.get("burn_rate", 0.0)),
            starts_at_iso=violation.timestamp.isoformat(),
            extra_labels=violation.details.get("offending_labels"),
            unit=str(violation.details.get("unit", "ratio")),
        )
        return await self.alert_manager.send_alert(payload)

    def _record_metrics(self, slo: SLODefinition, result: SLIResult, violated_alert: bool) -> None:
        if result.status == "unknown":
            return
        compliance_val = 1.0 if result.compliant else 0.0
        capped_burn = 1e6 if math.isinf(result.burn_rate) else result.burn_rate
        self.slo_compliance_gauge.labels(
            slo_id=slo.id, slo_name=slo.name, category=slo.category
        ).set(compliance_val)
        self.error_budget_remaining_gauge.labels(
            slo_id=slo.id, slo_name=slo.name, category=slo.category
        ).set(result.error_budget_remaining)
        self.slo_burn_rate_gauge.labels(
            slo_id=slo.id, slo_name=slo.name, category=slo.category
        ).set(capped_burn)
        if violated_alert:
            self.slo_violations_counter.labels(
                slo_id=slo.id, slo_name=slo.name, severity=slo.severity
            ).inc()
        if self.pvs_metrics is not None:
            self.pvs_metrics.record_slo_compliance(
                slo_id=slo.id,
                compliant=result.compliant,
                remaining=result.error_budget_remaining,
                burn_rate=capped_burn,
                slo_name=slo.name,
                category=slo.category,
                severity=slo.severity,
                increment_violation=violated_alert,
            )

    async def evaluate_all_slos(self) -> dict[str, SLIResult]:
        """Evaluate every enabled SLO, isolating single-query errors so remaining SLOs still run."""
        results: dict[str, SLIResult] = {}
        for slo in self.slo_definitions:
            try:
                result = await self.evaluate_slo(slo)
                results[slo.id] = result
                violation = await self.check_violation(slo, result)
                self._record_metrics(slo, result, violated_alert=violation is not None)
                if violation is not None:
                    await self.fire_alert(violation)
            except Exception as exc:
                logger.error("Error evaluating SLO %s: %s", slo.id, exc)
                results[slo.id] = SLIResult(
                    slo_id=slo.id,
                    timestamp=datetime.now(UTC),
                    value=0.0,
                    target=slo.target,
                    compliant=True,
                    error_budget_remaining=1.0,
                    burn_rate=0.0,
                    status="unknown",
                    reason=str(exc),
                )
        return results

    async def run_forever(self, *, stop_event: asyncio.Event | None = None) -> None:
        """Continuously evaluate all SLOs every ``evaluation_interval`` seconds until stopped."""
        logger.info(
            "SLO Engine started: evaluating %d SLOs every %ds against %s",
            len(self.slo_definitions),
            self.evaluation_interval,
            self.prometheus_url,
        )
        while stop_event is None or not stop_event.is_set():
            started = datetime.now(UTC)
            results = await self.evaluate_all_slos()
            compliant = sum(1 for r in results.values() if r.status == "compliant")
            violated = sum(1 for r in results.values() if r.status == "violated")
            unknown = sum(1 for r in results.values() if r.status == "unknown")
            logger.info(
                "[%s] SLO summary: compliant=%d violated=%d unknown=%d buffered_alerts=%d",
                started.isoformat(),
                compliant,
                violated,
                unknown,
                self.alert_manager.pending_count,
            )
            elapsed = (datetime.now(UTC) - started).total_seconds()
            delay = max(0.0, self.evaluation_interval - elapsed)
            if stop_event is None:
                await asyncio.sleep(delay)
            else:
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=delay)
                except TimeoutError:
                    continue


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for standalone SLO engine execution (e.g., Docker Compose sidecar)."""
    parser = argparse.ArgumentParser(description="Run the Product Value System SLO/SLI engine.")
    parser.add_argument("--config", default="config/slo/slo_definitions.yaml")
    parser.add_argument("--prometheus-url", default="http://localhost:9090")
    parser.add_argument("--alertmanager-url", default=None)
    parser.add_argument("--interval", type=int, default=60)
    parser.add_argument("--metrics-port", type=int, default=0, help="Expose /metrics if > 0")
    parser.add_argument("--once", action="store_true", help="Run a single evaluation pass and exit")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    async def _run() -> int:
        async with SLOEngine(
            config_path=args.config,
            prometheus_url=args.prometheus_url,
            alertmanager_url=args.alertmanager_url,
            evaluation_interval=args.interval,
        ) as engine:
            if args.metrics_port > 0:
                start_http_server(args.metrics_port, registry=engine.registry)
                logger.info("Serving SLO Prometheus metrics on :%d/metrics", args.metrics_port)
            if args.once:
                results = await engine.evaluate_all_slos()
                return 1 if any(r.status == "violated" for r in results.values()) else 0
            await engine.run_forever()
            return 0

    return asyncio.run(_run())


if __name__ == "__main__":
    raise SystemExit(main())
