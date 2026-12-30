"""Gate 1 — Pre-PR Reachability Triage Funnel & Campaign Throttler (Wave 26A).

Filters 70-95% of scanner noise *before* opening Pull Requests by combining static
reachability, runtime eBPF load state, EPSS, CISA KEV, and internet exposure:
- Routes unreachable, non-exposed, non-KEV, low-EPSS findings to auditable ``Tier 0``
  deferrals (zero PRs opened) with automated re-evaluation triggers.
- Protects ``unanalyzed`` findings (COBOL, dynamic reflection, runtime class loading)
  from being misclassified as safe by routing them to a dedicated inspection queue.
- Throttles campaign PR creation to real engineering review capacity (Google/CSA rule).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

ReachabilityState = Literal["reachable", "unreachable", "unanalyzed"]
IntakeDisposition = Literal[
    "tier0_deferred",
    "dedicated_unanalyzed_queue",
    "throttled_queued",
    "admitted_for_pov",
]

_DEFAULT_REEVAL_TRIGGERS: tuple[str, ...] = (
    "cve_enters_cisa_kev",
    "new_static_call_edge",
    "runtime_ebpf_module_loaded",
    "epss_exceeds_threshold",
)


def _now_utc_iso() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True)
class FindingIntakeRecord:
    """Raw vulnerability or remediation finding entering Gate 1 pre-PR triage."""

    finding_id: str
    scanner: str
    repo: str
    team: str
    campaign_id: str
    campaign_owner: str
    severity: str  # critical | high | medium | low
    cwe_id: str = ""
    cve_id: str = ""
    epss_score: float = 0.0
    in_cisa_kev: bool = False
    internet_exposed: bool = False
    static_reachable: bool = False
    runtime_ebpf_loaded: bool = False
    reachability_state: ReachabilityState = "reachable"
    service_tier: str = "tier-2"
    language: str = "python"
    affected_path: str = ""
    summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize intake record to a JSON-safe dictionary."""
        return {
            "finding_id": self.finding_id,
            "scanner": self.scanner,
            "repo": self.repo,
            "team": self.team,
            "campaign_id": self.campaign_id,
            "campaign_owner": self.campaign_owner,
            "severity": self.severity.lower(),
            "cwe_id": self.cwe_id,
            "cve_id": self.cve_id,
            "epss_score": round(float(self.epss_score), 4),
            "in_cisa_kev": self.in_cisa_kev,
            "internet_exposed": self.internet_exposed,
            "static_reachable": self.static_reachable,
            "runtime_ebpf_loaded": self.runtime_ebpf_loaded,
            "reachability_state": self.reachability_state,
            "service_tier": self.service_tier,
            "language": self.language,
            "affected_path": self.affected_path,
            "summary": self.summary,
        }


