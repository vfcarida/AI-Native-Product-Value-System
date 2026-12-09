#!/usr/bin/env python3
"""Simulate an SLO breach and emit or preview its AlertManager v2 payload (W3-01)."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from product_value_system.monitoring.alert_manager import (
    SLOAlertManager,
    format_alertmanager_payload,
)
from product_value_system.monitoring.slo_engine import SLODefinition, load_slo_definitions

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO_ROOT / "config" / "slo" / "slo_definitions.yaml"


def compute_simulated_value(slo: SLODefinition, inject_failures: int, total_requests: int) -> float:
    """Derive a deterministic breached SLI reading from injected failure counts."""
    denom = max(1, total_requests)
    ratio = min(1.0, max(0.0, inject_failures / denom))
    if slo.sli_unit == "seconds":
        tolerance = float(slo.error_budget.get("tolerance", slo.target * 0.2))
        return round(slo.target + tolerance * (1.0 + ratio * 2.0), 4)
    if slo.comparison == "lte":
        budget = float(slo.error_budget.get("total", slo.target))
        return round(min(1.0, slo.target + budget + ratio * 0.25), 6)
    return round(max(0.0, 1.0 - max(ratio, 0.05)), 6)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Simulate a W3-01 SLO violation alert.")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--slo-id", default="slo-availability-overall")
    parser.add_argument("--inject-failures", type=int, default=100)
    parser.add_argument("--total-requests", type=int, default=1000)
    parser.add_argument("--alertmanager-url", default="http://localhost:9093")
    parser.add_argument("--dry-run", action="store_true", help="Print payload without HTTP POST")
    args = parser.parse_args(argv)

    definitions, policy = load_slo_definitions(args.config)
    by_id = {d.id: d for d in definitions}
    slo = by_id.get(args.slo_id)
    if slo is None:
        print(
            f"ERROR: Unknown slo-id {args.slo_id!r}. Valid: {', '.join(sorted(by_id))}",
            file=sys.stderr,
        )
        return 1

    sim_val = compute_simulated_value(slo, args.inject_failures, args.total_requests)
    tracker = slo.build_budget_tracker(**policy)
    snap = tracker.evaluate(slo.id, sim_val, timestamp=datetime.now(UTC))
    denom = slo.target if slo.target > 0 else 1.0
    degradation = (
        max(0.0, (slo.target - sim_val) / denom)
        if slo.comparison == "gte"
        else max(0.0, (sim_val - slo.target) / denom)
    )
    payload = format_alertmanager_payload(
        slo_id=slo.id,
        slo_name=slo.name,
        category=slo.category,
        severity=slo.severity,
        current_value=sim_val,
        target_value=slo.target,
        degradation_pct=degradation,
        runbook_url=slo.runbook_url,
        error_budget_remaining=snap.budget_remaining,
        burn_rate=snap.burn_rate,
        starts_at_iso=snap.timestamp.isoformat(),
        extra_labels={"simulated": "true"},
        unit=slo.sli_unit,
    )

    if args.dry_run:
        print(json.dumps(payload, indent=2))
        return 0

    async def _send() -> bool:
        am = SLOAlertManager(args.alertmanager_url, max_retries=2, retry_base_delay=0.2)
        try:
            return await am.send_alert(payload)
        finally:
            await am.aclose()

    delivered = asyncio.run(_send())
    print(
        f"Simulated {slo.id} (value={sim_val}, burn_rate={snap.burn_rate:.2f}x) "
        f"delivered={delivered}"
    )
    return 0 if delivered else 1


if __name__ == "__main__":
    raise SystemExit(main())
