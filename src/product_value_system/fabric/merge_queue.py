"""Loop 5 — Merge Queue Traffic Rules & Verified-Main Controller (W10-06 / Uber Slide 22).

Prevents merge queue congestion and broken ``main`` branches at high AI-driven PR
throughput by:
1. Classifying PR size/blast radius and deferring ``MASSIVE`` PRs during peak UTC hours.
2. Enforcing commit-SHA-bound Green Lane validity before queue admission.
3. Running batched verification on ``main`` and promoting only green SHAs to
   ``verified-main`` (invoking Loop 2 :class:`SelfHealingCIController` on batch failures).
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum
from typing import Any

from product_value_system.fabric.green_lane import GreenLaneDecision
from product_value_system.fabric.self_healing_ci import (
    SelfHealingCIController,
    SelfHealingResult,
)

BatchVerifierFn = Callable[[Sequence[str]], Awaitable[tuple[bool, str]]]


class PRSizeClass(str, Enum):
    """PR throughput classification driving merge queue traffic shaping."""

    SMALL = "small"
    MEDIUM = "medium"
    LARGE = "large"
    MASSIVE = "massive"


class QueueAction(str, Enum):
    """Merge queue scheduling and branch promotion actions."""

    ADMIT_IMMEDIATE = "admit_immediate"
    BATCH_VERIFY = "batch_verify"
    DEFER_OFF_PEAK = "defer_off_peak"
    AUTO_FIX_MAIN = "auto_fix_main"
    PROMOTE_VERIFIED_MAIN = "promote_verified_main"
    HOLD_ESCALATE = "hold_escalate"


@dataclass(frozen=True)
class MergeQueueDecision:
    """Scheduling decision emitted when a PR is submitted to the merge queue."""

    pr_number: int
    commit_sha: str
    size_class: PRSizeClass
    action: QueueAction
    reason: str
    batch_id: str = ""
    scheduled_after_utc_hour: int | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize queue decision to a JSON-safe dictionary."""
        return {
            "pr_number": self.pr_number,
            "commit_sha": self.commit_sha,
            "size_class": self.size_class.value,
            "action": self.action.value,
            "reason": self.reason,
            "batch_id": self.batch_id,
            "scheduled_after_utc_hour": self.scheduled_after_utc_hour,
        }


