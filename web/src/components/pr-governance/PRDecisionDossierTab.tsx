"use client";

import React, { useState } from "react";
import { CheckCircle2, FileCheck2, Lock, ShieldCheck, XCircle } from "lucide-react";
import type {
  PRAttestationRecord,
  PRGovernanceDecisionRecord,
} from "@/lib/api/types";

interface Props {
  decisions: PRGovernanceDecisionRecord[];
  onApprove: (
    decisionId: string,
    payload: {
      approver_id: string;
      role: "code_owner" | "appsec" | "domain_specialist";
      commit_sha: string;
      comment: string;
    }
  ) => Promise<void>;
  onInspectAttestation: (attestationId: string) => Promise<PRAttestationRecord>;
}

const TIER_BADGE: Record<number, string> = {
  0: "bg-slate-800 text-slate-300 border-slate-700",
  1: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
  2: "bg-sky-500/15 text-sky-300 border-sky-500/40",
  3: "bg-rose-500/15 text-rose-300 border-rose-500/40",
};

export function PRDecisionDossierTab({
  decisions,
  onApprove,
  onInspectAttestation,
}: Props) {
  const [approverId, setApproverId] = useState("appsec-auditor@bank.com");
  const [role, setRole] = useState<"code_owner" | "appsec" | "domain_specialist">("appsec");
  const [comment, setComment] = useState("Verified PoV, non-shadow checks, and SoD compliance.");
  const [submittingId, setSubmittingId] = useState<string | null>(null);
  const [attModal, setAttModal] = useState<PRAttestationRecord | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  async function handleSignOff(dec: PRGovernanceDecisionRecord) {
    setSubmittingId(dec.decision_id);
    setActionError(null);
    try {
      await onApprove(dec.decision_id, {
        approver_id: approverId,
        role,
        commit_sha: dec.commit_sha,
        comment,
      });
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Approval failed");
    } finally {
      setSubmittingId(null);
    }
  }

  async function handleOpenAttestation(attId: string) {
    setActionError(null);
    try {
      const verified = await onInspectAttestation(attId);
      setAttModal(verified);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to verify attestation");
    }
  }

  return (
    <div className="space-y-5">
      <div className="pvs-card p-4 flex flex-wrap items-end gap-3">
        <div>
          <label className="block text-[11px] text-slate-400 mb-1" htmlFor="sod-approver-id">
            Independent Human Approver ID
          </label>
          <input
            id="sod-approver-id"
            value={approverId}
            onChange={(e) => setApproverId(e.target.value)}
            className="rounded-md border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-white"
          />
        </div>
        <div>
          <label className="block text-[11px] text-slate-400 mb-1" htmlFor="sod-role">
            Approver Role
          </label>
          <select
            id="sod-role"
            value={role}
            onChange={(e) =>
              setRole(e.target.value as "code_owner" | "appsec" | "domain_specialist")
            }
            className="rounded-md border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-white"
          >
            <option value="code_owner">Code Owner</option>
            <option value="appsec">AppSec Specialist</option>
            <option value="domain_specialist">Domain Specialist</option>
          </select>
        </div>
        <div className="flex-1 min-w-[220px]">
          <label className="block text-[11px] text-slate-400 mb-1" htmlFor="sod-comment">
            Audit Sign-Off Rationale
          </label>
          <input
            id="sod-comment"
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            className="w-full rounded-md border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-white"
          />
        </div>
      </div>

      {actionError && (
        <div
          role="alert"
          className="rounded-lg border border-rose-500/40 bg-rose-500/15 p-3 text-xs text-rose-200"
        >
          {actionError}
        </div>
      )}

      {decisions.map((dec) => {
        const tier = dec.classification.final_tier;
        return (
          <article key={dec.decision_id} className="pvs-card p-5 space-y-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${
                      TIER_BADGE[tier] ?? TIER_BADGE[2]
                    }`}
                  >
                    TIER {tier} · {dec.classification.final_tier_label}
                  </span>
                  <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-[11px] text-slate-300">
                    {dec.repo} #{dec.pr_number}
                  </span>
                  <span className="font-mono text-[11px] text-slate-400">
                    SHA {dec.commit_sha.slice(0, 12)}
                  </span>
                </div>
                <h3 className="mt-1.5 text-sm font-semibold text-white">{dec.title}</h3>
              </div>
              <div className="text-right text-xs">
                <div className="font-medium text-slate-200">{dec.approval_status}</div>
                <div className="text-slate-400">{dec.trust_mode_label}</div>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
              <div className="rounded-lg border border-slate-800 bg-slate-900/50 p-3 space-y-1">
                <div className="font-semibold text-slate-200">Asymmetric Signal Trace</div>
                <div className="text-slate-400">
                  Deterministic Floor: <strong className="text-white">Tier {dec.classification.deterministic_floor_tier}</strong>
                </div>
                <div className="text-slate-400">
                  AI Escalation Delta:{" "}
                  <strong className="text-amber-300">
                    +{dec.classification.ai_escalation_delta} (upward-only)
                  </strong>
                </div>
                <div className="text-slate-400">
                  Incident Prob:{" "}
                  <strong className="text-white">
                    {(dec.classification.incident_probability * 100).toFixed(1)}%
                  </strong>
                </div>
                <ul className="list-disc pl-4 text-[11px] text-slate-400 pt-1">
                  {dec.classification.deterministic_reasons.map((r) => (
                    <li key={r}>{r}</li>
                  ))}
                </ul>
              </div>

              <div className="rounded-lg border border-slate-800 bg-slate-900/50 p-3 space-y-1.5">
                <div className="font-semibold text-slate-200">
                  Verification Gates (PoV + Readiness + Non-Shadow)
                </div>
                <div className="flex items-center gap-1.5">
                  {dec.pov.passed ? (
                    <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                  ) : (
                    <XCircle className="h-3.5 w-3.5 text-rose-400" aria-hidden="true" />
                  )}
                  <span className="text-slate-300">
                    PoV 3-Gate: {dec.pov.passed ? "PASSED" : "BLOCKED"}
                  </span>
                </div>
                <div className="flex items-center gap-1.5">
                  {dec.readiness.ready ? (
                    <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                  ) : (
                    <XCircle className="h-3.5 w-3.5 text-rose-400" aria-hidden="true" />
                  )}
                  <span className="text-slate-300">
                    Fail-Closed Readiness ({dec.readiness.passed_checks.length} checks)
                  </span>
                </div>
                <div className="flex items-center gap-1.5">
                  {dec.non_shadow.passed ? (
                    <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                  ) : (
                    <XCircle className="h-3.5 w-3.5 text-rose-400" aria-hidden="true" />
                  )}
                  <span className="text-slate-300">
                    Non-Shadow Stack: {dec.non_shadow.passed ? "GREEN" : "FAILED"}
                  </span>
                </div>
              </div>

              <div className="rounded-lg border border-slate-800 bg-slate-900/50 p-3 space-y-1">
                <div className="font-semibold text-slate-200 flex items-center gap-1.5">
                  <Lock className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
                  4-Role Cryptographic SoD
                </div>
                <div className="text-[11px] text-slate-400">
                  1. Requester: <span className="text-slate-200">{dec.requester_id}</span>
                </div>
                <div className="text-[11px] text-slate-400">
                  2. Agent: <span className="font-mono text-slate-200">{dec.implementer_agent_id}</span>
                </div>
                <div className="text-[11px] text-slate-400">
                  3. Approvers ({dec.approvers.length}):{" "}
                  <span className="text-slate-200">
                    {dec.approvers.map((a) => `${a.approver_id} (${a.role})`).join(", ") || "None"}
                  </span>
                </div>
                <div className="text-[11px] text-slate-400">
                  4. Deployer: <span className="font-mono text-slate-200">{dec.deployer_workload_id}</span>
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
              <div className="text-xs text-slate-400">
                {dec.sod.violations.length > 0 ? (
                  <span className="text-amber-300">{dec.sod.violations[0]}</span>
                ) : (
                  <span className="text-emerald-400">
                    4-Role SoD verified{dec.sod.four_eyes_satisfied ? " (Four-Eyes satisfied)" : ""}.
                  </span>
                )}
              </div>
              <div className="flex items-center gap-2">
                {dec.attestation_id && (
                  <button
                    type="button"
                    onClick={() => void handleOpenAttestation(dec.attestation_id!)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3 py-1.5 text-xs font-medium text-emerald-200 hover:bg-emerald-500/25"
                  >
                    <FileCheck2 className="h-3.5 w-3.5" aria-hidden="true" />
                    Verify 5-Link BACEN Attestation
                  </button>
                )}
                {dec.approval_status !== "approved_merged" && (
                  <button
                    type="button"
                    disabled={submittingId === dec.decision_id}
                    onClick={() => void handleSignOff(dec)}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
                  >
                    <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                    {submittingId === dec.decision_id
                      ? "Signing..."
                      : "Record Independent Approval"}
                  </button>
                )}
              </div>
            </div>
          </article>
        );
      })}

      {attModal && (
        <div className="pvs-card border-emerald-500/40 p-5 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-emerald-300">
              5-Link in-toto / SLSA Attestation ({attModal.attestation_id})
            </h3>
            <button
              type="button"
              onClick={() => setAttModal(null)}
              className="text-xs text-slate-400 hover:text-white"
            >
              Close
            </button>
          </div>
          <div className="text-xs text-slate-300 flex flex-wrap gap-4">
            <span>
              Signature:{" "}
              <strong className={attModal.cryptographic_verified ? "text-emerald-400" : "text-rose-400"}>
                {attModal.cryptographic_verified ? "VALID HMAC-SHA256" : "INVALID"}
              </strong>
            </span>
            <span>WORM Retention: {attModal.retention_years} years (until {attModal.retain_until.slice(0, 10)})</span>
            <span>Frameworks: {attModal.regulatory_frameworks.join(", ")}</span>
          </div>
          <pre className="max-h-64 overflow-auto rounded bg-slate-950 p-3 text-[11px] text-slate-300">
            {JSON.stringify(attModal.in_toto_statement, null, 2)}
          </pre>
        </div>
      )}
    </div>
  );
}
