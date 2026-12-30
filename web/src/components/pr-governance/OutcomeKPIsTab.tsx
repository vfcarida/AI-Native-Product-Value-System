"use client";

import React from "react";
import { CheckCircle2, ShieldCheck, TrendingDown } from "lucide-react";
import type { PRGovernanceOutcomeKPIs } from "@/lib/api/types";

interface Props {
  kpis: PRGovernanceOutcomeKPIs;
}

export function OutcomeKPIsTab({ kpis }: Props) {
  const cards = [
    {
      vanityReplaced: "Replaces: Total PRs opened by Mythos",
      title: "1. Reachable Exposure Containment & Noise Cut",
      value: `${kpis.noise_reduction_pct.toFixed(1)}% cut`,
      sub: `${kpis.active_runtime_shields} active eBPF/WAF shield(s) · Median TTC ${
        kpis.median_time_to_contain_minutes !== null
          ? `${kpis.median_time_to_contain_minutes} min`
          : "N/A"
      }`,
      target: "Target: Containment in min/hrs; KEV fix <5–7d (<24h exposed)",
      healthy: true,
    },
    {
      vanityReplaced: "Replaces: Scanner alerts closed on rescan",
      title: "2. PoV-Validated Fix Rate (Tier 2/3)",
      value: `${kpis.pov_validated_rate_tier23_pct.toFixed(1)}%`,
      sub: "Eliminates 'clean rescan' silent-failure illusion (24.8% CSA baseline)",
      target: "Target: 100% PoV 3-Gate validation on Tier 2/3 security PRs",
      healthy: kpis.pov_validated_rate_tier23_pct >= 99.0,
    },
    {
      vanityReplaced: "Replaces: % of PRs auto-approved",
      title: "3. Post-Merge Revert Rate / 1,000 AI PRs",
      value: `${kpis.mean_revert_rate_per_1k_prs.toFixed(2)} / 1k`,
      sub: "Anthropic benchmark trajectory: 4.9 → 1.6 per 1,000 merged changes",
      target: "Target: <= 2.0 / 1k PRs (Circuit Breaker trips > 3.0 / 1k)",
      healthy: kpis.mean_revert_rate_per_1k_prs <= 2.0,
    },
    {
      vanityReplaced: "Replaces: Raw line coverage %",
      title: "4. Suite Flakiness & Non-Shadow Hygiene",
      value: `${(kpis.mean_flaky_test_rate * 100).toFixed(2)}%`,
      sub: "Google benchmark ~0.15%; prevents agent CI thrashing on infra flakes",
      target: "Target: < 0.5% warn · >= 1.0% blocks autonomy promotion",
      healthy: kpis.mean_flaky_test_rate < 0.005,
    },
    {
      vanityReplaced: "Replaces: Total AI review comments posted",
      title: "5. Google Tricorder Effective FP Rate",
      value: `${(kpis.tricorder_effective_fp_rate * 100).toFixed(1)}%`,
      sub: "Tracks (downvoted + ignored) / total across multi-model review rules",
      target: "Target: < 10.0% (rules exceeding 10% auto-disable)",
      healthy: kpis.tricorder_effective_fp_rate < 0.1,
    },
    {
      vanityReplaced: "Replaces: Count of merged patches",
      title: "6. Blind Human Audit Sample Accuracy",
      value: `${kpis.blind_audit_accuracy_pct.toFixed(1)}%`,
      sub: "Stratified weekly sample audited blind in Wave 25 /calibration",
      target: "Target: >= 98.0% (>= 95% required for Mode 2 Tier-1 auto-merge)",
      healthy: kpis.blind_audit_accuracy_pct >= 95.0,
    },
  ];

  return (
    <div className="space-y-4">
      <div className="pvs-card p-4 flex items-center gap-3 text-xs text-slate-300">
        <TrendingDown className="h-4 w-4 text-emerald-400 shrink-0" aria-hidden="true" />
        <span>
          Executive Governance Dashboard: replaces destructive PR-volume vanity metrics with
          outcome-oriented risk reduction, behavioral parity, and regulatory auditability KPIs.
        </span>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {cards.map((card) => (
          <div key={card.title} className="pvs-card p-5 space-y-2">
            <div className="text-[11px] uppercase tracking-wide text-slate-500">
              {card.vanityReplaced}
            </div>
            <h3 className="text-sm font-semibold text-white flex items-center justify-between gap-2">
              <span>{card.title}</span>
              {card.healthy ? (
                <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0" aria-hidden="true" />
              ) : (
                <ShieldCheck className="h-4 w-4 text-amber-400 shrink-0" aria-hidden="true" />
              )}
            </h3>
            <div className="text-2xl font-bold text-emerald-300">{card.value}</div>
            <p className="text-xs text-slate-300">{card.sub}</p>
            <p className="text-[11px] text-slate-500 border-t border-slate-800 pt-2">
              {card.target}
            </p>
          </div>
        ))}
      </div>
    </div>
  );
}
