"use client";

import React, { useState } from "react";
import Link from "next/link";
import { Check, ExternalLink, X } from "lucide-react";
import { QuorumBadge, RunStatusBadge, TierBadge } from "@/components/StatusBadges";
import { useToast } from "@/components/ToastProvider";
import type { DurableRunRecord } from "@/lib/api/types";

export function ApprovalCard({
  run,
  onApprove,
  onReject,
}: {
  run: DurableRunRecord;
  onApprove: (runId: string, comment: string) => Promise<void>;
  onReject: (runId: string, comment: string) => Promise<void>;
}) {
  const { pushToast } = useToast();
  const [comment, setComment] = useState("");
  const [submitting, setSubmitting] = useState<"approve" | "reject" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const policy = run.problem_payload?.repository_policy;
  const quorum = run.quorum ?? run.stages?.decision_gate?.quorum;
  const specSummary =
    run.stages?.specification?.summary ??
    run.problem_payload?.description ??
    "No specification summary recorded yet.";
  const reviewData =
    run.artifacts?.parallel_review ??
    run.stages?.parallel_review ??
    run.stages?.review;
  const buildDiffs = run.artifacts?.build?.diffs;
  const diffPreview = run.stages?.build?.diff_preview;

  async function handleAction(kind: "approve" | "reject") {
    setSubmitting(kind);
    setError(null);
    try {
      if (kind === "approve") {
        await onApprove(run.run_id, comment || "Approved via Engineering Portal");
        pushToast("success", "Approval vote recorded", `Run ${run.run_id} updated.`);
      } else {
        await onReject(run.run_id, comment || "Rejected via Engineering Portal");
        pushToast("warning", "Run rejected", `Run ${run.run_id} was cancelled.`);
      }
      setComment("");
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Action failed";
      setError(msg);
      pushToast("error", `Could not ${kind} run`, msg);
    } finally {
      setSubmitting(null);
    }
  }

  return (
    <article
      className="pvs-card p-5 space-y-4"
      data-testid={`approval-card-${run.run_id}`}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-base font-semibold text-white">
              {run.problem_payload?.title || run.problem_id}
            </h3>
            <RunStatusBadge status={run.status} />
            {policy?.tier && <TierBadge tier={policy.tier} />}
          </div>
          <div className="flex flex-wrap items-center gap-3 text-xs text-slate-400">
            <span className="font-mono">{run.run_id}</span>
            <span>author: {run.created_by}</span>
            {policy?.github_full_name && (
              <span className="font-mono text-slate-300">
                {policy.github_full_name}
              </span>
            )}
            {run.problem_payload?.jira_issue_key && (
              <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-indigo-300">
                {run.problem_payload.jira_issue_key}
              </span>
            )}
          </div>
        </div>

        <div className="flex items-center gap-2">
          <QuorumBadge
            quorum={quorum}
            requiredApprovals={policy?.required_approvals}
            requiredRoles={policy?.required_roles}
          />
          <Link
            href={`/runs/${run.run_id}`}
            className="inline-flex items-center gap-1 rounded-md border border-slate-700 px-2.5 py-1 text-xs text-slate-300 hover:bg-slate-800"
          >
            Inspect
            <ExternalLink className="h-3 w-3" aria-hidden="true" />
          </Link>
        </div>
      </div>

      {/* Side-by-side Spec & Review/Diff preview */}
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2 text-xs">
        <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 space-y-1">
          <div className="font-semibold text-slate-300">
            Specification & Problem Brief
          </div>
          <p className="text-slate-400 whitespace-pre-wrap leading-relaxed">
            {String(specSummary)}
          </p>
        </div>
        <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 space-y-1">
          <div className="font-semibold text-slate-300">
            4-Perspective Review & Guardrails
          </div>
          {policy?.block_self_approval && (
            <p className="text-amber-300">
              Tier-1 Policy: Self-approval blocked. Requires distinct{" "}
              {(policy.required_roles ?? []).join(" + ")} sign-off.
            </p>
          )}
          <pre className="mt-1 max-h-28 overflow-auto font-mono text-[11px] text-slate-400">
            {diffPreview
              ? String(diffPreview)
              : buildDiffs && buildDiffs.length > 0
                ? JSON.stringify(buildDiffs, null, 2)
                : JSON.stringify(
                    reviewData ?? {
                      review_gate: "security, architecture, performance, maintainability",
                    },
                    null,
                    2
                  )}
          </pre>
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-md border border-rose-500/40 bg-rose-500/15 px-3 py-2 text-xs text-rose-200"
        >
          {error}
        </div>
      )}

      <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2.5 pt-1">
        <input
          type="text"
          aria-label="Reviewer comment"
          placeholder="Optional audit comment (recorded in HMAC audit log)..."
          value={comment}
          onChange={(e) => setComment(e.target.value)}
          className="pvs-input flex-1 px-3 py-2 text-xs"
        />
        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={submitting !== null}
            onClick={() => handleAction("approve")}
            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
          >
            <Check className="h-3.5 w-3.5" aria-hidden="true" />
            {submitting === "approve" ? "Approving..." : "Approve"}
          </button>
          <button
            type="button"
            disabled={submitting !== null}
            onClick={() => handleAction("reject")}
            className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/15 px-3.5 py-2 text-xs font-semibold text-rose-200 hover:bg-rose-500/25 disabled:opacity-50"
          >
            <X className="h-3.5 w-3.5" aria-hidden="true" />
            {submitting === "reject" ? "Rejecting..." : "Reject"}
          </button>
        </div>
      </div>
    </article>
  );
}
