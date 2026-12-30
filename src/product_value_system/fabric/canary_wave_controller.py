"""Gate 6 — Fleet Canary Wave Rollout & Pure-Stdlib Statistical ACA (Wave 26D).

Eliminates correlated fleet failures across repositories by:
1. Rolling out security/agentic campaigns in progressive waves (Wave 0 pilot on 1-3
   low-criticality repos for 48-72h before fleet expansion).
2. Evaluating live canary vs. baseline telemetry with pure-stdlib statistical tests
   (preserving Slim ASGI Boot):
   - **Mann-Whitney U test** (non-parametric rank test for non-normal p99 latency)
   - **Welch's t-test** (unequal-variance test for HTTP 5xx / error rates)
   - **Cohen's d** effect size (preventing alerts on negligible practical deltas)
3. Triggering automatic fleet halt, ``ProductionMonitor`` rollback hook, and
   Loop 5 ``RetrospectiveEngine`` rule-graduation seeds on degradation.
"""

from __future__ import annotations

import math
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

CanaryVerdict = Literal["promote", "hold", "rollback"]
WaveStatus = Literal["pending", "baking", "promoted", "halted_rollback"]


def _now_utc_iso() -> str:
    return datetime.now(UTC).isoformat()


def _norm_sf(z: float) -> float:
    """Upper-tail survival function P(Z >= z) of standard normal via math.erfc."""
    return 0.5 * math.erfc(z / math.sqrt(2.0))


def _mean_and_var(values: Sequence[float]) -> tuple[float, float]:
    n = len(values)
    if n == 0:
        return 0.0, 0.0
    mu = sum(values) / n
    if n < 2:
        return mu, 0.0
    var = sum((x - mu) ** 2 for x in values) / (n - 1)
    return mu, var


def mann_whitney_u_greater(
    baseline: Sequence[float],
    canary: Sequence[float],
) -> tuple[float, float]:
    """One-sided Mann-Whitney U test for H1: ``canary`` stochastically greater than ``baseline``.

    Uses exact average-rank tie handling and tie-corrected normal approximation
    (pure Python stdlib). Returns ``(u_canary, p_value)``.
    """
    n1, n2 = len(baseline), len(canary)
    if n1 == 0 or n2 == 0:
        return 0.0, 1.0

    combined: list[tuple[float, int]] = [(float(v), 0) for v in baseline] + [
        (float(v), 1) for v in canary
    ]
    combined.sort(key=lambda item: item[0])

    n_total = n1 + n2
    rank_sum_canary = 0.0
    tie_correction_sum = 0.0
    idx = 0
    while idx < n_total:
        end = idx
        while end + 1 < n_total and combined[end + 1][0] == combined[idx][0]:
            end += 1
        tie_len = end - idx + 1
        if tie_len > 1:
            tie_correction_sum += float(tie_len**3 - tie_len)
        avg_rank = (idx + end) / 2.0 + 1.0
        for pos in range(idx, end + 1):
            if combined[pos][1] == 1:
                rank_sum_canary += avg_rank
        idx = end + 1

    u_canary = rank_sum_canary - (n2 * (n2 + 1)) / 2.0
    mean_u = (n1 * n2) / 2.0
    denom_t = n_total * (n_total - 1)
    tie_term = (tie_correction_sum / denom_t) if denom_t > 0 else 0.0
    var_u = (n1 * n2 / 12.0) * max(0.0, (n_total + 1.0) - tie_term)
    if var_u <= 1e-12:
        return u_canary, (0.0 if u_canary > mean_u else 1.0)
    z = (u_canary - mean_u - 0.5) / math.sqrt(var_u)
    return u_canary, max(0.0, min(1.0, _norm_sf(z)))


def welch_t_greater(
    baseline: Sequence[float],
    canary: Sequence[float],
) -> tuple[float, float]:
    """One-sided Welch's t-test for H1: ``mean(canary) > mean(baseline)``."""
    n1, n2 = len(baseline), len(canary)
    if n1 < 2 or n2 < 2:
        return 0.0, 1.0
    m1, v1 = _mean_and_var(baseline)
    m2, v2 = _mean_and_var(canary)
    se_sq = (v1 / n1) + (v2 / n2)
    if se_sq <= 1e-15:
        return (10.0, 0.0) if m2 > m1 else (0.0, 1.0)
    t_stat = (m2 - m1) / math.sqrt(se_sq)
    # Conservative Cornish-Fisher adjustment for smaller df -> standard normal tail
    df_num = se_sq**2
    df_den = ((v1 / n1) ** 2 / (n1 - 1)) + ((v2 / n2) ** 2 / (n2 - 1))
    df = max(2.0, df_num / df_den) if df_den > 1e-15 else float(n1 + n2 - 2)
    z_equiv = t_stat * (1.0 - 1.0 / (4.0 * df)) / math.sqrt(1.0 + (t_stat**2) / (2.0 * df))
    return t_stat, max(0.0, min(1.0, _norm_sf(z_equiv)))


