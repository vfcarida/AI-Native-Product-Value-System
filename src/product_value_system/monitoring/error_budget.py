"""
Error budget tracking, policy evaluation, and operational action rules (EVO-014).
"""

import math
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from product_value_system.monitoring.slo import SLO

DEFAULT_ERROR_BUDGET_ACTIONS: dict[float, str] = {
    0.50: "Continue normal operations",
    0.25: "Suspend non-critical changes, focus on reliability",
    0.00: "Freeze all changes except emergency fixes",
}


@dataclass
class ErrorBudgetStatus:
    """Snapshot of an SLO's current compliance and remaining error budget."""

    slo_name: str
    target: float
    actual: float
    error_budget: float
    budget_remaining: float
    is_met: bool
    burn_rate: float
    recommended_action: str
    severity: str  # "ok", "warning", "critical"

    def to_dict(self) -> dict[str, Any]:
        """Serialize error budget status to dictionary."""
        return {
            "slo_name": self.slo_name,
            "target": self.target,
            "actual": round(self.actual, 6),
            "error_budget": self.error_budget,
            "budget_remaining": round(self.budget_remaining, 4),
            "is_met": self.is_met,
            "burn_rate": round(self.burn_rate, 4),
            "recommended_action": self.recommended_action,
            "severity": self.severity,
        }


@dataclass
class ErrorBudgetPolicy:
    """
    Defines automated operational actions triggered as an SLO's error budget
    depletes (e.g., at 50%, 25%, and 0% remaining).
    """

    slo: SLO
    actions: dict[float, str] = field(default_factory=lambda: dict(DEFAULT_ERROR_BUDGET_ACTIONS))

    def get_action(self, budget_remaining: float) -> str:
        """
        Determine the governing policy action for ``budget_remaining`` in ``[0.0, 1.0]``.

        Threshold interpretation:
        - ``budget_remaining <= 0.0`` -> ``actions[0.0]`` (freeze/rollback)
        - ``budget_remaining >= max_threshold`` -> ``actions[max_threshold]`` (normal)
        - Intermediate values map to the active warning band threshold.
        """
        if not self.actions:
            return "Continue normal operations"

        ordered = sorted(self.actions.keys())
        if budget_remaining <= ordered[0]:
            return self.actions[ordered[0]]
        if budget_remaining >= ordered[-1]:
            return self.actions[ordered[-1]]

        # Find the lowest non-zero band threshold >= budget_remaining, falling back
        # to the nearest positive threshold so e.g. 0.20 maps to the 0.25 band
        # rather than 0.00 (exhausted).
        positive = [t for t in ordered if t > 0.0]
        for threshold in positive:
            if budget_remaining <= threshold:
                return self.actions[threshold]
        return self.actions[positive[-1]] if positive else self.actions[ordered[0]]

    def evaluate(
        self,
        actual: float,
        *,
        window_error_rate: float | None = None,
    ) -> ErrorBudgetStatus:
        """Evaluate ``actual`` SLI value against ``self.slo`` and policy thresholds."""
        remaining = self.slo.compute_budget_remaining(actual)
        met = self.slo.is_met(actual)
        error_budget = self.slo.compute_error_budget()

        if window_error_rate is not None:
            burn_rate = self.slo.compute_burn_rate(window_error_rate)
        elif self.slo.sli.higher_is_better:
            burn_rate = self.slo.compute_burn_rate(max(0.0, 1.0 - actual))
        else:
            burn_rate = self.slo.compute_burn_rate(max(0.0, actual - self.slo.target))

        if remaining <= 0.0:
            severity = "critical"
        elif remaining < 0.50:
            severity = "warning"
        else:
            severity = "ok"

        return ErrorBudgetStatus(
            slo_name=self.slo.name,
            target=self.slo.target,
            actual=actual,
            error_budget=error_budget,
            budget_remaining=remaining,
            is_met=met,
            burn_rate=burn_rate,
            recommended_action=self.get_action(remaining),
            severity=severity,
        )


ComparisonOp = Literal["gte", "lte"]
BudgetTier = Literal["ok", "warning", "critical", "exhausted"]


@dataclass(frozen=True, slots=True)
class ErrorBudgetSnapshot:
    """Point-in-time error budget reading emitted by :class:`ErrorBudgetTracker` (W3-01)."""

    slo_id: str
    timestamp: datetime
    target: float
    current_value: float
    comparison: ComparisonOp
    compliant: bool
    budget_total: float
    budget_consumed: float
    budget_remaining: float
    burn_rate: float
    tier: BudgetTier
    freeze_deploys: bool

    def to_dict(self) -> dict[str, Any]:
        """Serialize snapshot cleanly (JSON-safe burn rate even for zero-budget SLOs)."""
        return {
            "slo_id": self.slo_id,
            "timestamp": self.timestamp.isoformat(),
            "target": self.target,
            "current_value": round(self.current_value, 6),
            "comparison": self.comparison,
            "compliant": self.compliant,
            "budget_total": round(self.budget_total, 6),
            "budget_consumed": round(self.budget_consumed, 6),
            "budget_remaining": round(self.budget_remaining, 6),
            "burn_rate": "inf" if math.isinf(self.burn_rate) else round(self.burn_rate, 4),
            "tier": self.tier,
            "freeze_deploys": self.freeze_deploys,
        }


