"use client";

import React, { useState } from "react";
import Link from "next/link";
import { Activity, AlertTriangle, ArrowUpRight, Layers, Scale } from "lucide-react";
import type { RepoTrustRecord, RolloutWaveRecord } from "@/lib/api/types";

interface Props {
  trustRepos: RepoTrustRecord[];
  waves: RolloutWaveRecord[];
  onEvaluateTrustTransition: (
    repo: string,
    metrics: RepoTrustRecord["metrics"],
    simulateIncident: boolean
  ) => Promise<void>;
  onRunWaveACA: (waveId: string, degraded: boolean) => Promise<void>;
  onSyncBlindAudit: () => Promise<{ session_id: string; sampled_pr_count: number }>;
}

const MODE_LABELS: Record<number, string> = {
  0: "Mode 0 · Observe-Only (30d Shadow)",
  1: "Mode 1 · Advisory / Lead-Scout",
  2: "Mode 2 · Guarded Tier-1 Auto-Merge",
  3: "Mode 3 · Fleet Canary Autonomy",
};

export function TrustLadderAndWavesTab({
  trustRepos,
  waves,
  onEvaluateTrustTransition,
  onRunWaveACA,
  onSyncBlindAudit,
}: Props) {
  const [syncMsg, setSyncMsg] = useState<string | null>(null);
  const [busyKey, setBusyKey] = useState<string | null>(null);

  async function handleSyncCalibration() {
    setBusyKey("sync");
    try {
      const res = await onSyncBlindAudit();
      setSyncMsg(
        `Created blind silent-failure audit session ${res.session_id} (${res.sampled_pr_count} PRs) in /calibration.`
      );
    } finally {
      setBusyKey(null);
    }
  }

  return (
    <div className="space-y-6">
      <section className="pvs-card p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-white flex items-center gap-2">
              <Layers className="h-4 w-4 text-emerald-400" aria-hidden="true" />
              Incremental Trust Maturity Ladder (Mode 0 Observe-Only → Mode 3 Fleet Autonomy)
            </h2>
            <p className="text-xs text-slate-400">
              Every repository starts in Mode 0. Promotion requires empirical agreement, Tricorder
              FP &lt;10%, and flakiness &lt;1%; incidents trip the instant Circuit Breaker.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={busyKey === "sync"}
              onClick={() => void handleSyncCalibration()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-violet-600 px-3 py-2 text-xs font-medium text-white hover:bg-violet-500 disabled:opacity-50"
            >
              <Scale className="h-3.5 w-3.5" aria-hidden="true" />
              {busyKey === "sync"
                ? "Sampling..."
                : "Send Weekly Blind Sample to /calibration"}
            </button>
            <Link
              href="/calibration"
              className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800"
            >
              Open /calibration
              <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          </div>
        </div>

        {syncMsg && (
          <div className="rounded-lg border border-violet-500/40 bg-violet-500/15 p-3 text-xs text-violet-200">
            {syncMsg}
          </div>
        )}

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {trustRepos.map((item) => (
            <div
              key={item.repo}
              className="rounded-lg border border-slate-800 bg-slate-900/60 p-4 space-y-3"
            >
              <div className="flex items-center justify-between">
                <span className="font-mono text-xs font-semibold text-white">{item.repo}</span>
                <span className="rounded bg-slate-800 px-2 py-0.5 text-[11px] font-semibold text-emerald-300">
                  M{item.trust_mode}
                </span>
              </div>
              <div className="text-xs text-sky-300">
                {MODE_LABELS[item.trust_mode] ?? item.trust_mode_label}
              </div>
              <div className="grid grid-cols-2 gap-2 text-[11px] text-slate-400">
                <div>Agreement: {(item.metrics.human_agreement_rate * 100).toFixed(0)}%</div>
                <div>Weighted κ: {item.metrics.weighted_kappa.toFixed(2)}</div>
                <div>Tricorder FP: {(item.metrics.tricorder_effective_fp_rate * 100).toFixed(1)}%</div>
                <div>Reverts/1k: {item.metrics.revert_rate_per_1k.toFixed(1)}</div>
              </div>
              <p className="text-[11px] text-slate-500">{item.last_transition}</p>
              <div className="flex flex-wrap gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => void onEvaluateTrustTransition(item.repo, item.metrics, false)}
                  className="rounded bg-emerald-600/80 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-emerald-500"
                >
                  Evaluate Promotion
                </button>
                <button
                  type="button"
                  onClick={() => void onEvaluateTrustTransition(item.repo, item.metrics, true)}
                  className="inline-flex items-center gap-1 rounded border border-rose-500/40 bg-rose-500/15 px-2.5 py-1 text-[11px] font-medium text-rose-200 hover:bg-rose-500/25"
                >
                  <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                  Trip Circuit Breaker
                </button>
              </div>
            </div>
          ))}
        </div>
      </section>

      <section className="pvs-card p-5 space-y-4">
        <div>
          <h2 className="text-base font-semibold text-white flex items-center gap-2">
            <Activity className="h-4 w-4 text-sky-400" aria-hidden="true" />
            Gate 6 Fleet Canary Waves & Statistical ACA (Mann-Whitney U + Welch&apos;s t + Cohen&apos;s d)
          </h2>
          <p className="text-xs text-slate-400">
            Validates patches in 1–3 pilot repos for 48–72h before fleet expansion; halts all
            downstream waves on correlated SLO degradation.
          </p>
        </div>

        <div className="space-y-3">
          {waves.map((w) => (
            <div
              key={w.wave_id}
              className="rounded-lg border border-slate-800 bg-slate-900/60 p-4 flex flex-wrap items-center justify-between gap-4"
            >
              <div className="space-y-1">
                <div className="flex items-center gap-2">
                  <span className="text-xs font-semibold text-white">
                    Campaign {w.campaign_id} · Wave {w.wave_index}
                  </span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                      w.status === "promoted"
                        ? "bg-emerald-500/20 text-emerald-300"
                        : w.status === "halted_rollback"
                        ? "bg-rose-500/20 text-rose-300"
                        : "bg-sky-500/20 text-sky-300"
                    }`}
                  >
                    {w.status}
                  </span>
                  <span className="text-[11px] text-slate-400">Bake: {w.bake_window_hours}h</span>
                </div>
                <div className="text-xs text-slate-400">
                  Repos: <span className="font-mono text-slate-200">{w.repos.join(", ")}</span>
                </div>
                {w.aca_report && (
                  <div className="text-[11px] text-slate-300">
                    ACA: <strong>{w.aca_report.verdict.toUpperCase()}</strong> · Latency p=
                    {w.aca_report.latency_p_value.toFixed(4)} (d={w.aca_report.latency_cohens_d}) ·
                    Errors p={w.aca_report.error_p_value.toFixed(4)} (d=
                    {w.aca_report.error_cohens_d})
                  </div>
                )}
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => void onRunWaveACA(w.wave_id, false)}
                  className="rounded-md bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500"
                >
                  Run Healthy ACA
                </button>
                <button
                  type="button"
                  onClick={() => void onRunWaveACA(w.wave_id, true)}
                  className="rounded-md border border-rose-500/40 bg-rose-500/15 px-3 py-1.5 text-xs font-medium text-rose-200 hover:bg-rose-500/25"
                >
                  Simulate Degradation Halt
                </button>
              </div>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
