"use client";

import React from "react";
import { AlertTriangle, Ban, CheckCircle2, DollarSign } from "lucide-react";
import type { SquadBudgetStatus } from "@/lib/api/types";

function formatDisplayPct(pct: number): number {
  return Math.max(0, Math.round(pct * 1000) / 10);
}

export function FinOpsMeter({ budget }: { budget: SquadBudgetStatus }) {
  const monthlyDisplayPct = formatDisplayPct(budget.monthly_utilization_pct);
  const dailyDisplayPct = formatDisplayPct(budget.daily_utilization_pct);
  const monthlyBarWidth = Math.min(100, monthlyDisplayPct);
  const dailyBarWidth = Math.min(100, dailyDisplayPct);
  const softMarkerPct = Math.round(budget.soft_alert_pct * 100);

  const barColor = budget.hard_cap_exceeded
    ? "bg-rose-500"
    : budget.soft_alert_triggered
      ? "bg-amber-400"
      : "bg-emerald-500";

  return (
    <div className="pvs-card p-5 space-y-4" data-testid="finops-meter">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <DollarSign className="h-5 w-5 text-indigo-400" aria-hidden="true" />
          <div>
            <h3 className="text-sm font-semibold text-slate-100">
              Squad Budget: {budget.squad_id}
            </h3>
            <p className="text-xs text-slate-400">
              Effective Monthly Cap: ${budget.effective_monthly_limit_usd.toFixed(2)}
              {budget.active_override_usd > 0 && (
                <span className="ml-1.5 text-indigo-300">
                  (includes +${budget.active_override_usd.toFixed(2)} override)
                </span>
              )}
            </p>
          </div>
        </div>

        {budget.hard_cap_exceeded ? (
          <span
            data-testid="finops-status-pill"
            className="inline-flex items-center gap-1.5 rounded-full border border-rose-500/40 bg-rose-500/20 px-3 py-1 text-xs font-semibold text-rose-200"
          >
            <Ban className="h-3.5 w-3.5" aria-hidden="true" />
            100% Hard Cap Reached (HTTP 402)
          </span>
        ) : budget.soft_alert_triggered ? (
          <span
            data-testid="finops-status-pill"
            className="inline-flex items-center gap-1.5 rounded-full border border-amber-500/40 bg-amber-500/20 px-3 py-1 text-xs font-semibold text-amber-200"
          >
            <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
            {softMarkerPct}% Soft Alert Active
          </span>
        ) : (
          <span
            data-testid="finops-status-pill"
            className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/40 bg-emerald-500/15 px-3 py-1 text-xs font-semibold text-emerald-200"
          >
            <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
            Within Guardrails
          </span>
        )}
      </div>

      {/* Monthly bar */}
      <div className="space-y-1.5">
        <div className="flex justify-between text-xs">
          <span className="text-slate-300">Monthly Spend</span>
          <span className="font-mono text-slate-200">
            ${budget.monthly_spent_usd.toFixed(4)} / $
            {budget.effective_monthly_limit_usd.toFixed(2)} ({monthlyDisplayPct}%)
          </span>
        </div>
        <div
          role="progressbar"
          aria-label={`Monthly budget utilization for ${budget.squad_id}`}
          aria-valuenow={Math.round(monthlyDisplayPct)}
          aria-valuemin={0}
          aria-valuemax={100}
          className="relative h-3 w-full overflow-hidden rounded-full bg-slate-800"
        >
          <div
            className={`h-full transition-all ${barColor}`}
            style={{ width: `${monthlyBarWidth}%` }}
          />
          <div
            title={`Soft Alert threshold (${softMarkerPct}%)`}
            className="absolute top-0 bottom-0 w-0.5 bg-amber-300/80"
            style={{ left: `${softMarkerPct}%` }}
          />
        </div>
      </div>

      {/* Daily bar */}
      <div className="space-y-1.5">
        <div className="flex justify-between text-xs">
          <span className="text-slate-300">Daily Spend</span>
          <span className="font-mono text-slate-200">
            ${budget.daily_spent_usd.toFixed(4)} / $
            {budget.effective_daily_limit_usd.toFixed(2)} ({dailyDisplayPct}%)
          </span>
        </div>
        <div
          role="progressbar"
          aria-label={`Daily budget utilization for ${budget.squad_id}`}
          aria-valuenow={Math.round(dailyDisplayPct)}
          aria-valuemin={0}
          aria-valuemax={100}
          className="relative h-2.5 w-full overflow-hidden rounded-full bg-slate-800"
        >
          <div
            className={`h-full transition-all ${barColor}`}
            style={{ width: `${dailyBarWidth}%` }}
          />
        </div>
      </div>
    </div>
  );
}
