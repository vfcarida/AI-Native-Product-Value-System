"use client";

import { useLocale } from "@/components/LocaleProvider";
import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowUpRight, CheckSquare, GitPullRequest, RefreshCw } from "lucide-react";
import { ApprovalCard } from "@/components/ApprovalCard";
import { usePortalSession } from "@/components/PortalShell";
import { TableSkeleton } from "@/components/Skeleton";
import { pvsApi } from "@/lib/api/client";
import type { DurableRunRecord } from "@/lib/api/types";

export default function ApprovalInboxPage() {
  const { t } = useLocale();
  const { sessionVersion } = usePortalSession();
  const [runs, setRuns] = useState<DurableRunRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadQueue = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await pvsApi.listRuns({
        status: "waiting_approval",
        limit: 50,
      });
      setRuns(res.runs);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load approval queue"
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadQueue();
  }, [loadQueue, sessionVersion]);

  async function handleApprove(runId: string, comment: string) {
    await pvsApi.approveRun(runId, comment);
    await loadQueue();
  }

  async function handleReject(runId: string, comment: string) {
    await pvsApi.rejectRun(runId, comment);
    await loadQueue();
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white flex items-center gap-2.5" data-testid="page-heading">
          <CheckSquare className="h-6 w-6 text-amber-400" aria-hidden="true" />
          {t("page.approvals.title")}</h1>
          <p className="text-sm text-slate-400">
            Human-in-the-Loop decision gates. Tier-1 repositories require dual
            quorum (Tech Lead + AppSec) and never auto-merge Draft PRs.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadQueue()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800"
        >
          <RefreshCw
            className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`}
            aria-hidden="true"
          />
          Refresh Queue
        </button>
      </header>

      <section className="pvs-card border-emerald-500/30 p-4 flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-start gap-3">
          <GitPullRequest className="h-5 w-5 text-emerald-400 mt-0.5" aria-hidden="true" />
          <div>
            <h2 className="text-sm font-semibold text-white">
              Agentic PR Governance &amp; 4-Role SoD Dossiers (Tiers 0–3)
            </h2>
            <p className="text-xs text-slate-400">
              Review Tier-2/Tier-3 PRs with PoV 3-Gate proofs, Fail-Closed Readiness, Non-Shadow
              checks, Four-Eyes SoD sign-off, and BACEN 5-link attestations.
            </p>
          </div>
        </div>
        <Link
          href="/pr-governance"
          className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-2 text-xs font-medium text-white hover:bg-emerald-500"
        >
          Open PR Governance Console
          <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
        </Link>
      </section>

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-rose-500/40 bg-rose-500/15 p-4 text-xs text-rose-200"
        >
          {error}
        </div>
      )}

      {loading ? (
        <TableSkeleton rows={3} />
      ) : runs.length === 0 ? (
        <div className="pvs-card p-10 text-center space-y-2">
          <p className="text-sm font-medium text-slate-200">
            No pending HITL approvals in this squad.
          </p>
          <p className="text-xs text-slate-400">
            When an AI run completes Specification & 4-Perspective Review, it
            will appear here and in your Slack approval channel.
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          {runs.map((run) => (
            <ApprovalCard
              key={run.run_id}
              run={run}
              onApprove={handleApprove}
              onReject={handleReject}
            />
          ))}
        </div>
      )}
    </div>
  );
}
