"""
Feature flag evaluation analytics, variant outcomes, and Prometheus export (W3-03).
"""

from __future__ import annotations

import inspect
import threading
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from product_value_system.feature_flags.evaluator import ClientFlagEvaluation, FlagContext

OutcomeCallback = Callable[[str, str, str, str, float, dict[str, Any]], None]
FlushCallback = Callable[[list[dict[str, Any]]], Awaitable[None] | None]


def _escape_prom_label(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _p95(values: SequenceFloat) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(len(ordered) * 0.95)))
    return round(ordered[idx], 4)


SequenceFloat = list[float]


@dataclass
class _VariantOutcomeStats:
    total: int = 0
    successes: int = 0
    latencies_ms: deque[float] = field(default_factory=lambda: deque(maxlen=5_000))
    satisfaction_scores: deque[float] = field(default_factory=lambda: deque(maxlen=5_000))

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``_VariantOutcomeStats`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        lats = list(self.latencies_ms)
        sats = list(self.satisfaction_scores)
        return {
            "total": self.total,
            "success_rate": round(self.successes / self.total, 6) if self.total else 0.0,
            "avg_latency_ms": round(sum(lats) / len(lats), 4) if lats else 0.0,
            "p95_latency_ms": _p95(lats),
            "avg_satisfaction": round(sum(sats) / len(sats), 4) if sats else None,
        }


class FlagAnalyticsTracker:
    """Thread-safe tracker capturing flag assignments, outcomes, and batch exports."""

    def __init__(
        self,
        *,
        enabled: bool = True,
        batch_size: int = 100,
        max_events: int = 50_000,
        metrics: Any | None = None,
        outcome_callback: OutcomeCallback | None = None,
    ) -> None:
        self.enabled = enabled
        self.batch_size = max(1, int(batch_size))
        self._lock = threading.RLock()
        self._events: deque[dict[str, Any]] = deque(maxlen=max(1, int(max_events)))
        self._pending: deque[dict[str, Any]] = deque(maxlen=max(1, int(max_events)))
        self._counters: dict[tuple[str, str, bool], int] = defaultdict(int)
        self._outcomes: dict[str, dict[str, _VariantOutcomeStats]] = defaultdict(
            lambda: defaultdict(_VariantOutcomeStats)
        )
        self._metrics = metrics
        self._outcome_callback = outcome_callback

    def record_evaluation(
        self,
        evaluation: ClientFlagEvaluation,
        context: FlagContext,
    ) -> None:
        """Record a single feature flag evaluation in memory and pending export queue."""
        if not self.enabled:
            return
        variant_label = evaluation.variant if evaluation.variant is not None else "none"
        ts = evaluation.timestamp.astimezone(UTC)
        event: dict[str, Any] = {
            "flag_key": evaluation.flag_key,
            "user_id": context.user_id,
            "variant": evaluation.variant,
            "enabled": evaluation.enabled,
            "reason": evaluation.reason,
            "timestamp": ts,
        }
        with self._lock:
            self._events.append(event)
            self._pending.append(
                {
                    **event,
                    "timestamp": ts.isoformat().replace("+00:00", "Z"),
                }
            )
            self._counters[(evaluation.flag_key, variant_label, evaluation.enabled)] += 1

        if self._metrics is not None and hasattr(self._metrics, "record_flag_evaluation"):
            self._metrics.record_flag_evaluation(
                flag_key=evaluation.flag_key,
                variant=variant_label,
                enabled=evaluation.enabled,
            )

    def record_outcome(
        self,
        flag_key: str,
        variant: str,
        user_id: str,
        *,
        success: bool = True,
        latency_ms: float | None = None,
        satisfaction: float | None = None,
        outcome_name: str = "request",
        outcome_value: float | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Associate an application or business outcome with a flag variant assignment."""
        if not self.enabled:
            return
        with self._lock:
            bucket = self._outcomes[flag_key][variant]
            bucket.total += 1
            if success:
                bucket.successes += 1
            if latency_ms is not None:
                bucket.latencies_ms.append(float(latency_ms))
            if satisfaction is not None:
                bucket.satisfaction_scores.append(float(satisfaction))

        if self._outcome_callback is not None:
            resolved_value = (
                float(outcome_value) if outcome_value is not None else (1.0 if success else 0.0)
            )
            self._outcome_callback(
                flag_key,
                variant,
                user_id,
                outcome_name,
                resolved_value,
                dict(metadata or {}),
            )

    def get_flag_analytics(
        self,
        flag_key: str,
        *,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
    ) -> dict[str, Any]:
        """Compute total evaluations, enabled rate, variant counts, and outcome stats."""
        with self._lock:
            matched = [
                ev
                for ev in self._events
                if ev["flag_key"] == flag_key
                and (start_date is None or ev["timestamp"] >= start_date)
                and (end_date is None or ev["timestamp"] <= end_date)
            ]
            variant_outcomes = {
                variant: stats.to_dict()
                for variant, stats in self._outcomes.get(flag_key, {}).items()
            }

        total = len(matched)
        enabled_count = sum(1 for ev in matched if ev["enabled"])
        dist: dict[str | None, int] = defaultdict(int)
        for ev in matched:
            dist[ev["variant"]] += 1

        variant_distribution = [
            {"variant": variant, "count": count}
            for variant, count in sorted(dist.items(), key=lambda pair: pair[0] or "")
        ]
        return {
            "flag_key": flag_key,
            "total_evaluations": total,
            "enabled_count": enabled_count,
            "enabled_rate": round(enabled_count / total, 6) if total > 0 else 0.0,
            "variant_distribution": variant_distribution,
            "variant_outcomes": variant_outcomes,
        }

    def pending_count(self) -> int:
        """Return count of buffered evaluation events awaiting batch export."""
        with self._lock:
            return len(self._pending)

    def drain_pending_batch(self, limit: int | None = None) -> list[dict[str, Any]]:
        """Pop up to ``limit`` (default ``self.batch_size``) queued evaluation events."""
        cap = self.batch_size if limit is None else max(0, int(limit))
        batch: list[dict[str, Any]] = []
        with self._lock:
            while self._pending and len(batch) < cap:
                batch.append(self._pending.popleft())
        return batch

    async def flush(self, callback: FlushCallback) -> int:
        """Deliver one buffered batch to ``callback``; re-queues entries on failure."""
        batch = self.drain_pending_batch()
        if not batch:
            return 0
        try:
            result = callback(batch)
            if inspect.isawaitable(result):
                await result
            return len(batch)
        except Exception:
            with self._lock:
                for item in reversed(batch):
                    self._pending.appendleft(item)
            raise

    def render_prometheus_metrics(self) -> str:
        """Render flag evaluation counters and variant outcomes in Prometheus format."""
        with self._lock:
            counters = sorted(self._counters.items())
            outcomes_snapshot = {
                fk: {vk: st.to_dict() for vk, st in variants.items()}
                for fk, variants in sorted(self._outcomes.items())
            }

        lines = [
            "# HELP pvs_feature_flag_evaluations_total Total feature flag evaluations",
            "# TYPE pvs_feature_flag_evaluations_total counter",
        ]
        for (flag_key, variant, enabled), count in counters:
            fk = _escape_prom_label(flag_key)
            vk = _escape_prom_label(variant)
            en = "true" if enabled else "false"
            lines.append(
                f'pvs_feature_flag_evaluations_total{{flag_key="{fk}",'
                f'variant="{vk}",enabled="{en}"}} {count}'
            )

        if outcomes_snapshot:
            lines.extend(
                [
                    "# HELP pvs_feature_flag_variant_success_rate Observed variant success ratio",
                    "# TYPE pvs_feature_flag_variant_success_rate gauge",
                    "# HELP pvs_feature_flag_variant_latency_p95_ms Variant P95 latency in ms",
                    "# TYPE pvs_feature_flag_variant_latency_p95_ms gauge",
                ]
            )
            for flag_key, variants in outcomes_snapshot.items():
                fk = _escape_prom_label(flag_key)
                for variant, stats in sorted(variants.items()):
                    vk = _escape_prom_label(variant)
                    lines.append(
                        f'pvs_feature_flag_variant_success_rate{{flag_key="{fk}",'
                        f'variant="{vk}"}} {stats["success_rate"]}'
                    )
                    lines.append(
                        f'pvs_feature_flag_variant_latency_p95_ms{{flag_key="{fk}",'
                        f'variant="{vk}"}} {stats["p95_latency_ms"]}'
                    )
        return "\n".join(lines) + "\n"


__all__ = ["FlagAnalyticsTracker", "FlushCallback", "OutcomeCallback"]
