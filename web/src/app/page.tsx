"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import {
  Activity,
  ArrowRight,
  CheckSquare,
  GitBranch,
  PlayCircle,
  RefreshCw,
} from "lucide-react";
import { FinOpsMeter } from "@/components/FinOpsMeter";
import { RunStatusBadge, TierBadge } from "@/components/StatusBadges";
import { pvsApi } from "@/lib/api/client";
import type {
  DevXSummaryResponse,
  DurableRunRecord,
  FinOpsSummaryResponse,
  RepositoryRecord,
} from "@/lib/api/types";

export default function SquadDashboardPage() {
  const [runs, setRuns] = useState<DurableRunRecord[]>([]);
  const [repos, setRepos] = useState<RepositoryRecord[]>([]);
  const [finops, setFinops] = useState<FinOpsSummaryResponse | null>(null);
  const [devx, setDevx] = useState<DevXSummaryResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  async function refresh() {
    setLoading(true);
    setError(null);
    try {
      const [runsRes, reposRes, finopsRes, devxRes] = await Promise.allSettled([
        pvsApi.listRuns({ limit: 20 }),
        pvsApi.listRepositories(),
        pvsApi.getFinOpsSummary(undefined, 10),
        pvsApi.getDevXSummary(),
      ]);

      if (runsRes.status === "fulfilled") setRuns(runsRes.value.runs);
      else setError(runsRes.reason instanceof Error ? runsRes.reason.message : "Failed to load runs");

      if (reposRes.status === "fulfilled") setRepos(reposRes.value.repositories);
      if (finopsRes.status === "fulfilled") setFinops(finopsRes.value);
      if (devxRes.status === "fulfilled") setDevx(devxRes.value);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void refresh();
  }, []);

  const activeRuns = runs.filter(
    (r) => r.status === "running" || r.status === "pending"
  ).length;
  const pendingApprovals = runs.filter(
    (r) => r.status === "waiting_approval"
  ).length;
  const completedRuns = runs.filter((r) => r.status === "completed").length;

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white">
            Squad Engineering Cockpit
          </h1>
          <p className="text-sm text-slate-400">
            Active AI Value Stream runs, Tier-1 HITL gates, FinOps guardrails, and
            aggregate SPACE/DORA telemetry.
          </p>
        </div>
        <div className="flex items-center gap-2.5">
          <button
            type="button"
            onClick={() => void refresh()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
          <Link
            href="/runs/new"
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
          >
            <PlayCircle className="h-4 w-4" />
            Launch Value Stream Run
          </Link>
        </div>
      </header>

      {error && (
        <div className="rounded-lg border border-amber-500/40 bg-amber-500/15 p-4 text-xs text-amber-200">
          <strong>Control Plane connection notice:</strong> {error}. Sign in via
          Enterprise SSO or start a Local Dev Session in the sidebar to connect to{" "}
          <code>PVS_API_BASE_URL</code>.
        </div>
      )}

      {/* KPI Row */}
      <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="pvs-card p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Active Runs</span>
            <Activity className="h-4 w-4 text-indigo-400" />
          </div>
          <div className="mt-2 text-2xl font-bold text-white">{activeRuns}</div>
          <div className="mt-1 text-[11px] text-slate-400">
            {completedRuns} completed in squad history
          </div>
        </div>

        <Link
          href="/approvals"
          className="pvs-card p-4 hover:border-amber-500/50 transition-colors"
        >
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Pending HITL Approvals</span>
            <CheckSquare className="h-4 w-4 text-amber-400" />
          </div>
          <div className="mt-2 text-2xl font-bold text-amber-300">
            {pendingApprovals}
          </div>
          <div className="mt-1 text-[11px] text-slate-400 flex items-center gap-1">
            Review quorum queue <ArrowRight className="h-3 w-3" />
          </div>
        </Link>

        <div className="pvs-card p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Registered Repositories</span>
            <GitBranch className="h-4 w-4 text-emerald-400" />
          </div>
          <div className="mt-2 text-2xl font-bold text-white">{repos.length}</div>
          <div className="mt-1 text-[11px] text-slate-400">
            {repos.filter((r) => r.tier === "tier-1").length} Tier-1 critical services
          </div>
        </div>

        <div className="pvs-card p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Aggregate DevX (Non-Punitive)</span>
            <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] text-emerald-300">
              zero PII
            </span>
          </div>
          <div className="mt-2 text-2xl font-bold text-white">
            {devx?.dora_metrics?.lead_time_hours !== undefined
              ? `${Number(devx.dora_metrics.lead_time_hours).toFixed(1)}h`
              : "—"}
          </div>
          <div className="mt-1 text-[11px] text-slate-400">
            DORA median lead time (team aggregate)
          </div>
        </div>
      </section>

      {/* FinOps live meter */}
      {finops?.budget && <FinOpsMeter budget={finops.budget} />}

      {/* Recent Runs Table */}
      <section className="pvs-card overflow-hidden">
        <div className="flex items-center justify-between px-5 py-4 border-b border-[var(--pvs-border)]">
          <h2 className="text-sm font-semibold text-white">
            Recent Value Stream Runs
          </h2>
          <span className="text-xs text-slate-400">{runs.length} shown</span>
        </div>

        {runs.length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-400">
            No runs found for the active squad.{" "}
            <Link href="/runs/new" className="text-indigo-400 underline">
              Launch your first run
            </Link>
            .
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-900/70 text-slate-400 uppercase tracking-wider text-[11px]">
                <tr>
                  <th className="px-5 py-3">Run / Problem</th>
                  <th className="px-4 py-3">Tier</th>
                  <th className="px-4 py-3">Stage</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Cost</th>
                  <th className="px-5 py-3 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/80">
                {runs.map((run) => (
                  <tr key={run.run_id} className="hover:bg-slate-800/30">
                    <td className="px-5 py-3">
                      <div className="font-medium text-slate-100">
                        {run.problem_payload?.title || run.problem_id}
                      </div>
                      <div className="font-mono text-[11px] text-slate-400">
                        {run.run_id}
                        {run.problem_payload?.jira_issue_key
                          ? ` • ${run.problem_payload.jira_issue_key}`
                          : ""}
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      {run.problem_payload?.repository_policy?.tier ? (
                        <TierBadge
                          tier={run.problem_payload.repository_policy.tier}
                        />
                      ) : (
                        <span className="text-slate-500">default</span>
                      )}
                    </td>
                    <td className="px-4 py-3 capitalize text-slate-300">
                      {run.current_stage.replace(/_/g, " ")}
                    </td>
                    <td className="px-4 py-3">
                      <RunStatusBadge status={run.status} />
                    </td>
                    <td className="px-4 py-3 font-mono text-slate-300">
                      ${run.total_cost_usd.toFixed(4)}
                    </td>
                    <td className="px-5 py-3 text-right">
                      <Link
                        href={`/runs/${run.run_id}`}
                        className="text-indigo-300 hover:text-indigo-200 font-medium"
                      >
                        Timeline →
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
