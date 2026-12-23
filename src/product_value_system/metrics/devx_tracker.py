"""
Developer Experience (DevX) metrics tracker emitting Prometheus counters, histograms,
and gauges for SPACE framework & DORA metrics with privacy safeguards (EVO-032).
"""

from __future__ import annotations

import hashlib
import logging
import statistics
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from prometheus_client import REGISTRY, CollectorRegistry, Counter, Gauge, Histogram

from product_value_system.metrics.cycle_time_tracker import CycleTimeTracker, DORAMetrics

logger = logging.getLogger(__name__)

_CYCLE_TIME_BUCKETS = (60.0, 300.0, 900.0, 1800.0, 3600.0, 7200.0, 14400.0, 28800.0)
_PR_REVIEW_BUCKETS = (300.0, 900.0, 1800.0, 3600.0, 14400.0, 43200.0, 86400.0)

# Default process-wide Prometheus metrics (scraped via /metrics)
devx_tasks_started = Counter(
    "devx_tasks_started_total",
    "Total developer / agent tasks started",
    ["stage", "agent"],
)
devx_tasks_completed = Counter(
    "devx_tasks_completed_total",
    "Total developer / agent tasks completed",
    ["stage", "agent", "success"],
)
devx_cycle_time_seconds = Histogram(
    "devx_cycle_time_seconds",
    "Task cycle time in seconds",
    ["stage"],
    buckets=_CYCLE_TIME_BUCKETS,
)
devx_ai_usage = Counter(
    "devx_ai_usage_total",
    "AI assist invocations by agent and acceptance verdict",
    ["agent", "accepted"],
)
devx_satisfaction_score = Gauge(
    "devx_satisfaction_score",
    "Aggregated developer satisfaction survey score (1-5)",
    ["dimension"],
)
devx_space_score = Gauge(
    "devx_space_score",
    "Computed SPACE framework dimension score (0.0-1.0)",
    ["dimension"],
)
devx_pr_review_turnaround_seconds = Histogram(
    "devx_pr_review_turnaround_seconds",
    "PR review turnaround time in seconds",
    buckets=_PR_REVIEW_BUCKETS,
)
devx_deployments_total = Counter(
    "devx_deployments_total",
    "Deployments tracked for DORA deployment frequency and change failure rate",
    ["success"],
)
devx_deployment_rework_rate = Gauge(
    "devx_deployment_rework_rate",
    "DORA 5th metric: fraction of deployments caused by unplanned remediation/rework",
)
devx_ai_code_churn_ratio = Gauge(
    "devx_ai_code_churn_ratio",
    "14-day code rework/churn ratio (reworked lines / added lines)",
    ["assisted"],
)
devx_pr_queue_wait_seconds = Histogram(
    "devx_pr_queue_wait_seconds",
    "Pull request waiting time in review queue before first human review",
    buckets=_PR_REVIEW_BUCKETS,
)
devx_first_pass_acceptance_ratio = Gauge(
    "devx_first_pass_acceptance_ratio",
    "Fraction of pull requests accepted on first pass without rework",
    ["assisted"],
)
devx_dora_ai_capability_score = Gauge(
    "devx_dora_ai_capability_score",
    "DORA AI Capabilities self-assessment score (0.0-1.0) per capability",
    ["capability"],
)

DORA_AI_CAPABILITIES: tuple[str, ...] = (
    "clear_ai_stance",
    "healthy_data_ecosystems",
    "ai_accessible_internal_data",
    "strong_version_control",
    "small_batch_sizes",
    "user_centric_focus",
    "quality_internal_platforms",
)


def load_devx_config(path: Path | str) -> dict[str, Any]:
    """Load the ``devx`` configuration block from ``config/metrics.yaml``."""
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        return {}
    block = raw.get("devx", raw)
    return dict(block) if isinstance(block, dict) else {}


def anonymize_developer(developer_id: str) -> str:
    """Deterministically anonymize a developer identifier (zero PII in metrics)."""
    cleaned = developer_id.strip().lower()
    if not cleaned:
        return "dev_anonymous"
    return f"dev_{hashlib.sha256(cleaned.encode('utf-8')).hexdigest()[:10]}"