@dataclass(frozen=True)
class IntakeTriageDecision:
    """Deterministic Gate 1 disposition emitted for a single finding."""

    finding_id: str
    repo: str
    team: str
    campaign_id: str
    campaign_owner: str
    disposition: IntakeDisposition
    opens_pr_candidate: bool
    requires_runtime_shield: bool
    sla_hours: int | None
    reasons: tuple[str, ...]
    re_evaluate_triggers: tuple[str, ...] = ()
    evaluated_at: str = field(default_factory=_now_utc_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize triage decision to a JSON-safe dictionary."""
        return {
            "finding_id": self.finding_id,
            "repo": self.repo,
            "team": self.team,
            "campaign_id": self.campaign_id,
            "campaign_owner": self.campaign_owner,
            "disposition": self.disposition,
            "opens_pr_candidate": self.opens_pr_candidate,
            "requires_runtime_shield": self.requires_runtime_shield,
            "sla_hours": self.sla_hours,
            "reasons": list(self.reasons),
            "re_evaluate_triggers": list(self.re_evaluate_triggers),
            "evaluated_at": self.evaluated_at,
        }


@dataclass(frozen=True)
class FunnelBatchSummary:
    """Aggregated Gate 1 funnel metrics across a remediation campaign batch."""

    total_findings: int
    tier0_deferred_count: int
    unanalyzed_count: int
    throttled_count: int
    admitted_count: int
    runtime_shields_required: int
    noise_reduction_pct: float
    decisions: tuple[IntakeTriageDecision, ...]

    def to_dict(self) -> dict[str, Any]:
        """Serialize batch funnel metrics to a JSON-safe dictionary."""
        return {
            "total_findings": self.total_findings,
            "tier0_deferred_count": self.tier0_deferred_count,
            "unanalyzed_count": self.unanalyzed_count,
            "throttled_count": self.throttled_count,
            "admitted_count": self.admitted_count,
            "runtime_shields_required": self.runtime_shields_required,
            "noise_reduction_pct": round(self.noise_reduction_pct, 2),
            "decisions": [d.to_dict() for d in self.decisions],
        }


class CampaignThrottler:
    """Caps concurrent remediation PR volume to team review capacity."""

    def __init__(
        self,
        *,
        max_open_prs_per_team: int = 5,
        max_weekly_campaign_prs: int = 20,
    ) -> None:
        self.max_open_prs_per_team = max(1, int(max_open_prs_per_team))
        self.max_weekly_campaign_prs = max(1, int(max_weekly_campaign_prs))
        self._team_open: dict[str, int] = defaultdict(int)
        self._campaign_weekly: dict[str, int] = defaultdict(int)

    def can_admit(self, team: str, campaign_id: str) -> tuple[bool, str]:
        """Return ``(allowed, reason)`` against per-team and weekly campaign caps."""
        if self._team_open[team] >= self.max_open_prs_per_team:
            return (
                False,
                f"Team '{team}' reached concurrent open PR cap ({self.max_open_prs_per_team})",
            )
        if self._campaign_weekly[campaign_id] >= self.max_weekly_campaign_prs:
            return (
                False,
                f"Campaign '{campaign_id}' reached weekly PR throttle "
                f"({self.max_weekly_campaign_prs})",
            )
        return True, "Within review capacity budget"

    def record_admission(self, team: str, campaign_id: str) -> None:
        """Increment admitted counts for ``team`` and ``campaign_id``."""
        self._team_open[team] += 1
        self._campaign_weekly[campaign_id] += 1

    def release_team_slot(self, team: str) -> None:
        """Decrement active open PR count once a team merges or closes a PR."""
        if self._team_open[team] > 0:
            self._team_open[team] -= 1

    def snapshot(self) -> dict[str, Any]:
        """Return current throttle utilization metrics."""
        return {
            "max_open_prs_per_team": self.max_open_prs_per_team,
            "max_weekly_campaign_prs": self.max_weekly_campaign_prs,
            "team_open_prs": dict(self._team_open),
            "campaign_weekly_prs": dict(self._campaign_weekly),
        }


class PrePRReachabilityFunnel:
    """Deterministic Gate 1 engine filtering unreachable noise before Git PR creation."""

    def __init__(
        self,
        *,
        epss_defer_threshold: float = 0.10,
        throttler: CampaignThrottler | None = None,
    ) -> None:
        self.epss_defer_threshold = max(0.0, min(1.0, float(epss_defer_threshold)))
        self.throttler = throttler or CampaignThrottler()

    @staticmethod
    def _needs_runtime_shield(finding: FindingIntakeRecord) -> bool:
        sev = finding.severity.strip().lower()
        if finding.in_cisa_kev and (finding.static_reachable or finding.runtime_ebpf_loaded):
            return True
        return finding.internet_exposed and sev in {"critical", "high"}

    @staticmethod
    def _compute_sla_hours(finding: FindingIntakeRecord) -> int:
        sev = finding.severity.strip().lower()
        if finding.in_cisa_kev and finding.internet_exposed:
            return 24
        if finding.in_cisa_kev or sev == "critical":
            return 120
        if sev == "high":
            return 168
        return 720

    def _is_tier0_deferrable(self, finding: FindingIntakeRecord) -> bool:
        return (
            finding.reachability_state == "unreachable"
            and not finding.static_reachable
            and not finding.runtime_ebpf_loaded
            and not finding.in_cisa_kev
            and not finding.internet_exposed
            and finding.epss_score < self.epss_defer_threshold
        )

    def evaluate_finding(self, finding: FindingIntakeRecord) -> IntakeTriageDecision:
        """Evaluate a single raw finding and assign its Gate 1 disposition."""
        shield = self._needs_runtime_shield(finding)
        if finding.reachability_state == "unanalyzed":
            return IntakeTriageDecision(
                finding_id=finding.finding_id,
                repo=finding.repo,
                team=finding.team,
                campaign_id=finding.campaign_id,
                campaign_owner=finding.campaign_owner,
                disposition="dedicated_unanalyzed_queue",
                opens_pr_candidate=False,
                requires_runtime_shield=shield,
                sla_hours=self._compute_sla_hours(finding),
                reasons=(
                    "Reachability state is 'unanalyzed' (e.g. legacy COBOL/reflection); "
                    "segregated from auto-deferral and queued for dedicated inspection.",
                ),
                re_evaluate_triggers=("manual_reachability_audit", "characterization_complete"),
            )

        if self._is_tier0_deferrable(finding):
            return IntakeTriageDecision(
                finding_id=finding.finding_id,
                repo=finding.repo,
                team=finding.team,
                campaign_id=finding.campaign_id,
                campaign_owner=finding.campaign_owner,
                disposition="tier0_deferred",
                opens_pr_candidate=False,
                requires_runtime_shield=False,
                sla_hours=None,
                reasons=(
                    "Not reachable statically or in runtime eBPF, not internet-exposed, "
                    f"not in CISA KEV, and EPSS ({finding.epss_score:.3f}) < "
                    f"{self.epss_defer_threshold:.2f}; deferred without opening a PR.",
                ),
                re_evaluate_triggers=_DEFAULT_REEVAL_TRIGGERS,
            )

        admitted, throttle_reason = self.throttler.can_admit(finding.team, finding.campaign_id)
        sla_hours = self._compute_sla_hours(finding)
        if not admitted:
            return IntakeTriageDecision(
                finding_id=finding.finding_id,
                repo=finding.repo,
                team=finding.team,
                campaign_id=finding.campaign_id,
                campaign_owner=finding.campaign_owner,
                disposition="throttled_queued",
                opens_pr_candidate=False,
                requires_runtime_shield=shield,
                sla_hours=sla_hours,
                reasons=(throttle_reason,),
                re_evaluate_triggers=("team_review_slot_released",),
            )

        self.throttler.record_admission(finding.team, finding.campaign_id)
        reasons = ["Reachable or high-risk finding admitted for Gate 2 PoV verification."]
        if shield:
            reasons.append("Immediate runtime containment shield required before patch rollout.")
        return IntakeTriageDecision(
            finding_id=finding.finding_id,
            repo=finding.repo,
            team=finding.team,
            campaign_id=finding.campaign_id,
            campaign_owner=finding.campaign_owner,
            disposition="admitted_for_pov",
            opens_pr_candidate=True,
            requires_runtime_shield=shield,
            sla_hours=sla_hours,
            reasons=tuple(reasons),
        )

    def triage_batch(self, findings: Sequence[FindingIntakeRecord]) -> FunnelBatchSummary:
        """Triage a prioritized batch (KEV/exposed/highest EPSS first) through Gate 1."""
        prioritized = sorted(
            findings,
            key=lambda f: (
                not f.in_cisa_kev,
                not f.internet_exposed,
                -float(f.epss_score),
                f.finding_id,
            ),
        )
        decisions = tuple(self.evaluate_finding(f) for f in prioritized)
        total = len(decisions)
        tier0 = sum(1 for d in decisions if d.disposition == "tier0_deferred")
        unanalyzed = sum(1 for d in decisions if d.disposition == "dedicated_unanalyzed_queue")
        throttled = sum(1 for d in decisions if d.disposition == "throttled_queued")
        admitted = sum(1 for d in decisions if d.disposition == "admitted_for_pov")
        shields = sum(1 for d in decisions if d.requires_runtime_shield)
        reduction = ((total - admitted) / total * 100.0) if total else 0.0
        return FunnelBatchSummary(
            total_findings=total,
            tier0_deferred_count=tier0,
            unanalyzed_count=unanalyzed,
            throttled_count=throttled,
            admitted_count=admitted,
            runtime_shields_required=shields,
            noise_reduction_pct=reduction,
            decisions=decisions,
        )


__all__ = [
    "CampaignThrottler",
    "FindingIntakeRecord",
    "FunnelBatchSummary",
    "IntakeDisposition",
    "IntakeTriageDecision",
    "PrePRReachabilityFunnel",
    "ReachabilityState",
]