class ErrorBudgetTracker:
    """Google SRE error-budget calculator for ratio, inverted-ratio, and tolerance SLOs.

    Handles:

    - Higher-is-better ratios (``comparison="gte"``, e.g., availability ``>= 0.999``).
    - Lower-is-better ratios (``comparison="lte"``, e.g., hallucination ``<= 0.05``).
    - Tolerance-based latency or average score SLOs (``tolerance > 0``).
    - Zero-budget strict SLOs (e.g., ``target=1.0, total_error_budget=0.0``): any miss
      immediately reports ``remaining=0.0`` and ``burn_rate=math.inf``.
    - Recovering windows (negative consumption clamped cleanly to ``0.0`` burn rate).
    """

    def __init__(
        self,
        *,
        target: float,
        total_error_budget: float | None = None,
        tolerance: float | None = None,
        comparison: ComparisonOp = "gte",
        warning_remaining: float = 0.50,
        critical_remaining: float = 0.10,
        freeze_threshold: float = 0.10,
    ) -> None:
        if comparison not in ("gte", "lte"):
            raise ValueError(f"comparison must be 'gte' or 'lte', got {comparison!r}")
        if total_error_budget is not None and total_error_budget < 0.0:
            raise ValueError("total_error_budget cannot be negative")
        if tolerance is not None and tolerance < 0.0:
            raise ValueError("tolerance cannot be negative")

        self.target = float(target)
        self.comparison: ComparisonOp = comparison
        self.is_tolerance_based = total_error_budget is None and tolerance is not None
        if total_error_budget is not None:
            self.effective_budget = float(total_error_budget)
        elif tolerance is not None:
            self.effective_budget = float(tolerance)
        elif comparison == "gte":
            self.effective_budget = max(0.0, round(1.0 - self.target, 12))
        else:
            self.effective_budget = max(0.0, self.target)

        self.warning_remaining = float(warning_remaining)
        self.critical_remaining = float(critical_remaining)
        self.freeze_threshold = float(freeze_threshold)

    def is_compliant(self, current_value: float) -> bool:
        """Return True if ``current_value`` meets ``target`` under ``comparison``."""
        if not math.isfinite(current_value):
            return False
        return (
            current_value >= self.target
            if self.comparison == "gte"
            else current_value <= self.target
        )

    def calculate_excess(self, current_value: float) -> float:
        """Return non-negative deviation past ``target`` (0.0 when compliant)."""
        if self.comparison == "gte":
            return max(0.0, self.target - current_value)
        return max(0.0, current_value - self.target)

    def calculate_remaining(self, current_value: float) -> float:
        """Return remaining fraction of error budget clamped to ``[0.0, 1.0]``."""
        if not math.isfinite(current_value):
            return 0.0
        excess = self.calculate_excess(current_value)
        if self.effective_budget == 0.0:
            return 1.0 if excess == 0.0 else 0.0
        remaining = (self.effective_budget - excess) / self.effective_budget
        return max(0.0, min(1.0, round(remaining, 10)))

    def instant_burn_rate(self, current_value: float) -> float:
        """Compute instantaneous Google SRE burn-rate multiplier (``1.0x`` = nominal depletion)."""
        if not math.isfinite(current_value):
            return 0.0
        if self.effective_budget == 0.0:
            return 0.0 if self.is_compliant(current_value) else math.inf
        if self.is_tolerance_based:
            return max(0.0, self.calculate_excess(current_value) / self.effective_budget)
        if self.comparison == "gte":
            bad_rate = max(0.0, 1.0 - current_value)
            return bad_rate / self.effective_budget
        return max(0.0, current_value) / self.effective_budget

    def calculate_burn_rate(
        self,
        *,
        consumed_in_window: float,
        window_duration: timedelta,
        total_window: timedelta,
    ) -> float:
        """Compute multi-window burn rate: ``(consumed / window) / (budget / total_window)``."""
        win_sec = window_duration.total_seconds()
        total_sec = total_window.total_seconds()
        if win_sec <= 0.0 or total_sec <= 0.0:
            raise ValueError("window_duration and total_window must be strictly positive")
        if consumed_in_window <= 0.0:
            return 0.0
        if self.effective_budget == 0.0:
            return math.inf
        return (consumed_in_window / win_sec) / (self.effective_budget / total_sec)

    def classify_tier(self, remaining: float) -> BudgetTier:
        """Map ``remaining`` error budget fraction into alert severity tiers."""
        if remaining <= 0.0:
            return "exhausted"
        if remaining <= self.critical_remaining:
            return "critical"
        if remaining <= self.warning_remaining:
            return "warning"
        return "ok"

    def should_freeze_deploys(self, remaining: float) -> bool:
        """Return True when remaining error budget falls below the deployment freeze threshold."""
        return remaining < self.freeze_threshold

    def evaluate(
        self,
        slo_id: str,
        current_value: float,
        *,
        timestamp: datetime | None = None,
    ) -> ErrorBudgetSnapshot:
        """Produce a complete :class:`ErrorBudgetSnapshot` for ``current_value``."""
        ts = timestamp or datetime.now(UTC)
        compliant = self.is_compliant(current_value)
        consumed = self.calculate_excess(current_value)
        remaining = self.calculate_remaining(current_value)
        burn = self.instant_burn_rate(current_value)
        return ErrorBudgetSnapshot(
            slo_id=slo_id,
            timestamp=ts,
            target=self.target,
            current_value=current_value,
            comparison=self.comparison,
            compliant=compliant,
            budget_total=self.effective_budget,
            budget_consumed=consumed,
            budget_remaining=remaining,
            burn_rate=burn,
            tier=self.classify_tier(remaining),
            freeze_deploys=self.should_freeze_deploys(remaining),
        )
