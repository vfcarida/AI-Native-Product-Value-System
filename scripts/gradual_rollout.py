#!/usr/bin/env python3
"""
Automated SLO-gated gradual feature flag rollout CLI (W3-03).

Progresses a feature flag across percentage stages (default: 0 -> 10 -> 50 -> 100),
verifying error rate and P95 latency SLOs aligned with W3-01 Prometheus metrics at
every stage. Halts immediately and invokes the flag kill switch on SLO breach.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx

DEFAULT_STAGES: tuple[int, ...] = (0, 10, 50, 100)
DEFAULT_MAX_ERROR_RATE = 0.01  # Matches W3-01 slo-availability-per-usecase (99%)
DEFAULT_MAX_LATENCY_P95_MS = 5000.0  # Matches W3-01 slo-latency-p95 (5.0s)


@dataclass(frozen=True)
class SLOHealthReading:
    """Observed SLO snapshot collected between rollout percentage increments."""

    error_rate: float
    latency_p95_ms: float
    healthy: bool
    reason: str = "within_slo"

    def to_dict(self) -> dict[str, Any]:
        return {
            "error_rate": round(self.error_rate, 6),
            "latency_p95_ms": round(self.latency_p95_ms, 2),
            "healthy": self.healthy,
            "reason": self.reason,
        }


class SLOHealthChecker(Protocol):
    """Protocol returning SLO health for a feature flag rollout stage."""

    async def check(
        self,
        flag_key: str,
        stage_percentage: int,
    ) -> SLOHealthReading:
        """Query telemetry backend and evaluate SLO thresholds."""


class PrometheusSLOHealthChecker:
    """Queries Prometheus HTTP v1 API using W3-01 request error-rate and latency metrics."""

    def __init__(
        self,
        prometheus_url: str,
        *,
        max_error_rate: float = DEFAULT_MAX_ERROR_RATE,
        max_latency_p95_ms: float = DEFAULT_MAX_LATENCY_P95_MS,
        window: str = "5m",
        timeout: float = 10.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.prometheus_url = prometheus_url.rstrip("/")
        self.max_error_rate = float(max_error_rate)
        self.max_latency_p95_ms = float(max_latency_p95_ms)
        self.window = window
        self.timeout = float(timeout)
        self._http_client = http_client

    async def _instant_query(self, client: httpx.AsyncClient, expr: str) -> float:
        resp = await client.get(
            f"{self.prometheus_url}/api/v1/query",
            params={"query": expr},
        )
        resp.raise_for_status()
        payload = resp.json()
        if payload.get("status") != "success":
            raise RuntimeError(f"Prometheus query failed: {payload}")
        results = (payload.get("data") or {}).get("result") or []
        if not results:
            return 0.0
        raw_val = float(results[0]["value"][1])
        return raw_val if raw_val == raw_val else 0.0  # guard NaN

    async def check(self, flag_key: str, stage_percentage: int) -> SLOHealthReading:  # noqa: ARG002
        err_expr = (
            f"sum(rate(product_value_request_errors_total[{self.window}])) / "
            f"clamp_min(sum(rate(product_value_request_total[{self.window}])), 1e-9)"
        )
        lat_expr = (
            "histogram_quantile(0.95, "
            f"sum by (le) (rate(product_value_request_duration_seconds_bucket[{self.window}]))) "
            "* 1000"
        )
        owns = self._http_client is None
        client = self._http_client or httpx.AsyncClient(timeout=httpx.Timeout(self.timeout))
        try:
            error_rate = await self._instant_query(client, err_expr)
            latency_ms = await self._instant_query(client, lat_expr)
        except Exception as exc:
            return SLOHealthReading(
                error_rate=1.0,
                latency_p95_ms=float("inf"),
                healthy=False,
                reason=f"slo_query_error: {exc}",
            )
        finally:
            if owns:
                await client.aclose()

        if error_rate > self.max_error_rate:
            return SLOHealthReading(
                error_rate=error_rate,
                latency_p95_ms=latency_ms,
                healthy=False,
                reason=f"error_rate {error_rate:.4f} > {self.max_error_rate:.4f}",
            )
        if latency_ms > self.max_latency_p95_ms:
            return SLOHealthReading(
                error_rate=error_rate,
                latency_p95_ms=latency_ms,
                healthy=False,
                reason=f"latency_p95_ms {latency_ms:.1f} > {self.max_latency_p95_ms:.1f}",
            )
        return SLOHealthReading(error_rate=error_rate, latency_p95_ms=latency_ms, healthy=True)


@dataclass
class StageOutcome:
    stage_percentage: int
    action: str
    slo: dict[str, Any] | None = None
    timestamp: str = field(
        default_factory=lambda: datetime.now(UTC).isoformat().replace("+00:00", "Z")
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage_percentage": self.stage_percentage,
            "action": self.action,
            "slo": self.slo,
            "timestamp": self.timestamp,
        }


@dataclass
class RolloutRunReport:
    flag_key: str
    status: str
    final_percentage: int
    rolled_back: bool
    reason: str
    dry_run: bool
    stages: list[StageOutcome] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "flag_key": self.flag_key,
            "status": self.status,
            "final_percentage": self.final_percentage,
            "rolled_back": self.rolled_back,
            "reason": self.reason,
            "dry_run": self.dry_run,
            "stages": [s.to_dict() for s in self.stages],
        }


class GradualRolloutRunner:
    """Executes an ordered percentage rollout against the W3-03 Feature Flags API."""

    def __init__(
        self,
        *,
        api_url: str,
        api_key: str,
        slo_checker: SLOHealthChecker | None = None,
        stage_duration_sec: float = 3600.0,
        auto_rollback: bool = True,
        dry_run: bool = False,
        actor: str = "gradual-rollout-bot",
        http_client: httpx.AsyncClient | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.api_url = api_url.rstrip("/")
        self.api_key = api_key
        self.slo_checker = slo_checker
        self.stage_duration_sec = max(0.0, float(stage_duration_sec))
        self.auto_rollback = auto_rollback
        self.dry_run = dry_run
        self.actor = actor
        self._http_client = http_client
        self._sleep = sleep_fn

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "X-Actor": self.actor}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    async def _set_stage(self, client: httpx.AsyncClient, flag_key: str, pct: int) -> None:
        resp = await client.put(
            f"{self.api_url}/api/flags/{flag_key}",
            headers=self._headers(),
            json={
                "enabled": True,
                "rollout_percentage": pct,
                "reason": f"Automated gradual rollout stage {pct}%",
            },
        )
        resp.raise_for_status()

    async def _rollback(self, client: httpx.AsyncClient, flag_key: str, reason: str) -> None:
        resp = await client.post(
            f"{self.api_url}/api/flags/{flag_key}/toggle",
            headers=self._headers(),
            json={"enabled": False, "reason": f"Automated rollback: {reason}"},
        )
        resp.raise_for_status()

    async def run(
        self,
        flag_key: str,
        stages: Sequence[int] = DEFAULT_STAGES,
    ) -> RolloutRunReport:
        ordered = [int(s) for s in stages]
        if not ordered or any(not 0 <= s <= 100 for s in ordered):
            raise ValueError("Rollout stages must be non-empty integers in [0, 100]")
        if ordered != sorted(ordered):
            raise ValueError(f"Rollout stages must be non-decreasing, got {ordered}")

        owns = self._http_client is None
        client = self._http_client or httpx.AsyncClient(timeout=httpx.Timeout(10.0))
        outcomes: list[StageOutcome] = []
        current_pct = ordered[0]
        try:
            for idx, pct in enumerate(ordered):
                if self.dry_run:
                    outcomes.append(StageOutcome(stage_percentage=pct, action="dry_run_planned"))
                    current_pct = pct
                    continue

                await self._set_stage(client, flag_key, pct)
                current_pct = pct

                if self.stage_duration_sec > 0 and idx < len(ordered) - 1:
                    await self._sleep(self.stage_duration_sec)

                if self.slo_checker is not None:
                    reading = await self.slo_checker.check(flag_key, pct)
                    if not reading.healthy:
                        outcomes.append(
                            StageOutcome(
                                stage_percentage=pct,
                                action="slo_breach",
                                slo=reading.to_dict(),
                            )
                        )
                        rolled_back = False
                        if self.auto_rollback:
                            await self._rollback(client, flag_key, reading.reason)
                            rolled_back = True
                        return RolloutRunReport(
                            flag_key=flag_key,
                            status="rolled_back" if rolled_back else "halted",
                            final_percentage=0 if rolled_back else current_pct,
                            rolled_back=rolled_back,
                            reason=reading.reason,
                            dry_run=False,
                            stages=outcomes,
                        )
                    outcomes.append(
                        StageOutcome(
                            stage_percentage=pct,
                            action="applied_verified",
                            slo=reading.to_dict(),
                        )
                    )
                else:
                    outcomes.append(StageOutcome(stage_percentage=pct, action="applied"))

            return RolloutRunReport(
                flag_key=flag_key,
                status="dry_run_complete" if self.dry_run else "completed",
                final_percentage=current_pct,
                rolled_back=False,
                reason="all_stages_passed",
                dry_run=self.dry_run,
                stages=outcomes,
            )
        finally:
            if owns:
                await client.aclose()


def parse_stages(raw: str) -> list[int]:
    """Parse a comma-separated list of rollout stage integers (e.g. ``0,10,50,100``)."""
    parts = [chunk.strip() for chunk in raw.split(",") if chunk.strip()]
    if not parts:
        raise argparse.ArgumentTypeError("At least one rollout stage percentage is required")
    values = [int(p) for p in parts]
    if any(not 0 <= v <= 100 for v in values):
        raise argparse.ArgumentTypeError("Stage percentages must be within 0..100")
    return values


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="SLO-gated gradual feature flag rollout runner.")
    parser.add_argument("--flag-key", required=True, help="Feature flag key to roll out.")
    parser.add_argument(
        "--api-url",
        default=os.getenv("FEATURE_FLAG_API_URL", "http://localhost:8000"),
        help="Base URL of the Feature Flags API.",
    )
    parser.add_argument(
        "--api-key",
        default=os.getenv("FEATURE_FLAG_API_KEY", ""),
        help="Admin bearer/API key (defaults to FEATURE_FLAG_API_KEY).",
    )
    parser.add_argument(
        "--stages",
        type=parse_stages,
        default=list(DEFAULT_STAGES),
        help="Comma-separated percentage schedule (default: 0,10,50,100).",
    )
    parser.add_argument(
        "--stage-duration-sec",
        type=float,
        default=3600.0,
        help="Observation bake time between stages in seconds (default: 3600).",
    )
    parser.add_argument(
        "--prometheus-url",
        default=os.getenv("PROMETHEUS_URL", ""),
        help="Optional Prometheus base URL for SLO gate verification.",
    )
    parser.add_argument(
        "--max-error-rate",
        type=float,
        default=DEFAULT_MAX_ERROR_RATE,
        help="Maximum allowable request error rate in [0, 1] (default: 0.01).",
    )
    parser.add_argument(
        "--max-latency-p95-ms",
        type=float,
        default=DEFAULT_MAX_LATENCY_P95_MS,
        help="Maximum allowable P95 latency in ms (default: 5000).",
    )
    parser.add_argument(
        "--no-auto-rollback",
        action="store_true",
        help="Halt without calling the kill-switch endpoint on SLO breach.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned stage transitions without modifying the flag.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    checker: SLOHealthChecker | None = None
    if args.prometheus_url:
        checker = PrometheusSLOHealthChecker(
            args.prometheus_url,
            max_error_rate=args.max_error_rate,
            max_latency_p95_ms=args.max_latency_p95_ms,
        )
    runner = GradualRolloutRunner(
        api_url=args.api_url,
        api_key=args.api_key,
        slo_checker=checker,
        stage_duration_sec=args.stage_duration_sec,
        auto_rollback=not args.no_auto_rollback,
        dry_run=args.dry_run,
    )
    report = asyncio.run(runner.run(args.flag_key, stages=args.stages))
    print(json.dumps(report.to_dict(), indent=2))
    return 0 if report.status in {"completed", "dry_run_complete"} else 1


if __name__ == "__main__":
    sys.exit(main())
