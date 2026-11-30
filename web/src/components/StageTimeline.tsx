"use client";

import React from "react";
import {
  CheckCircle2,
  Circle,
  Clock,
  ExternalLink,
  GitPullRequestDraft,
  Loader2,
  XCircle,
} from "lucide-react";
import type { DurableRunRecord, RunSSEEvent } from "@/lib/api/types";

const ORDERED_STAGES = [
  { key: "discovery", label: "1. Discovery" },
  { key: "specification", label: "2. Specification" },
  { key: "review", label: "3. 4-Perspective Review" },
  { key: "decision_gate", label: "4. HITL Decision Gate" },
  { key: "build", label: "5. Sandboxed Build & Draft PR" },
  { key: "measurement", label: "6. Value Measurement" },
] as const;

function StageIcon({ status }: { status?: string }) {
  if (status === "completed" || status === "approved") {
    return <CheckCircle2 className="h-4 w-4 text-emerald-400" />;
  }
  if (status === "running" || status === "in_progress") {
    return <Loader2 className="h-4 w-4 animate-spin text-indigo-400" />;
  }
  if (status === "waiting_approval" || status === "pending") {
    return <Clock className="h-4 w-4 text-amber-400" />;
  }
  if (status === "failed" || status === "rejected") {
    return <XCircle className="h-4 w-4 text-rose-400" />;
  }
  return <Circle className="h-4 w-4 text-slate-600" />;
}

export function StageTimeline({
  run,
  events,
}: {
  run: DurableRunRecord;
  events: RunSSEEvent[];
}) {
  const draftPrUrl =
    (run.stages?.build?.draft_pr_url as string | undefined) ||
    (run.artifacts?.draft_pr_url as string | undefined);

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
      {/* Stage Progression */}
      <div className="pvs-card p-5 lg:col-span-2 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
            Value Stream Stages
          </h2>
          {draftPrUrl && (
            <a
              href={draftPrUrl}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 rounded-md border border-indigo-400/40 bg-indigo-500/20 px-3 py-1 text-xs font-semibold text-indigo-200 hover:bg-indigo-500/30"
            >
              <GitPullRequestDraft className="h-3.5 w-3.5" />
              Open Draft PR
              <ExternalLink className="h-3 w-3" />
            </a>
          )}
        </div>

        <ol className="space-y-3">
          {ORDERED_STAGES.map((stage) => {
            const state = run.stages?.[stage.key];
            const isCurrent = run.current_stage === stage.key;
            return (
              <li
                key={stage.key}
                className={`rounded-lg border p-3.5 ${
                  isCurrent
                    ? "border-indigo-500/60 bg-indigo-500/10"
                    : "border-slate-800 bg-slate-900/50"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2.5">
                    <StageIcon status={state?.status} />
                    <span className="text-sm font-medium text-slate-100">
                      {stage.label}
                    </span>
                  </div>
                  <div className="flex items-center gap-3 text-xs text-slate-400">
                    {typeof state?.cost_usd === "number" && (
                      <span className="font-mono text-slate-300">
                        ${state.cost_usd.toFixed(4)}
                      </span>
                    )}
                    <span className="capitalize">
                      {(state?.status ?? "not started").replace(/_/g, " ")}
                    </span>
                  </div>
                </div>
                {state?.summary && (
                  <p className="mt-2 text-xs text-slate-300 leading-relaxed">
                    {String(state.summary)}
                  </p>
                )}
              </li>
            );
          })}
        </ol>
      </div>

      {/* Live SSE Event Stream */}
      <div className="pvs-card p-5 space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
            Live SSE Stream
          </h2>
          <span className="inline-flex items-center gap-1.5 text-xs text-emerald-400">
            <span className="h-2 w-2 rounded-full bg-emerald-400 animate-pulse" />
            {events.length} events
          </span>
        </div>

        {events.length === 0 ? (
          <p className="text-xs text-slate-400 py-6 text-center">
            Waiting for live run events over Server-Sent Events...
          </p>
        ) : (
          <ul className="space-y-2 max-h-96 overflow-y-auto pr-1">
            {events.map((ev, idx) => (
              <li
                key={`${ev.seq}-${ev.event_type}-${idx}`}
                className="rounded-md border border-slate-800 bg-slate-950/60 p-2.5 text-xs"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono font-semibold text-indigo-300">
                    {ev.event_type}
                  </span>
                  <span className="font-mono text-[10px] text-slate-500">
                    #{ev.seq}
                  </span>
                </div>
                <div className="mt-1 flex items-center justify-between text-[11px] text-slate-400">
                  <span>stage: {ev.stage_name}</span>
                  <span>
                    {new Date(ev.timestamp).toLocaleTimeString([], {
                      hour: "2-digit",
                      minute: "2-digit",
                      second: "2-digit",
                    })}
                  </span>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