@dataclass
class TaskEvent:
    """Lifecycle event for a developer or agent value stream task."""

    task_id: str
    stage: str
    agent: str
    event_type: str  # 'start' or 'complete'
    timestamp: datetime
    success: bool | None = None
    developer_hash: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class AIUsageEvent:
    """Single AI-assist interaction recorded for adoption and acceptance tracking."""

    agent: str
    accepted: bool
    corrected: bool = False
    cost_usd: float = 0.0
    time_saved_seconds: float = 0.0
    developer_hash: str | None = None
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))
    metadata: dict[str, Any] = field(default_factory=dict)


class DevXTracker:
    """
    Collect SPACE + DORA + AI-assist developer experience metrics and emit to Prometheus.

    Pass a custom ``registry=CollectorRegistry()`` in tests for isolated scraping,
    or leave ``registry=None`` to emit into the default global Prometheus ``REGISTRY``.
    """

    def __init__(
        self,
        config: dict[str, Any] | None = None,
        *,
        registry: CollectorRegistry | None = None,
    ) -> None:
        raw = dict(config or {})
        if "devx" in raw and isinstance(raw["devx"], dict):
            raw = dict(raw["devx"])

        self.config: dict[str, Any] = raw
        self.enabled: bool = bool(raw.get("enabled", True))
        self.anonymize: bool = bool(raw.get("anonymize", True))
        self.aggregate_only: bool = bool(raw.get("aggregate_only", True))
        self.dimensions: dict[str, bool] = dict(
            raw.get(
                "dimensions",
                {
                    "satisfaction": True,
                    "performance": True,
                    "activity": True,
                    "communication": True,
                    "efficiency": True,
                },
            )
        )

        ai_cfg = raw.get("ai_assist", {}) if isinstance(raw.get("ai_assist"), dict) else {}
        self.track_ai_usage: bool = bool(ai_cfg.get("track_usage", True))
        self.track_ai_acceptance: bool = bool(ai_cfg.get("track_acceptance", True))
        self.track_ai_corrections: bool = bool(ai_cfg.get("track_corrections", True))

        self.registry: CollectorRegistry = registry or REGISTRY
        if registry is None:
            self.tasks_started = devx_tasks_started
            self.tasks_completed = devx_tasks_completed
            self.cycle_time_seconds = devx_cycle_time_seconds
            self.ai_usage = devx_ai_usage
            self.satisfaction_score = devx_satisfaction_score
            self.space_score = devx_space_score
            self.pr_review_turnaround = devx_pr_review_turnaround_seconds
            self.deployments_total = devx_deployments_total
            self.deployment_rework_rate = devx_deployment_rework_rate
            self.ai_code_churn_ratio = devx_ai_code_churn_ratio
            self.pr_queue_wait_seconds = devx_pr_queue_wait_seconds
            self.first_pass_acceptance_ratio = devx_first_pass_acceptance_ratio
            self.dora_ai_capability_score = devx_dora_ai_capability_score
        else:
            self.tasks_started = Counter(
                "devx_tasks_started_total",
                "Total developer / agent tasks started",
                ["stage", "agent"],
                registry=registry,
            )
            self.tasks_completed = Counter(
                "devx_tasks_completed_total",
                "Total developer / agent tasks completed",
                ["stage", "agent", "success"],
                registry=registry,
            )
            self.cycle_time_seconds = Histogram(
                "devx_cycle_time_seconds",
                "Task cycle time in seconds",
                ["stage"],
                buckets=_CYCLE_TIME_BUCKETS,
                registry=registry,
            )
            self.ai_usage = Counter(
                "devx_ai_usage_total",
                "AI assist invocations by agent and acceptance verdict",
                ["agent", "accepted"],
                registry=registry,
            )
            self.satisfaction_score = Gauge(
                "devx_satisfaction_score",
                "Aggregated developer satisfaction survey score (1-5)",
                ["dimension"],
                registry=registry,
            )
            self.space_score = Gauge(
                "devx_space_score",
                "Computed SPACE framework dimension score (0.0-1.0)",
                ["dimension"],
                registry=registry,
            )
            self.pr_review_turnaround = Histogram(
                "devx_pr_review_turnaround_seconds",
                "PR review turnaround time in seconds",
                buckets=_PR_REVIEW_BUCKETS,
                registry=registry,
            )
            self.deployments_total = Counter(
                "devx_deployments_total",
                "Deployments tracked for DORA deployment frequency and change failure rate",
                ["success"],
                registry=registry,
            )
            self.deployment_rework_rate = Gauge(
                "devx_deployment_rework_rate",
                "DORA 5th metric: fraction of deployments caused by unplanned remediation/rework",
                registry=registry,
            )
            self.ai_code_churn_ratio = Gauge(
                "devx_ai_code_churn_ratio",
                "14-day code rework/churn ratio (reworked lines / added lines)",
                ["assisted"],
                registry=registry,
            )
            self.pr_queue_wait_seconds = Histogram(
                "devx_pr_queue_wait_seconds",
                "Pull request waiting time in review queue before first human review",
                buckets=_PR_REVIEW_BUCKETS,
                registry=registry,
            )
            self.first_pass_acceptance_ratio = Gauge(
                "devx_first_pass_acceptance_ratio",
                "Fraction of pull requests accepted on first pass without rework",
                ["assisted"],
                registry=registry,
            )
            self.dora_ai_capability_score = Gauge(
                "devx_dora_ai_capability_score",
                "DORA AI Capabilities self-assessment score (0.0-1.0) per capability",
                ["capability"],
                registry=registry,
            )

        self.cycle_time_tracker = CycleTimeTracker(raw)
        self.active_tasks: dict[str, TaskEvent] = {}
        self.task_events: list[TaskEvent] = []
        self.ai_events: list[AIUsageEvent] = []
        self.satisfaction_scores: dict[str, list[float]] = {}
        self.pr_review_turnarounds: list[float] = []
        self.pr_queue_waits: list[float] = []
        self._churn_totals: dict[bool, list[tuple[int, int]]] = {True: [], False: []}
        self._first_pass_outcomes: dict[bool, list[bool]] = {True: [], False: []}
        self._opted_out_hashes: set[str] = set()

    @classmethod
    def from_yaml(
        cls,
        path: Path | str,
        *,
        registry: CollectorRegistry | None = None,
    ) -> DevXTracker:
        """Execute from yaml for ``DevXTracker``.

        Args:
            path: Input value for path.
            registry: Input value for registry.

        Returns:
            DevXTracker: Computed result of ``from_yaml``.
        """
        return cls(load_devx_config(path), registry=registry)

    def opt_out(self, developer_id: str) -> None:
        """Disable tracking for a developer who voluntarily opts out."""
        self._opted_out_hashes.add(anonymize_developer(developer_id))

    def opt_in(self, developer_id: str) -> None:
        """Execute opt in for ``DevXTracker``.

        Args:
            developer_id: Input value for developer id.
        """
        self._opted_out_hashes.discard(anonymize_developer(developer_id))

    def _resolve_developer_hash(self, developer_id: str | None) -> tuple[str | None, bool]:
        if developer_id is None:
            return None, False
        dev_hash = anonymize_developer(developer_id)
        if dev_hash in self._opted_out_hashes:
            return dev_hash, True
        return (dev_hash if self.anonymize else developer_id), False

    def start_task(
        self,
        task_id: str,
        stage: str,
        agent: str = "orchestrator",
        metadata: dict[str, Any] | None = None,
        *,
        developer_id: str | None = None,
        timestamp: datetime | None = None,
    ) -> None:
        """Record task start and increment ``devx_tasks_started_total``."""
        if not self.enabled:
            return
        dev_hash, opted_out = self._resolve_developer_hash(developer_id)
        if opted_out:
            return

        ts = timestamp or datetime.now(UTC)
        event = TaskEvent(
            task_id=task_id,
            stage=stage,
            agent=agent,
            event_type="start",
            timestamp=ts,
            developer_hash=dev_hash,
            metadata=dict(metadata or {}),
        )
        self.active_tasks[f"{task_id}:{stage}"] = event
        self.active_tasks[task_id] = event
        self.task_events.append(event)
        self.cycle_time_tracker.start_stage(task_id, stage, agent, timestamp=ts)
        self.tasks_started.labels(stage=stage, agent=agent).inc()
        logger.debug("DevX: Task started - %s (%s, agent=%s)", task_id, stage, agent)

    def complete_task(
        self,
        task_id: str,
        stage: str,
        success: bool = True,
        metadata: dict[str, Any] | None = None,
        *,
        developer_id: str | None = None,
        timestamp: datetime | None = None,
    ) -> float | None:
        """Record task completion, emit cycle time histogram, and return cycle seconds."""
        if not self.enabled:
            return None
        dev_hash, opted_out = self._resolve_developer_hash(developer_id)
        if opted_out:
            return None

        start_event = self.active_tasks.pop(f"{task_id}:{stage}", None)
        if start_event is None:
            start_event = self.active_tasks.pop(task_id, None)
        else:
            if self.active_tasks.get(task_id) is start_event:
                self.active_tasks.pop(task_id, None)

        if start_event is None:
            logger.warning("DevX: Task completion without start - %s (%s)", task_id, stage)
            return None

        end_time = timestamp or datetime.now(UTC)
        timing = self.cycle_time_tracker.complete_stage(
            task_id,
            stage,
            success=success,
            timestamp=end_time,
        )
        cycle_time = (
            timing.duration_seconds
            if timing is not None
            else max(0.0, (end_time - start_event.timestamp).total_seconds())
        )

        complete_event = TaskEvent(
            task_id=task_id,
            stage=stage,
            agent=start_event.agent,
            event_type="complete",
            timestamp=end_time,
            success=success,
            developer_hash=dev_hash or start_event.developer_hash,
            metadata=dict(metadata or {}),
        )
        self.task_events.append(complete_event)
        self.tasks_completed.labels(
            stage=stage,
            agent=start_event.agent,
            success=str(success),
        ).inc()
        self.cycle_time_seconds.labels(stage=stage).observe(cycle_time)
        logger.debug(
            "DevX: Task completed - %s (%s), cycle_time=%.2fs, success=%s",
            task_id,
            stage,
            cycle_time,
            success,
        )
        return cycle_time

    def record_ai_usage(
        self,
        agent: str,
        accepted: bool = True,
        metadata: dict[str, Any] | None = None,
        *,
        corrected: bool = False,
        cost_usd: float = 0.0,
        time_saved_seconds: float = 0.0,
        developer_id: str | None = None,
    ) -> None:
        """Record AI assist invocation, acceptance verdict, and optional correction/cost."""
        if not self.enabled or not self.track_ai_usage:
            return
        dev_hash, opted_out = self._resolve_developer_hash(developer_id)
        if opted_out:
            return

        event = AIUsageEvent(
            agent=agent,
            accepted=accepted,
            corrected=corrected,
            cost_usd=float(cost_usd),
            time_saved_seconds=float(time_saved_seconds),
            developer_hash=dev_hash,
            metadata=dict(metadata or {}),
        )
        self.ai_events.append(event)
        self.ai_usage.labels(agent=agent, accepted=str(accepted)).inc()
        logger.debug("DevX: AI usage - agent=%s accepted=%s", agent, accepted)

    def record_satisfaction(self, dimension: str, score: float) -> None:
        """Record a satisfaction rating (1..5) and update the Prometheus gauge."""
        if not self.enabled or not self.dimensions.get("satisfaction", True):
            return
        clamped = max(1.0, min(5.0, float(score)))
        bucket = self.satisfaction_scores.setdefault(dimension, [])
        bucket.append(clamped)
        self.satisfaction_score.labels(dimension=dimension).set(statistics.mean(bucket))

    def record_pr_review_turnaround(self, turnaround_seconds: float) -> None:
        """Record PR review turnaround latency (Communication dimension)."""
        if not self.enabled or not self.dimensions.get("communication", True):
            return
        val = max(0.0, float(turnaround_seconds))
        self.pr_review_turnarounds.append(val)
        self.pr_review_turnaround.observe(val)

    def record_deployment(
        self,
        *,
        success: bool = True,
        restore_time_seconds: float | None = None,
        timestamp: datetime | None = None,
        is_rework: bool = False,
    ) -> None:
        """Record deployment outcome for DORA frequency, CFR, MTTR, and Rework Rate."""
        if not self.enabled:
            return
        self.cycle_time_tracker.record_deployment(
            success=success,
            restore_time_seconds=restore_time_seconds,
            timestamp=timestamp,
            is_rework=is_rework,
        )
        self.deployments_total.labels(success=str(success)).inc()
        dora = self.cycle_time_tracker.compute_dora_metrics()
        self.deployment_rework_rate.set(round(dora.deployment_rework_rate, 4))

    def record_code_churn(
        self,
        *,
        lines_added: int,
        lines_reworked_within_14d: int,
        ai_assisted: bool = True,
    ) -> float:
        """Record non-punitive aggregate 14-day code rework/churn ratio (EVO-P3-16)."""
        if not self.enabled:
            return 0.0
        added = max(0, int(lines_added))
        reworked = max(0, min(added, int(lines_reworked_within_14d))) if added > 0 else 0
        bucket = self._churn_totals[bool(ai_assisted)]
        bucket.append((added, reworked))
        total_added = sum(a for a, _ in bucket)
        total_reworked = sum(r for _, r in bucket)
        ratio = (total_reworked / total_added) if total_added > 0 else 0.0
        self.ai_code_churn_ratio.labels(assisted=str(bool(ai_assisted))).set(round(ratio, 4))
        return round(ratio, 4)

    def record_pr_queue_wait(self, wait_seconds: float) -> None:
        """Record time a PR waited in queue prior to first human review (EVO-P3-16)."""
        if not self.enabled:
            return
        val = max(0.0, float(wait_seconds))
        self.pr_queue_waits.append(val)
        self.pr_queue_wait_seconds.observe(val)

    def record_pr_first_pass(
        self,
        accepted_first_pass: bool,
        *,
        ai_assisted: bool = True,
    ) -> float:
        """Record whether a PR passed review on first pass without rework (EVO-P3-16)."""
        if not self.enabled:
            return 0.0
        bucket = self._first_pass_outcomes[bool(ai_assisted)]
        bucket.append(bool(accepted_first_pass))
        ratio = sum(1 for ok in bucket if ok) / len(bucket)
        self.first_pass_acceptance_ratio.labels(assisted=str(bool(ai_assisted))).set(
            round(ratio, 4)
        )
        return round(ratio, 4)

    def evaluate_dora_ai_capabilities(
        self,
        *,
        capability_signals: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        """
        Compute automated self-assessment across the 7 DORA AI Capabilities (EVO-P3-16).

        Combines live observed telemetry (first-pass acceptance, rework stability,
        DORA change failure rate) with optional explicit capability signals in [0.0, 1.0].
        """
        signals = dict(capability_signals or {})
        eff = self.get_ai_effectiveness()
        dora = self.get_dora_metrics()

        rework = eff["ai_14d_rework_rate"]
        first_pass = eff["first_pass_acceptance_rate"]
        cfr_health = max(0.0, 1.0 - min(1.0, dora.change_failure_rate))

        defaults: dict[str, float] = {
            "clear_ai_stance": 0.85 if self.aggregate_only and self.anonymize else 0.50,
            "healthy_data_ecosystems": round(max(0.4, 1.0 - rework), 4),
            "ai_accessible_internal_data": round(min(1.0, 0.5 + 0.5 * eff["ai_adoption_rate"]), 4),
            "strong_version_control": round(max(0.5, cfr_health), 4),
            "small_batch_sizes": round(first_pass if first_pass > 0 else 0.65, 4),
            "user_centric_focus": round(
                min(1.0, statistics.mean(
                    [s for vals in self.satisfaction_scores.values() for s in vals]
                ) / 5.0)
                if self.satisfaction_scores
                else 0.70,
                4,
            ),
            "quality_internal_platforms": round(
                0.5 * cfr_health + 0.5 * max(0.0, 1.0 - rework),
                4,
            ),
        }

        scores: dict[str, float] = {}
        for cap in DORA_AI_CAPABILITIES:
            raw_val = signals.get(cap, defaults[cap])
            clamped = round(max(0.0, min(1.0, float(raw_val))), 4)
            scores[cap] = clamped
            self.dora_ai_capability_score.labels(capability=cap).set(clamped)

        overall = round(statistics.mean(scores.values()), 4)
        if overall >= 0.85:
            tier = "elite"
        elif overall >= 0.70:
            tier = "advanced"
        elif overall >= 0.50:
            tier = "emerging"
        else:
            tier = "foundational"

        return {
            "capabilities": scores,
            "overall_score": overall,
            "maturity_tier": tier,
            "ai_14d_rework_rate": rework,
            "first_pass_acceptance_rate": first_pass,
            "median_pr_queue_wait_seconds": eff["median_pr_queue_wait_seconds"],
        }

    def _compute_rework_and_queue_stats(self) -> tuple[float, float, float]:
        ai_churn = self._churn_totals[True]
        total_added = sum(a for a, _ in ai_churn)
        total_reworked = sum(r for _, r in ai_churn)
        rework_rate = round(total_reworked / total_added, 4) if total_added > 0 else 0.0
        fp_ai = self._first_pass_outcomes[True]
        first_pass_rate = (
            round(sum(1 for ok in fp_ai if ok) / len(fp_ai), 4) if fp_ai else 0.0
        )
        median_queue_wait = (
            round(float(statistics.median(self.pr_queue_waits)), 2)
            if self.pr_queue_waits
            else 0.0
        )
        return rework_rate, first_pass_rate, median_queue_wait

    def get_ai_effectiveness(self) -> dict[str, float]:
        """Compute aggregate AI assist adoption, acceptance, rework/churn, and PR queue metrics."""
        rework_rate, first_pass_rate, median_queue_wait = self._compute_rework_and_queue_stats()
        total = len(self.ai_events)
        completed_tasks = len(self.cycle_time_tracker.completed_timings)
        if total == 0:
            return {
                "total_ai_invocations": 0.0,
                "acceptance_rate": 0.0,
                "correction_rate": 0.0,
                "ai_adoption_rate": 0.0,
                "avg_cost_per_invocation_usd": 0.0,
                "total_time_saved_seconds": 0.0,
                "ai_14d_rework_rate": rework_rate,
                "first_pass_acceptance_rate": first_pass_rate,
                "median_pr_queue_wait_seconds": median_queue_wait,
            }

        accepted_cnt = sum(1 for e in self.ai_events if e.accepted)
        corrected_cnt = sum(1 for e in self.ai_events if e.corrected)
        avg_cost = statistics.mean(e.cost_usd for e in self.ai_events)
        time_saved = sum(e.time_saved_seconds for e in self.ai_events)
        adoption = min(1.0, total / completed_tasks) if completed_tasks > 0 else 1.0
        return {
            "total_ai_invocations": float(total),
            "acceptance_rate": round(accepted_cnt / total, 4),
            "correction_rate": round(corrected_cnt / total, 4),
            "ai_adoption_rate": round(adoption, 4),
            "avg_cost_per_invocation_usd": round(avg_cost, 6),
            "total_time_saved_seconds": round(time_saved, 2),
            "ai_14d_rework_rate": rework_rate,
            "first_pass_acceptance_rate": first_pass_rate,
            "median_pr_queue_wait_seconds": median_queue_wait,
        }

    def get_dora_metrics(self, *, window_days: float = 7.0) -> DORAMetrics:
        """Retrieve dora metrics for ``DevXTracker``.

        Args:
            window_days: Input value for window days.

        Returns:
            DORAMetrics: Computed result of ``get_dora_metrics``.
        """
        return self.cycle_time_tracker.compute_dora_metrics(window_days=window_days)

    def get_developer_summary(self, developer_id: str) -> dict[str, Any]:
        """Transparency helper: let a developer inspect their own anonymized stats only."""
        dev_hash = anonymize_developer(developer_id)
        own_tasks = [
            e
            for e in self.task_events
            if e.event_type == "complete" and e.developer_hash == dev_hash
        ]
        own_ai = [e for e in self.ai_events if e.developer_hash == dev_hash]
        accepted = sum(1 for e in own_ai if e.accepted)
        return {
            "developer_hash": dev_hash,
            "opted_out": dev_hash in self._opted_out_hashes,
            "tasks_completed": len(own_tasks),
            "ai_invocations": len(own_ai),
            "ai_acceptance_rate": round(accepted / len(own_ai), 4) if own_ai else 0.0,
        }
