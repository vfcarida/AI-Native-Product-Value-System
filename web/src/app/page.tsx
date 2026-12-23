"use client";

import { useLocale } from "@/components/LocaleProvider";
import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  Activity,
  ArrowRight,
  CheckSquare,
  GitBranch,
  PlayCircle,
  RefreshCw,
  Search,
} from "lucide-react";
import { FinOpsMeter } from "@/components/FinOpsMeter";
import { usePortalSession } from "@/components/PortalShell";
import { KpiGridSkeleton, TableSkeleton } from "@/components/Skeleton";
import { RunStatusBadge, TierBadge } from "@/components/StatusBadges";
import { pvsApi } from "@/lib/api/client";
import type {
  DevXSummaryResponse,
  DurableRunRecord,
  FinOpsSummaryResponse,
  RepositoryRecord,
} from "@/lib/api/types";

type StatusFilter =
  | "all"
  | "active"
  | "waiting_approval"
  | "completed"
  | "failed";

function formatLeadTime(dora?: DevXSummaryResponse["dora_metrics"]): string {
  if (!dora) return "—";
  const sec =
    typeof dora.lead_time_p50_seconds === "number"
      ? dora.lead_time_p50_seconds
      : typeof dora.lead_time_mean_seconds === "number"
        ? dora.lead_time_mean_seconds
        : null;
  if (sec !== null && sec > 0) {
    if (sec < 3600) return `${Math.round(sec / 60)}m`;
    return `${(sec / 3600).toFixed(1)}h`;
  }
  if (typeof dora.lead_time_hours === "number" && dora.lead_time_hours > 0) {
    return `${dora.lead_time_hours.toFixed(1)}h`;
  }
  return "0.0h";
}

