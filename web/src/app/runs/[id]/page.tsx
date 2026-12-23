"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, DollarSign, Eye } from "lucide-react";
import { ApprovalCard } from "@/components/ApprovalCard";
import { useLocale } from "@/components/LocaleProvider";
import { usePortalSession } from "@/components/PortalShell";
import { TableSkeleton } from "@/components/Skeleton";
import { StageTimeline } from "@/components/StageTimeline";
import { QuorumBadge, RunStatusBadge, TierBadge } from "@/components/StatusBadges";
import { pvsApi, subscribeRunEvents } from "@/lib/api/client";
import type {
  ContextXRayResponse,
  DurableRunRecord,
  RunSSEEvent,
  StreamConnectionState,
} from "@/lib/api/types";

const TERMINAL_STATUSES = new Set(["completed", "failed", "cancelled"]);

export default function RunTimelinePage() {
  const { t } = useLocale();
  const params = useParams<{ id: string }>();
  const runId = params?.id ?? "";
  const { sessionVersion } = usePortalSession();

  const [run, setRun] = useState<DurableRunRecord | null>(null);
  const [xray, setXray] = useState<ContextXRayResponse | null>(null);
  const [events, setEvents] = useState<RunSSEEvent[]>([]);
  const [streamStatus, setStreamStatus] =
    useState<StreamConnectionState>("connecting");
  const [error, setError] = useState<string | null>(null);

  const loadRun = useCallback(async () => {
    if (!runId) return;
    try {
      const [data, xrayData] = await Promise.all([
        pvsApi.getRun(runId),
        pvsApi.getContextXRay({ runId }).catch(() => null),
      ]);
      setRun(data);
      setXray(xrayData);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to fetch run");
    }
  }, [runId]);

  const isTerminal = run ? TERMINAL_STATUSES.has(run.status) : false;

  useEffect(() => {
    void loadRun();
  }, [loadRun, sessionVersion]);

  useEffect(() => {
    if (!runId) return;
    if (isTerminal) {
      setStreamStatus("closed");
      return;
    }

    let refreshTimer: number | null = null;
    const unsubscribe = subscribeRunEvents(
      runId,
      (evt) => {
        setEvents((prev) => {
          if (
            prev.some(
              (e) => e.seq === evt.seq && e.event_type === evt.event_type
            )
          ) {
            return prev;
          }
          return [...prev, evt];
        });
        if (refreshTimer === null) {
          refreshTimer = window.setTimeout(() => {
            refreshTimer = null;
            void loadRun();
          }, 250);
        }
      },
      setStreamStatus
    );

    return () => {
      if (refreshTimer !== null) window.clearTimeout(refreshTimer);
      unsubscribe();
    };
  }, [runId, isTerminal, loadRun]);

  async function handleApprove(id: string, comment: string) {
    const updated = await pvsApi.approveRun(id, comment);
    setRun(updated);
  }

  async function handleReject(id: string, comment: string) {
    const updated = await pvsApi.rejectRun(id, comment);
    setRun(updated);
  }

  if (error) {
    return (
      <div className="space-y-4">
        <Link
          href="/"
          className="inline-flex items-center gap-1.5 text-xs text-slate-400 hover:text-white"
        >
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" /> Back to Dashboard
        </Link>
        <div
          role="alert"
          className="rounded-lg border border-rose-500/40 bg-rose-500/15 p-4 text-sm text-rose-200"
        >
          {error}
        </div>
      </div>
    );
  }

  if (!run) {
    return <TableSkeleton rows={6} />;
  }

  const policy = run.problem_payload?.repository_policy;
  const quorum = run.quorum ?? run.stages?.decision_gate?.quorum;

  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <Link
          href="/"
          className="inline-flex items-center gap-1.5 text-xs text-slate-400 hover:text-white"
        >
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" /> Back to Dashboard
        </Link>
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="flex flex-wrap items-center gap-2.5">
              <h1 data-testid="page-heading" className="text-2xl font-bold text-white">
                {run.problem_payload?.title || run.problem_id}
              </h1>
              <span className="rounded-full border border-indigo-400/40 bg-indigo-500/15 px-2.5 py-0.5 text-[10px] font-mono text-indigo-200">
                {t("page.run_detail.badge")}
              </span>
              <RunStatusBadge status={run.status} />
              {policy?.tier && <TierBadge tier={policy.tier} />}
            </div>
            <p className="mt-1 text-xs text-slate-400 font-mono">
              {run.run_id} • squad: {run.tenant_id} • author: {run.created_by}
              {run.problem_payload?.jira_issue_key
                ? ` • jira: ${run.problem_payload.jira_issue_key}`
                : ""}
            </p>
          </div>
          <div className="flex items-center gap-3">
            {run.status === "waiting_approval" && (
              <QuorumBadge
                quorum={quorum}
                requiredApprovals={policy?.required_approvals}
                requiredRoles={policy?.required_roles}
              />
            )}
            <div className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-mono text-slate-200">
              <DollarSign className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
              {run.total_cost_usd.toFixed(4)}
            </div>
          </div>
        </div>
      </div>

      {run.problem_payload?.description && (
        <section className="pvs-card p-4 text-xs text-slate-300 leading-relaxed">
          <div className="font-semibold text-slate-200 mb-1">Problem Brief</div>
          <p className="whitespace-pre-wrap">{run.problem_payload.description}</p>
        </section>
      )}

      {run.status === "waiting_budget_override" && (
        <div
          role="alert"
          className="rounded-lg border border-orange-500/40 bg-orange-500/15 p-4 text-xs text-orange-200 flex flex-wrap items-center justify-between gap-3"
        >
          <span>
            Run is paused awaiting a Platform Admin FinOps budget override.
          </span>
          <Link
            href="/finops"
            className="font-semibold text-indigo-300 underline"
          >
            Grant Override in FinOps →
          </Link>
        </div>
      )}

      {run.status === "waiting_approval" && (
        <ApprovalCard
          run={run}
          onApprove={handleApprove}
          onReject={handleReject}
        />
      )}

      {xray && (
        <section
          data-testid="run-context-xray-panel"
          className="pvs-card p-4 space-y-3 text-xs"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-semibold text-white flex items-center gap-2">
              <Eye className="h-4 w-4 text-sky-400" aria-hidden="true" />
              Context X-Ray &amp; Transparent Cost-per-PR (Real USD)
            </h2>
            <span className="font-mono text-[11px] text-slate-400">
              {xray.total_context_tokens.toLocaleString()} tokens ({xray.budget_utilization_pct}%
              window) · {xray.loaded_skills.length} skill(s) · {xray.mcp_tools_available.length}{" "}
              MCP tool(s)
            </span>
          </div>
          <div className="grid gap-3 sm:grid-cols-4 font-mono">
            <div className="rounded border border-slate-800 bg-slate-900/60 p-2.5">
              <div className="text-[10px] text-slate-400">Inference LLM</div>
              <div className="text-sm font-bold text-white">
                ${xray.cost_per_pr.inference_usd.toFixed(4)}
              </div>
            </div>
            <div className="rounded border border-slate-800 bg-slate-900/60 p-2.5">
              <div className="text-[10px] text-slate-400">Sandbox Compute</div>
              <div className="text-sm font-bold text-sky-300">
                ${xray.cost_per_pr.compute_sandbox_usd.toFixed(4)}
              </div>
            </div>
            <div className="rounded border border-slate-800 bg-slate-900/60 p-2.5">
              <div className="text-[10px] text-slate-400">Retry Overhead</div>
              <div className="text-sm font-bold text-amber-300">
                ${xray.cost_per_pr.retry_overhead_usd.toFixed(4)}
              </div>
            </div>
            <div className="rounded border border-emerald-500/30 bg-emerald-950/20 p-2.5">
              <div className="text-[10px] text-emerald-300">Total Real Cost / PR</div>
              <div className="text-sm font-bold text-emerald-200">
                ${xray.cost_per_pr.total_usd.toFixed(4)}
              </div>
            </div>
          </div>
        </section>
      )}

      <StageTimeline run={run} events={events} streamStatus={streamStatus} />
    </div>
  );
}
