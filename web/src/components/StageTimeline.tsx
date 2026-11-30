"use client";

import React from "react";
import {
  CheckCircle2,
  Circle,
  Clock,
  ExternalLink,
  FileCode2,
  GitPullRequestDraft,
  Loader2,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import type {
  DurableRunRecord,
  RunSSEEvent,
  StageState,
  StreamConnectionState,
} from "@/lib/api/types";

const ORDERED_STAGES = [
  { keys: ["discovery"], label: "1. Discovery" },
  { keys: ["specification"], label: "2. Specification" },
  { keys: ["parallel_review", "review"], label: "3. 4-Perspective Review" },
  { keys: ["decision_gate"], label: "4. HITL Decision Gate" },
  { keys: ["build"], label: "5. Sandboxed Build & Draft PR" },
  { keys: ["measurement"], label: "6. Value Measurement" },
] as const;

function resolveStageState(
  stages: Record<string, StageState> | undefined,
  keys: readonly string[]
): StageState | undefined {
  if (!stages) return undefined;
  for (const k of keys) {
    if (stages[k]) return stages[k];
  }
  return undefined;
}

function StageIcon({ status }: { status?: string }) {
  if (status === "completed" || status === "approved" || status === "skipped") {
    return <CheckCircle2 className="h-4 w-4 text-emerald-400" aria-hidden="true" />;
  }
  if (status === "running" || status === "in_progress") {
    return (
      <Loader2 className="h-4 w-4 animate-spin text-indigo-400" aria-hidden="true" />
    );
  }
  if (
    status === "waiting_approval" ||
    status === "waiting_budget_override" ||
    status === "pending"
  ) {
    return <Clock className="h-4 w-4 text-amber-400" aria-hidden="true" />;
  }
  if (status === "failed" || status === "rejected") {
    return <XCircle className="h-4 w-4 text-rose-400" aria-hidden="true" />;
  }
  return <Circle className="h-4 w-4 text-slate-400" aria-hidden="true" />;
}

export function StageTimeline({
  run,
  events,
  streamStatus = "live",
}: {
  run: DurableRunRecord;
  events: RunSSEEvent[];
  streamStatus?: StreamConnectionState;
}) {
  const prArtifact = run.artifacts?.pull_request;
  const draftPrUrl =
    prArtifact?.html_url ||
    (run.stages?.build?.draft_pr_url as string | undefined) ||
    run.artifacts?.draft_pr_url;
  const prNumber =
    prArtifact?.pr_number ?? (run.stages?.build?.pr_number as number | undefined);
  const prBranch = prArtifact?.branch_name;

  const reviewArtifact =
    run.artifacts?.parallel_review ?? run.artifacts?.review;
  const buildDiffs = run.artifacts?.build?.diffs ?? [];
  const votes =
    run.quorum?.votes ?? run.stages?.decision_gate?.quorum?.votes ?? [];

  const streamPill = {
    connecting: { dot: "bg-slate-400", text: "Connecting" },
    live: { dot: "bg-emerald-400 animate-pulse", text: "Live SSE" },
    reconnecting: { dot: "bg-amber-400 animate-pulse", text: "Reconnecting" },
    closed: { dot: "bg-slate-400", text: "Stream Closed" },
  }[streamStatus];

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        {/* Stage Progression */}
        <div className="pvs-card p-5 lg:col-span-2 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
              Value Stream Stages
            </h2>
            {draftPrUrl && (
              <a
                href={draftPrUrl}
                target="_blank"
                rel="noreferrer"
                data-testid="draft-pr-link"
                className="inline-flex items-center gap-1.5 rounded-md border border-indigo-400/40 bg-indigo-500/20 px-3 py-1 text-xs font-semibold text-indigo-200 hover:bg-indigo-500/30"
              >
                <GitPullRequestDraft className="h-3.5 w-3.5" aria-hidden="true" />
                {prNumber ? `Open Draft PR #${prNumber}` : "Open Draft PR"}
                {prBranch ? ` (${prBranch})` : ""}
                <ExternalLink className="h-3 w-3" aria-hidden="true" />
              </a>
            )}
          </div>

          <ol className="space-y-3">
            {ORDERED_STAGES.map((stage) => {
              const state = resolveStageState(run.stages, stage.keys);
              const isCurrent = (stage.keys as readonly string[]).includes(
                run.current_stage
              );
              return (
                <li
                  key={stage.keys[0]}
                  data-testid={`stage-row-${stage.keys[0]}`}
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
                  {state?.error && (
                    <p className="mt-2 text-xs text-rose-300">
                      {String(state.error)}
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
            <span
              data-testid="sse-stream-status"
              className="inline-flex items-center gap-1.5 text-xs text-slate-300"
            >
              <span
                className={`h-2 w-2 rounded-full ${streamPill.dot}`}
                aria-hidden="true"
              />
              {streamPill.text} ({events.length})
            </span>
          </div>

          {events.length === 0 ? (
            <p className="text-xs text-slate-400 py-6 text-center">
              Waiting for run lifecycle events over Server-Sent Events...
            </p>
          ) : (
            <ul
              role="log"
              aria-live="polite"
              aria-label="Run lifecycle SSE events"
              className="space-y-2 max-h-96 overflow-y-auto pr-1"
            >
              {events.map((ev, idx) => (
                <li
                  key={`${ev.seq}-${ev.event_type}-${idx}`}
                  className="rounded-md border border-slate-800 bg-slate-950/60 p-2.5 text-xs"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono font-semibold text-indigo-300">
                      {ev.event_type}
                    </span>
                    <span className="font-mono text-[11px] text-slate-400">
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

      {/* Stage Artifacts, Code Diffs & Vote History Inspector */}
      {(reviewArtifact || buildDiffs.length > 0 || votes.length > 0) && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          {buildDiffs.length > 0 && (
            <section className="pvs-card p-5 space-y-3" data-testid="build-diffs-panel">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                  <FileCode2 className="h-4 w-4 text-indigo-400" aria-hidden="true" />
                  Sandboxed Build Diffs ({buildDiffs.length} files)
                </h3>
                {run.artifacts?.build?.tests_passed !== undefined && (
                  <span
                    className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                      run.artifacts.build.tests_passed
                        ? "bg-emerald-500/15 text-emerald-300"
                        : "bg-rose-500/15 text-rose-300"
                    }`}
                  >
                    {run.artifacts.build.tests_passed
                      ? "Sandbox Tests Passed"
                      : "Sandbox Tests Failed"}
                  </span>
                )}
              </div>
              <ul className="space-y-2 text-xs">
                {buildDiffs.map((d, idx) => (
                  <li
                    key={`${d.path ?? d.filename ?? idx}`}
                    className="rounded-md border border-slate-800 bg-slate-950/60 p-2.5 space-y-1.5"
                  >
                    <div className="flex items-center justify-between font-mono">
                      <span className="text-slate-200">
                        {d.path ?? d.filename ?? `file-${idx + 1}`}
                      </span>
                      <span className="text-slate-400">
                        {d.action ?? d.status ?? "modified"}
                        {typeof d.additions === "number" ? ` +${d.additions}` : ""}
                        {typeof d.deletions === "number" ? ` -${d.deletions}` : ""}
                      </span>
                    </div>
                    {(d.diff || d.patch) && (
                      <pre className="max-h-36 overflow-auto font-mono text-[11px] text-slate-300">
                        {d.diff || d.patch}
                      </pre>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          )}

          {(reviewArtifact || votes.length > 0) && (
            <section className="pvs-card p-5 space-y-4">
              {reviewArtifact && (
                <div className="space-y-2">
                  <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                    <ShieldCheck className="h-4 w-4 text-emerald-400" aria-hidden="true" />
                    4-Perspective Review Summary
                  </h3>
                  <pre className="max-h-40 overflow-auto rounded-md border border-slate-800 bg-slate-950/60 p-3 font-mono text-[11px] text-slate-300">
                    {JSON.stringify(reviewArtifact, null, 2)}
                  </pre>
                </div>
              )}

              {votes.length > 0 && (
                <div className="space-y-2">
                  <h3 className="text-sm font-semibold text-white">
                    HITL Quorum Vote Ledger
                  </h3>
                  <ul className="space-y-1.5 text-xs">
                    {votes.map((v, idx) => (
                      <li
                        key={`${v.decision_id ?? v.actor_user_id}-${idx}`}
                        className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-slate-800 bg-slate-900/60 px-3 py-2"
                      >
                        <div>
                          <span className="font-mono font-semibold text-slate-200">
                            {v.actor_user_id}
                          </span>{" "}
                          <span className="rounded bg-indigo-500/20 px-1.5 py-0.5 text-[10px] font-mono text-indigo-300">
                            {v.actor_role}
                          </span>
                          {v.comment && (
                            <span className="ml-2 text-slate-400">
                              — {v.comment}
                            </span>
                          )}
                        </div>
                        <span className="text-[11px] text-emerald-300 capitalize">
                          {v.decision}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </section>
          )}
        </div>
      )}
    </div>
  );
}