@dataclass(frozen=True)
class VerifiedMainState:
    """Snapshot of ``main`` vs ``verified-main`` branch pointers."""

    main_sha: str
    verified_main_sha: str
    pending_shas: tuple[str, ...] = ()
    last_verified_at: str = ""
    last_action: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize branch pointer state to a JSON-safe dictionary."""
        return {
            "main_sha": self.main_sha,
            "verified_main_sha": self.verified_main_sha,
            "pending_shas": list(self.pending_shas),
            "pending_count": len(self.pending_shas),
            "last_verified_at": self.last_verified_at,
            "last_action": self.last_action,
        }


class MergeQueueTrafficController:
    """Traffic-shaping merge queue with ``main`` -> ``verified-main`` promotion."""

    DEFAULT_PEAK_HOURS_UTC: tuple[int, ...] = (14, 15, 16, 17, 18, 19, 20)

    def __init__(
        self,
        *,
        initial_verified_sha: str = "000000000000",
        peak_hours_utc: Sequence[int] = DEFAULT_PEAK_HOURS_UTC,
        batch_size: int = 4,
        self_healing: SelfHealingCIController | None = None,
    ) -> None:
        self.peak_hours_utc: frozenset[int] = frozenset(int(h) % 24 for h in peak_hours_utc)
        self.batch_size = max(1, int(batch_size))
        self.self_healing = self_healing
        self._main_sha = initial_verified_sha
        self._verified_main_sha = initial_verified_sha
        self._pending_shas: list[str] = []
        self._deferred_prs: list[int] = []
        self._last_verified_at = ""
        self._last_action = ""

    @property
    def state(self) -> VerifiedMainState:
        """Return immutable snapshot of current ``main`` / ``verified-main`` state."""
        return VerifiedMainState(
            main_sha=self._main_sha,
            verified_main_sha=self._verified_main_sha,
            pending_shas=tuple(self._pending_shas),
            last_verified_at=self._last_verified_at,
            last_action=self._last_action,
        )

    @staticmethod
    def classify_pr_size(
        changed_lines: int,
        *,
        blast_radius_tier: str = "low",
    ) -> PRSizeClass:
        """Classify PR by changed-line footprint and Context Graph blast radius tier."""
        tier = blast_radius_tier.strip().lower()
        if changed_lines > 1000 or tier == "critical":
            return PRSizeClass.MASSIVE
        if changed_lines > 400 or tier == "high":
            return PRSizeClass.LARGE
        if changed_lines > 100:
            return PRSizeClass.MEDIUM
        return PRSizeClass.SMALL

    def _next_off_peak_hour(self, current_hour: int) -> int:
        for offset in range(1, 25):
            candidate = (current_hour + offset) % 24
            if candidate not in self.peak_hours_utc:
                return candidate
        return (current_hour + 1) % 24

    def evaluate_submission(
        self,
        *,
        pr_number: int,
        commit_sha: str,
        changed_lines: int,
        blast_radius_tier: str = "low",
        green_lane_decision: GreenLaneDecision | None = None,
        now_utc: datetime | None = None,
    ) -> MergeQueueDecision:
        """Apply traffic shaping and SHA-bound approval checks for a PR submission."""
        size_class = self.classify_pr_size(changed_lines, blast_radius_tier=blast_radius_tier)
        if green_lane_decision is not None and not green_lane_decision.is_valid_for_sha(commit_sha):
            return MergeQueueDecision(
                pr_number=pr_number,
                commit_sha=commit_sha,
                size_class=size_class,
                action=QueueAction.HOLD_ESCALATE,
                reason="Green Lane approval missing or invalidated for current commit SHA",
            )

        ts = now_utc or datetime.now(UTC)
        if size_class == PRSizeClass.MASSIVE and ts.hour in self.peak_hours_utc:
            self._deferred_prs.append(pr_number)
            off_peak = self._next_off_peak_hour(ts.hour)
            return MergeQueueDecision(
                pr_number=pr_number,
                commit_sha=commit_sha,
                size_class=size_class,
                action=QueueAction.DEFER_OFF_PEAK,
                reason=(
                    f"Massive PR ({changed_lines} lines, blast={blast_radius_tier}) "
                    f"deferred during peak UTC hour {ts.hour:02d}:00"
                ),
                scheduled_after_utc_hour=off_peak,
            )

        self._main_sha = commit_sha
        self._pending_shas.append(commit_sha)
        batch_id = f"batch-{uuid.uuid4().hex[:8]}"
        if size_class == PRSizeClass.SMALL and (
            green_lane_decision is not None and green_lane_decision.approved
        ):
            return MergeQueueDecision(
                pr_number=pr_number,
                commit_sha=commit_sha,
                size_class=size_class,
                action=QueueAction.ADMIT_IMMEDIATE,
                reason="Small Green-Lane PR admitted immediately to main verification batch",
                batch_id=batch_id,
            )

        return MergeQueueDecision(
            pr_number=pr_number,
            commit_sha=commit_sha,
            size_class=size_class,
            action=QueueAction.BATCH_VERIFY,
            reason=f"{size_class.value.capitalize()} PR queued for batched main verification",
            batch_id=batch_id,
        )

    async def verify_and_promote_batch(
        self,
        *,
        repo: str,
        batch_verifier: BatchVerifierFn,
        auto_fix: bool = True,
    ) -> tuple[VerifiedMainState, SelfHealingResult | None]:
        """Verify pending ``main`` commits and promote green batches to ``verified-main``."""
        if not self._pending_shas:
            return self.state, None

        batch = tuple(self._pending_shas[: self.batch_size])
        ok, output = await batch_verifier(batch)
        now_iso = datetime.now(UTC).isoformat()

        if ok:
            self._verified_main_sha = batch[-1]
            self._pending_shas = self._pending_shas[len(batch) :]
            self._last_verified_at = now_iso
            self._last_action = QueueAction.PROMOTE_VERIFIED_MAIN.value
            return self.state, None

        heal_result: SelfHealingResult | None = None
        if auto_fix and self.self_healing is not None:
            heal_result = await self.self_healing.heal(
                repo=repo,
                pr_number=0,
                head_sha=batch[-1],
                log_text=output,
                check_name="verified-main-batch",
            )
            if heal_result.healed:
                self._verified_main_sha = batch[-1]
                self._pending_shas = self._pending_shas[len(batch) :]
                self._last_verified_at = now_iso
                self._last_action = QueueAction.AUTO_FIX_MAIN.value
                return self.state, heal_result

        self._last_action = QueueAction.HOLD_ESCALATE.value
        return self.state, heal_result


__all__ = [
    "BatchVerifierFn",
    "MergeQueueDecision",
    "MergeQueueTrafficController",
    "PRSizeClass",
    "QueueAction",
    "VerifiedMainState",
]