def cohens_d(baseline: Sequence[float], canary: Sequence[float]) -> float:
    """Compute standardized effect size ``(mean_canary - mean_baseline) / pooled_sd``."""
    n1, n2 = len(baseline), len(canary)
    if n1 < 2 or n2 < 2:
        return 0.0
    m1, v1 = _mean_and_var(baseline)
    m2, v2 = _mean_and_var(canary)
    pooled_var = (((n1 - 1) * v1) + ((n2 - 1) * v2)) / (n1 + n2 - 2)
    if pooled_var <= 1e-15:
        return 0.0 if abs(m2 - m1) <= 1e-12 else (5.0 if m2 > m1 else -5.0)
    return (m2 - m1) / math.sqrt(pooled_var)


@dataclass(frozen=True)
class CanaryAnalysisReport:
    """Statistical Automated Canary Analysis (ACA) verdict."""

    verdict: CanaryVerdict
    latency_u_stat: float
    latency_p_value: float
    latency_cohens_d: float
    error_t_stat: float
    error_p_value: float
    error_cohens_d: float
    violated_metrics: tuple[str, ...]
    summary: str
    evaluated_at: str = field(default_factory=_now_utc_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize canary analysis report to a JSON-safe dictionary."""
        return {
            "verdict": self.verdict,
            "latency_u_stat": round(self.latency_u_stat, 4),
            "latency_p_value": round(self.latency_p_value, 6),
            "latency_cohens_d": round(self.latency_cohens_d, 4),
            "error_t_stat": round(self.error_t_stat, 4),
            "error_p_value": round(self.error_p_value, 6),
            "error_cohens_d": round(self.error_cohens_d, 4),
            "violated_metrics": list(self.violated_metrics),
            "summary": self.summary,
            "evaluated_at": self.evaluated_at,
        }


class StatisticalCanaryAnalyzer:
    """Evaluates canary vs baseline using Mann-Whitney U, Welch's t, and Cohen's d."""

    def __init__(
        self,
        *,
        alpha: float = 0.05,
        min_effect_size_d: float = 0.5,
        min_samples: int = 8,
    ) -> None:
        self.alpha = float(alpha)
        self.min_effect_size_d = float(min_effect_size_d)
        self.min_samples = max(3, int(min_samples))

    def analyze(
        self,
        *,
        baseline_latency_ms: Sequence[float],
        canary_latency_ms: Sequence[float],
        baseline_error_rates: Sequence[float],
        canary_error_rates: Sequence[float],
    ) -> CanaryAnalysisReport:
        """Compare canary vs baseline latency (Mann-Whitney U) and errors (Welch's t)."""
        if (
            len(baseline_latency_ms) < self.min_samples
            or len(canary_latency_ms) < self.min_samples
            or len(baseline_error_rates) < self.min_samples
            or len(canary_error_rates) < self.min_samples
        ):
            return CanaryAnalysisReport(
                verdict="hold",
                latency_u_stat=0.0,
                latency_p_value=1.0,
                latency_cohens_d=0.0,
                error_t_stat=0.0,
                error_p_value=1.0,
                error_cohens_d=0.0,
                violated_metrics=(),
                summary=f"Insufficient telemetry samples (need >= {self.min_samples} per series)",
            )

        u_stat, lat_p = mann_whitney_u_greater(baseline_latency_ms, canary_latency_ms)
        lat_d = cohens_d(baseline_latency_ms, canary_latency_ms)
        t_stat, err_p = welch_t_greater(baseline_error_rates, canary_error_rates)
        err_d = cohens_d(baseline_error_rates, canary_error_rates)

        violated: list[str] = []
        if lat_p < self.alpha and lat_d >= self.min_effect_size_d:
            violated.append(f"p99_latency_ms (Mann-Whitney p={lat_p:.4f}, d={lat_d:.2f})")
        if err_p < self.alpha and err_d >= self.min_effect_size_d:
            violated.append(f"error_rate (Welch p={err_p:.4f}, d={err_d:.2f})")

        if violated:
            return CanaryAnalysisReport(
                verdict="rollback",
                latency_u_stat=u_stat,
                latency_p_value=lat_p,
                latency_cohens_d=lat_d,
                error_t_stat=t_stat,
                error_p_value=err_p,
                error_cohens_d=err_d,
                violated_metrics=tuple(violated),
                summary="Canary degraded SLO vs baseline: " + "; ".join(violated),
            )
        return CanaryAnalysisReport(
            verdict="promote",
            latency_u_stat=u_stat,
            latency_p_value=lat_p,
            latency_cohens_d=lat_d,
            error_t_stat=t_stat,
            error_p_value=err_p,
            error_cohens_d=err_d,
            violated_metrics=(),
            summary="Canary statistically indistinguishable from or better than baseline",
        )


@dataclass
class RolloutWaveRecord:
    """One wave in a multi-repository remediation rollout campaign."""

    wave_id: str
    campaign_id: str
    wave_index: int
    repos: tuple[str, ...]
    bake_window_hours: int
    status: WaveStatus = "pending"
    aca_report: CanaryAnalysisReport | None = None
    fleet_halted: bool = False
    retrospective_rule_seed: dict[str, Any] | None = None
    updated_at: str = field(default_factory=_now_utc_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize rollout wave record to a JSON-safe dictionary."""
        return {
            "wave_id": self.wave_id,
            "campaign_id": self.campaign_id,
            "wave_index": self.wave_index,
            "repos": list(self.repos),
            "bake_window_hours": self.bake_window_hours,
            "status": self.status,
            "aca_report": self.aca_report.to_dict() if self.aca_report else None,
            "fleet_halted": self.fleet_halted,
            "retrospective_rule_seed": self.retrospective_rule_seed,
            "updated_at": self.updated_at,
        }


class FleetWaveRolloutOrchestrator:
    """Schedules multi-repo canary waves and halts fleet rollout on correlated failures."""

    def __init__(self, *, analyzer: StatisticalCanaryAnalyzer | None = None) -> None:
        self.analyzer = analyzer or StatisticalCanaryAnalyzer()
        self._waves: dict[str, RolloutWaveRecord] = {}

    def plan_campaign_waves(
        self,
        *,
        campaign_id: str,
        repos: Sequence[str],
        pilot_size: int = 2,
        wave_size: int = 5,
        pilot_bake_hours: int = 48,
    ) -> list[RolloutWaveRecord]:
        """Partition ``repos`` into Wave 0 pilot (1-3 repos) followed by expansion waves."""
        unique_repos = list(dict.fromkeys(r.strip() for r in repos if r.strip()))
        if not unique_repos:
            return []

        clamped_pilot = max(1, min(3, int(pilot_size)))
        waves: list[RolloutWaveRecord] = []
        pilot_repos = tuple(unique_repos[:clamped_pilot])
        w0 = RolloutWaveRecord(
            wave_id=f"wave_{uuid.uuid4().hex[:8]}",
            campaign_id=campaign_id,
            wave_index=0,
            repos=pilot_repos,
            bake_window_hours=max(24, int(pilot_bake_hours)),
            status="baking",
        )
        self._waves[w0.wave_id] = w0
        waves.append(w0)

        remaining = unique_repos[clamped_pilot:]
        step = max(1, int(wave_size))
        for idx, start in enumerate(range(0, len(remaining), step), start=1):
            chunk = tuple(remaining[start : start + step])
            rec = RolloutWaveRecord(
                wave_id=f"wave_{uuid.uuid4().hex[:8]}",
                campaign_id=campaign_id,
                wave_index=idx,
                repos=chunk,
                bake_window_hours=24,
                status="pending",
            )
            self._waves[rec.wave_id] = rec
            waves.append(rec)
        return waves

    def evaluate_wave(
        self,
        wave_id: str,
        *,
        baseline_latency_ms: Sequence[float],
        canary_latency_ms: Sequence[float],
        baseline_error_rates: Sequence[float],
        canary_error_rates: Sequence[float],
    ) -> RolloutWaveRecord:
        """Run ACA on ``wave_id``, promoting next wave or halting the entire fleet."""
        wave = self._waves.get(wave_id)
        if wave is None:
            raise KeyError(f"Rollout wave not found: {wave_id}")

        report = self.analyzer.analyze(
            baseline_latency_ms=baseline_latency_ms,
            canary_latency_ms=canary_latency_ms,
            baseline_error_rates=baseline_error_rates,
            canary_error_rates=canary_error_rates,
        )
        wave.aca_report = report
        wave.updated_at = _now_utc_iso()

        if report.verdict == "rollback":
            wave.status = "halted_rollback"
            wave.fleet_halted = True
            wave.retrospective_rule_seed = {
                "source_category": "canary_wave_rollback",
                "campaign_id": wave.campaign_id,
                "wave_index": wave.wave_index,
                "affected_repos": list(wave.repos),
                "violated_metrics": list(report.violated_metrics),
                "proposed_target": "AGENTS.md + Gate 3 deterministic linter",
            }
            for peer in self._waves.values():
                if peer.campaign_id == wave.campaign_id and peer.wave_index > wave.wave_index:
                    peer.status = "halted_rollback"
                    peer.fleet_halted = True
                    peer.updated_at = wave.updated_at
        elif report.verdict == "promote":
            wave.status = "promoted"
            for peer in self._waves.values():
                if peer.campaign_id == wave.campaign_id and peer.wave_index == wave.wave_index + 1:
                    peer.status = "baking"
                    peer.updated_at = wave.updated_at
        return wave

    def list_waves(self, campaign_id: str | None = None) -> list[RolloutWaveRecord]:
        """Return waves sorted by campaign and index."""
        items = list(self._waves.values())
        if campaign_id is not None:
            items = [w for w in items if w.campaign_id == campaign_id]
        items.sort(key=lambda w: (w.campaign_id, w.wave_index))
        return items


__all__ = [
    "CanaryAnalysisReport",
    "CanaryVerdict",
    "FleetWaveRolloutOrchestrator",
    "RolloutWaveRecord",
    "StatisticalCanaryAnalyzer",
    "WaveStatus",
    "cohens_d",
    "mann_whitney_u_greater",
    "welch_t_greater",
]