export default function SquadDashboardPage() {
  const { t } = useLocale();
  const { sessionVersion, openLoginModal } = usePortalSession();

  const [runs, setRuns] = useState<DurableRunRecord[]>([]);
  const [repos, setRepos] = useState<RepositoryRecord[]>([]);
  const [finops, setFinops] = useState<FinOpsSummaryResponse | null>(null);
  const [devx, setDevx] = useState<DevXSummaryResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [searchQuery, setSearchQuery] = useState("");

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [runsRes, reposRes, finopsRes, devxRes] = await Promise.allSettled([
        pvsApi.listRuns({ limit: 50 }),
        pvsApi.listRepositories(),
        pvsApi.getFinOpsSummary(undefined, 10),
        pvsApi.getDevXSummary(),
      ]);

      if (runsRes.status === "fulfilled") setRuns(runsRes.value.runs);
      else
        setError(
          runsRes.reason instanceof Error
            ? runsRes.reason.message
            : "Failed to load runs"
        );

      if (reposRes.status === "fulfilled") setRepos(reposRes.value.repositories);
      if (finopsRes.status === "fulfilled") setFinops(finopsRes.value);
      if (devxRes.status === "fulfilled") setDevx(devxRes.value);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh, sessionVersion]);

  const activeRuns = runs.filter(
    (r) =>
      r.status === "running" ||
      r.status === "pending" ||
      r.status === "waiting_budget_override"
  ).length;
  const pendingApprovals = runs.filter(
    (r) => r.status === "waiting_approval"
  ).length;
  const completedRuns = runs.filter((r) => r.status === "completed").length;

  const filteredRuns = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return runs.filter((r) => {
      if (
        statusFilter === "active" &&
        !["running", "pending", "waiting_budget_override"].includes(r.status)
      ) {
        return false;
      }
      if (statusFilter === "waiting_approval" && r.status !== "waiting_approval") {
        return false;
      }
      if (statusFilter === "completed" && r.status !== "completed") {
        return false;
      }
      if (
        statusFilter === "failed" &&
        !["failed", "cancelled"].includes(r.status)
      ) {
        return false;
      }
      if (!q) return true;
      const haystack = [
        r.run_id,
        r.problem_id,
        r.problem_payload?.title ?? "",
        r.problem_payload?.jira_issue_key ?? "",
        r.current_stage,
      ]
        .join(" ")
        .toLowerCase();
      return haystack.includes(q);
    });
  }, [runs, statusFilter, searchQuery]);

  const showOnboarding = !loading && !error && runs.length === 0 && repos.length === 0;

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white" data-testid="page-heading">{t("page.home.title")}</h1>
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
            <RefreshCw
              className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
            Refresh
          </button>
          <Link
            href="/runs/new"
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
          >
            <PlayCircle className="h-4 w-4" aria-hidden="true" />
            Launch Value Stream Run
          </Link>
        </div>
      </header>

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-amber-500/40 bg-amber-500/15 p-4 text-xs text-amber-200 flex flex-wrap items-center justify-between gap-3"
        >
          <div>
            <strong>Control Plane connection notice:</strong> {error}. Sign in via
            Enterprise SSO or start a Local Dev Session to connect.
          </div>
          <button
            type="button"
            onClick={openLoginModal}
            className="rounded-md bg-amber-500/25 border border-amber-400/40 px-3 py-1.5 font-semibold text-amber-100 hover:bg-amber-500/35"
          >
            Open Local Dev Session
          </button>
        </div>
      )}

      {/* KPI Row */}
      {loading ? (
        <KpiGridSkeleton count={4} />
      ) : (
        <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <div className="pvs-card p-4">
            <div className="flex items-center justify-between text-xs text-slate-400">
              <span>Active Runs</span>
              <Activity className="h-4 w-4 text-indigo-400" aria-hidden="true" />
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
              <CheckSquare className="h-4 w-4 text-amber-400" aria-hidden="true" />
            </div>
            <div className="mt-2 text-2xl font-bold text-amber-300">
              {pendingApprovals}
            </div>
            <div className="mt-1 text-[11px] text-slate-400 flex items-center gap-1">
              Review quorum queue <ArrowRight className="h-3 w-3" aria-hidden="true" />
            </div>
          </Link>

          <Link
            href="/catalog"
            className="pvs-card p-4 hover:border-emerald-500/50 transition-colors"
          >
            <div className="flex items-center justify-between text-xs text-slate-400">
              <span>Registered Repositories</span>
              <GitBranch className="h-4 w-4 text-emerald-400" aria-hidden="true" />
            </div>
            <div className="mt-2 text-2xl font-bold text-white">{repos.length}</div>
            <div className="mt-1 text-[11px] text-slate-400 flex items-center gap-1">
              {repos.filter((r) => r.tier === "tier-1").length} Tier-1 critical · Manage{" "}
              <ArrowRight className="h-3 w-3" aria-hidden="true" />
            </div>
          </Link>

          <Link
            href="/governance"
            className="pvs-card p-4 hover:border-indigo-500/50 transition-colors"
          >
            <div className="flex items-center justify-between text-xs text-slate-400">
              <span>Aggregate DevX (DORA)</span>
              <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] text-emerald-300">
                zero PII
              </span>
            </div>
            <div className="mt-2 text-2xl font-bold text-white">
              {formatLeadTime(devx?.dora_metrics)}
            </div>
            <div className="mt-1 text-[11px] text-slate-400">
              Median lead time
              {devx?.dora_metrics?.performance_tier
                ? ` · ${devx.dora_metrics.performance_tier}`
                : " (team aggregate)"}
            </div>
          </Link>
        </section>
      )}

      {/* First-Run Onboarding Guide */}
      {showOnboarding && (
        <section className="pvs-card p-6 space-y-4 border-indigo-500/40">
          <h2 className="text-base font-semibold text-white">
            Get Started with Your Squad Workspace
          </h2>
          <ol className="grid grid-cols-1 gap-4 md:grid-cols-3 text-xs">
            <li className="rounded-lg border border-slate-800 bg-slate-900/50 p-4 space-y-2">
              <div className="font-semibold text-indigo-300">
                1. Enroll Squad & Services
              </div>
              <p className="text-slate-400">
                Register your squad FinOps monthly cap and repositories (Tier-1
                dual-approval or Tier-2/3).
              </p>
              <Link
                href="/catalog"
                className="inline-block font-semibold text-indigo-300 underline"
              >
                Open Squads & Repos →
              </Link>
            </li>
            <li className="rounded-lg border border-slate-800 bg-slate-900/50 p-4 space-y-2">
              <div className="font-semibold text-indigo-300">
                2. Launch a Value Stream Run
              </div>
              <p className="text-slate-400">
                Start from a Jira issue or problem brief to generate specs,
                4-perspective reviews, and sandboxed Draft PRs.
              </p>
              <Link
                href="/runs/new"
                className="inline-block font-semibold text-indigo-300 underline"
              >
                Open Run Launcher →
              </Link>
            </li>
            <li className="rounded-lg border border-slate-800 bg-slate-900/50 p-4 space-y-2">
              <div className="font-semibold text-indigo-300">
                3. Review HITL Gates & Audit Trail
              </div>
              <p className="text-slate-400">
                Approve Tier-1 gates with Tech Lead + AppSec quorum and verify
                HMAC-signed governance logs.
              </p>
              <Link
                href="/governance"
                className="inline-block font-semibold text-indigo-300 underline"
              >
                Open Governance →
              </Link>
            </li>
          </ol>
        </section>
      )}

      {/* FinOps live meter */}
      {finops?.budget && <FinOpsMeter budget={finops.budget} />}

      {/* Recent Runs Table with Search & Status Filters */}
      {loading ? (
        <TableSkeleton rows={5} />
      ) : (
        <section className="pvs-card overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-4 border-b border-[var(--pvs-border)]">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-sm font-semibold text-white mr-2">
                Recent Value Stream Runs
              </h2>
              {(
                [
                  ["all", `All (${runs.length})`],
                  ["active", `Active (${activeRuns})`],
                  ["waiting_approval", `Waiting Approval (${pendingApprovals})`],
                  ["completed", `Completed (${completedRuns})`],
                  ["failed", "Failed/Cancelled"],
                ] as const
              ).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setStatusFilter(key)}
                  className={`rounded-full px-2.5 py-1 text-[11px] font-medium transition-colors ${
                    statusFilter === key
                      ? "bg-indigo-600 text-white"
                      : "bg-slate-800/70 text-slate-300 hover:bg-slate-800"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>

            <div className="relative w-full sm:w-64">
              <Search
                className="h-3.5 w-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2"
                aria-hidden="true"
              />
              <input
                type="search"
                aria-label="Filter runs"
                placeholder="Search title, run ID, Jira..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="pvs-input w-full pl-8 pr-3 py-1.5 text-xs"
              />
            </div>
          </div>

          {filteredRuns.length === 0 ? (
            <div className="p-8 text-center text-sm text-slate-400">
              {runs.length === 0 ? (
                <>
                  No runs found for the active squad.{" "}
                  <Link href="/runs/new" className="text-indigo-400 underline">
                    Launch your first run
                  </Link>
                  .
                </>
              ) : (
                "No runs match the active filter or search query."
              )}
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
                  {filteredRuns.map((run) => (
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
                          <span className="text-slate-400">default</span>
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
      )}
    </div>
  );
}
