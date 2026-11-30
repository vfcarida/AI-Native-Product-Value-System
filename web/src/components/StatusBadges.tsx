"use client";

import React from "react";
import {
  Ban,
  CheckCircle2,
  Clock,
  Loader2,
  Shield,
  ShieldAlert,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import type { QuorumStatus, RepoTier, RunStatus } from "@/lib/api/types";

export function RunStatusBadge({ status }: { status: RunStatus | string }) {
  const styles: Record<string, string> = {
    completed: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
    running: "bg-indigo-500/15 text-indigo-300 border-indigo-500/30",
    pending: "bg-slate-500/15 text-slate-300 border-slate-500/30",
    waiting_approval: "bg-amber-500/15 text-amber-300 border-amber-500/30",
    waiting_budget_override: "bg-orange-500/15 text-orange-300 border-orange-500/40",
    failed: "bg-rose-500/15 text-rose-300 border-rose-500/30",
    cancelled: "bg-zinc-500/15 text-zinc-300 border-zinc-500/30",
  };
  const cls = styles[status] ?? styles.pending;

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${cls}`}
    >
      {status === "completed" && <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />}
      {status === "running" && (
        <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
      )}
      {status === "waiting_approval" && <Clock className="h-3.5 w-3.5" aria-hidden="true" />}
      {status === "waiting_budget_override" && (
        <Ban className="h-3.5 w-3.5" aria-hidden="true" />
      )}
      {(status === "failed" || status === "cancelled") && (
        <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
      )}
      {status.replace(/_/g, " ")}
    </span>
  );
}

export function TierBadge({ tier }: { tier: RepoTier | string }) {
  if (tier === "tier-1") {
    return (
      <span className="inline-flex items-center gap-1 rounded-md border border-rose-500/40 bg-rose-500/15 px-2 py-0.5 text-xs font-semibold text-rose-200">
        <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" />
        Tier-1 Critical
      </span>
    );
  }
  if (tier === "tier-2") {
    return (
      <span className="inline-flex items-center gap-1 rounded-md border border-amber-500/40 bg-amber-500/15 px-2 py-0.5 text-xs font-semibold text-amber-200">
        <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
        Tier-2 Standard
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-md border border-slate-500/40 bg-slate-500/15 px-2 py-0.5 text-xs font-medium text-slate-300">
      <Shield className="h-3.5 w-3.5" aria-hidden="true" />
      Tier-3 Internal
    </span>
  );
}

export function QuorumBadge({
  quorum,
  requiredApprovals,
  requiredRoles,
}: {
  quorum?: QuorumStatus;
  requiredApprovals?: number;
  requiredRoles?: string[];
}) {
  const received = quorum?.approvals_received ?? 0;
  const required = quorum?.required_approvals ?? requiredApprovals ?? 1;
  const missing = quorum?.missing_roles ?? requiredRoles ?? [];
  const satisfied = quorum?.is_satisfied ?? false;

  if (satisfied) {
    return (
      <span
        data-testid="quorum-badge"
        className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-0.5 text-xs font-medium text-emerald-200"
      >
        <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
        Quorum {received}/{required} Satisfied
      </span>
    );
  }

  return (
    <span
      data-testid="quorum-badge"
      className="inline-flex items-center gap-1.5 rounded-full border border-amber-500/40 bg-amber-500/15 px-2.5 py-0.5 text-xs font-medium text-amber-200"
    >
      <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" />
      Quorum {received}/{required}
      {missing.length > 0 ? ` — Missing: ${missing.join(", ")}` : ""}
    </span>
  );
}
