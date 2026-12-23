"use client";

import { useLocale } from "@/components/LocaleProvider";
import React, { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  Download,
  Lock,
  Play,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import { usePortalSession } from "@/components/PortalShell";
import { TableSkeleton } from "@/components/Skeleton";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type {
  AuditSearchResponse,
  CedarSimulationPayload,
  CedarSimulationResponse,
  DevXSummaryResponse,
  GovernancePostureResponse,
} from "@/lib/api/types";

export default function GovernancePage() {
  const { t } = useLocale();
  const { sessionVersion } = usePortalSession();
  const { pushToast } = useToast();

  const [audit, setAudit] = useState<AuditSearchResponse | null>(null);
  const [devx, setDevx] = useState<DevXSummaryResponse | null>(null);
  const [posture, setPosture] = useState<GovernancePostureResponse | null>(null);
  const [resourceFilter, setResourceFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [verifying, setVerifying] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [cedarInput, setCedarInput] = useState<CedarSimulationPayload>({
    principal_name: "discovery",
    principal_role: "discovery",
    trust_level: "high",
    action: "call",
    resource: "knowledge_base",
    environment: "sandbox",
    has_human_approval: false,
    iteration_count: 1,
    estimated_cost: 0.5,
  });
  const [cedarResult, setCedarResult] =
    useState<CedarSimulationResponse | null>(null);
  const [simulatingCedar, setSimulatingCedar] = useState(false);

  const loadGovernance = useCallback(async (resource?: string) => {
    setLoading(true);
    setError(null);
    try {
      const [auditRes, devxRes, postureRes] = await Promise.allSettled([
        pvsApi.searchAuditLogs({
          resource_type: resource || undefined,
          limit: 50,
        }),
        pvsApi.getDevXSummary(),
        pvsApi.getGovernancePosture(),
      ]);
      if (auditRes.status === "fulfilled") setAudit(auditRes.value);
      else
        setError(
          auditRes.reason instanceof Error
            ? auditRes.reason.message
            : "Audit log query requires audit:read or audit:self"
        );
      if (devxRes.status === "fulfilled") setDevx(devxRes.value);
      if (postureRes.status === "fulfilled") setPosture(postureRes.value);
    } finally {
      setLoading(false);
    }
  }, []);

  async function handleSimulateCedar(e: React.FormEvent) {
    e.preventDefault();
    setSimulatingCedar(true);
    try {
      const res = await pvsApi.simulateCedarPolicy(cedarInput);
      setCedarResult(res);
    } catch (err) {
      pushToast(
        "error",
        "Cedar Simulation Failed",
        err instanceof Error ? err.message : "Could not evaluate policy."
      );
    } finally {
      setSimulatingCedar(false);
    }
  }

  useEffect(() => {
    void loadGovernance(resourceFilter);
  }, [loadGovernance, resourceFilter, sessionVersion]);

  async function handleVerifySweep() {
    setVerifying(true);
    try {
      const res = await pvsApi.verifyAuditIntegrity(500);
      if (res.integrity_verified) {
        pushToast(
          "success",
          "HMAC Integrity Sweep Passed",
          "Zero tampered audit events detected across the chain."
        );
      } else {
        pushToast(
          "error",
          "Tampered Audit Events Detected",
          `${res.tampered_event_ids.length} event(s) failed HMAC-SHA256 verification.`
        );
      }
    } catch (err) {
      pushToast(
        "error",
        "HMAC Verification Failed",
        err instanceof Error ? err.message : "Could not run integrity sweep."
      );
    } finally {
      setVerifying(false);
    }
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white flex items-center gap-2.5" data-testid="page-heading">
          <ShieldCheck className="h-6 w-6 text-indigo-400" aria-hidden="true" />
          {t("page.governance.title")}</h1>
          <p className="text-sm text-slate-400">
            Cryptographically signed SOC2 / EU AI Act audit explorer and
            strictly non-punitive SPACE/DORA team metrics.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={verifying}
            onClick={() => void handleVerifySweep()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3 py-2 text-xs font-semibold text-emerald-200 hover:bg-emerald-500/25 disabled:opacity-50"
          >
            <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
            {verifying ? "Verifying..." : "Run HMAC Sweep"}
          </button>
          <a
            href={pvsApi.getAuditExportUrl("csv", resourceFilter || undefined)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800"
          >
            <Download className="h-3.5 w-3.5" aria-hidden="true" />
            Export CSV
          </a>
          <a
            href={pvsApi.getAuditExportUrl("json", resourceFilter || undefined)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800"
          >
            <Download className="h-3.5 w-3.5" aria-hidden="true" />
            Export JSON
          </a>
          <button
            type="button"
            onClick={() => void loadGovernance(resourceFilter)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
            Refresh
          </button>
        </div>
      </header>

      {/* OWASP LLM Top 10 (10/10) Posture + Interactive Cedar Policy Simulator */}
      <div className="grid gap-6 lg:grid-cols-12">
        <section
          data-testid="owasp-posture-grid"
          className="lg:col-span-7 pvs-card p-5 space-y-4"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-white flex items-center gap-2">
              <Lock className="h-4 w-4 text-emerald-400" aria-hidden="true" />
              OWASP LLM Top 10 Security Posture
            </h2>
            <div className="flex flex-wrap gap-1.5 text-[10px] font-mono">
              <span className="rounded-full bg-emerald-500/15 border border-emerald-500/35 px-2 py-0.5 text-emerald-300">
                OWASP {posture?.owasp_llm_coverage ?? "10/10"}
              </span>
              <span className="rounded-full bg-indigo-500/15 border border-indigo-500/35 px-2 py-0.5 text-indigo-300">
                Cedar {posture?.cedar_policy_sync ?? "25/25 (100%)"}
              </span>
            </div>
          </div>
          {posture && (
            <div className="text-[11px] text-slate-400">
              Sandbox Runtime:{" "}
              <span className="font-mono text-slate-200">
                {posture.zero_trust_sandbox}
              </span>
            </div>
          )}
          <div className="grid gap-2 sm:grid-cols-2 text-xs">
            {(posture?.controls ?? []).map((ctrl) => (
              <div
                key={ctrl.id}
                className="rounded-lg border border-slate-800 bg-slate-900/60 p-2.5 space-y-1"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono font-semibold text-indigo-300">
                    {ctrl.id} · {ctrl.name}
                  </span>
                  <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-mono text-emerald-300 uppercase">
                    {ctrl.status}
                  </span>
                </div>
                <div className="text-[11px] text-slate-400">{ctrl.control}</div>
              </div>
            ))}
          </div>
        </section>

        <form
          onSubmit={handleSimulateCedar}
          data-testid="cedar-policy-simulator"
          className="lg:col-span-5 pvs-card p-5 space-y-3 text-xs"
        >
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white">
              Cedar Policy Simulator (Live)
            </h2>
            <span className="font-mono text-[10px] text-slate-400">
              PolicyEngine.authorize()
            </span>
          </div>

          <div className="grid grid-cols-2 gap-2">
            <label className="block space-y-1">
              <span className="text-slate-300">Principal Role</span>
              <input
                className="pvs-input w-full px-2.5 py-1.5 font-mono"
                value={cedarInput.principal_role}
                onChange={(e) =>
                  setCedarInput((c) => ({
                    ...c,
                    principal_role: e.target.value,
                    principal_name: e.target.value,
                  }))
                }
              />
            </label>
            <label className="block space-y-1">
              <span className="text-slate-300">Trust Level</span>
              <select
                className="pvs-input w-full px-2.5 py-1.5"
                value={cedarInput.trust_level}
                onChange={(e) =>
                  setCedarInput((c) => ({
                    ...c,
                    trust_level: e.target.value as "low" | "medium" | "high",
                  }))
                }
              >
                <option value="low">low</option>
                <option value="medium">medium</option>
                <option value="high">high</option>
              </select>
            </label>
          </div>

          <div className="grid grid-cols-2 gap-2">
            <label className="block space-y-1">
              <span className="text-slate-300">Action</span>
              <input
                className="pvs-input w-full px-2.5 py-1.5 font-mono"
                value={cedarInput.action}
                onChange={(e) =>
                  setCedarInput((c) => ({ ...c, action: e.target.value }))
                }
              />
            </label>
            <label className="block space-y-1">
              <span className="text-slate-300">Resource / Tool</span>
              <input
                className="pvs-input w-full px-2.5 py-1.5 font-mono"
                value={cedarInput.resource}
                onChange={(e) =>
                  setCedarInput((c) => ({ ...c, resource: e.target.value }))
                }
              />
            </label>
          </div>

          <div className="grid grid-cols-3 gap-2">
            <label className="block space-y-1">
              <span className="text-slate-300">Environment</span>
              <select
                className="pvs-input w-full px-2 py-1.5"
                value={cedarInput.environment}
                onChange={(e) =>
                  setCedarInput((c) => ({ ...c, environment: e.target.value }))
                }
              >
                <option value="sandbox">sandbox</option>
                <option value="staging">staging</option>
                <option value="production">production</option>
              </select>
            </label>
            <label className="block space-y-1">
              <span className="text-slate-300">Iterations</span>
              <input
                type="number"
                min="0"
                max="50"
                className="pvs-input w-full px-2 py-1.5 font-mono"
                value={cedarInput.iteration_count}
                onChange={(e) =>
                  setCedarInput((c) => ({
                    ...c,
                    iteration_count: Number(e.target.value) || 0,
                  }))
                }
              />
            </label>
            <label className="block space-y-1">
              <span className="text-slate-300">Est. Cost ($)</span>
              <input
                type="number"
                step="0.5"
                min="0"
                className="pvs-input w-full px-2 py-1.5 font-mono"
                value={cedarInput.estimated_cost}
                onChange={(e) =>
                  setCedarInput((c) => ({
                    ...c,
                    estimated_cost: Number(e.target.value) || 0,
                  }))
                }
              />
            </label>
          </div>

          <label className="inline-flex items-center gap-2 text-slate-300 cursor-pointer">
            <input
              type="checkbox"
              checked={cedarInput.has_human_approval}
              onChange={(e) =>
                setCedarInput((c) => ({
                  ...c,
                  has_human_approval: e.target.checked,
                }))
              }
            />
            Human Approval (HITL Quorum) Present
          </label>

          <button
            type="submit"
            disabled={simulatingCedar}
            className="w-full inline-flex items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-2 font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" aria-hidden="true" />
            {simulatingCedar ? "Evaluating..." : "Evaluate Cedar Policy"}
          </button>

          {cedarResult && (
            <div
              data-testid="cedar-simulation-result"
              className={`rounded-lg border p-3 space-y-1 ${
                cedarResult.allowed
                  ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"
                  : "border-rose-500/40 bg-rose-500/10 text-rose-200"
              }`}
            >
              <div className="font-mono font-bold uppercase">
                Decision: {cedarResult.decision}
              </div>
              <div className="text-slate-200">{cedarResult.reason}</div>
              {cedarResult.policies_matched.length > 0 && (
                <div className="font-mono text-[10px] text-slate-300">
                  Matched: {cedarResult.policies_matched.join(", ")}
                </div>
              )}
            </div>
          )}
        </form>
      </div>

      {/* Aggregate SPACE / DORA Summary */}
      {devx && (
        <section className="pvs-card p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-white">
              SPACE & DORA Aggregate Posture
            </h2>
            <span className="rounded-full bg-emerald-500/15 border border-emerald-500/30 px-2.5 py-0.5 text-[11px] text-emerald-300">
              aggregate_only={String(devx.aggregate_only)} • Zero Individual Tracking
            </span>
          </div>

          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6 text-xs">
            {Object.entries(devx.space_scores ?? {}).map(([dim, score]) => (
              <div
                key={dim}
                className="rounded-lg border border-slate-800 bg-slate-900/70 p-3"
              >
                <div className="capitalize text-slate-400">{dim}</div>
                <div className="mt-1 text-lg font-bold text-white">
                  {typeof score === "number" ? score.toFixed(2) : String(score)}
                </div>
              </div>
            ))}
          </div>

          {devx.dora_metrics && (
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 text-xs pt-2 border-t border-slate-800/80">
              <div className="rounded-lg border border-slate-800 bg-slate-900/50 p-3">
                <div className="text-slate-400">Deploy Freq / Day</div>
                <div className="mt-1 font-mono text-base font-bold text-white">
                  {Number(
                    devx.dora_metrics.deployment_frequency_per_day ??
                      devx.dora_metrics.deployment_frequency ??
                      0
                  ).toFixed(2)}
                </div>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-900/50 p-3">
                <div className="text-slate-400">Lead Time p50</div>
                <div className="mt-1 font-mono text-base font-bold text-white">
                  {(
                    Number(devx.dora_metrics.lead_time_p50_seconds ?? 0) / 3600
                  ).toFixed(2)}
                  h
                </div>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-900/50 p-3">
                <div className="text-slate-400">Change Failure Rate</div>
                <div className="mt-1 font-mono text-base font-bold text-white">
                  {(
                    Number(devx.dora_metrics.change_failure_rate ?? 0) * 100
                  ).toFixed(1)}
                  %
                </div>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-900/50 p-3">
                <div className="text-slate-400">Accelerate Tier</div>
                <div className="mt-1 font-mono text-base font-bold text-indigo-300 capitalize">
                  {String(devx.dora_metrics.performance_tier ?? "baseline")}
                </div>
              </div>
            </div>
          )}
        </section>
      )}

      {/* Audit Log Explorer */}
      {loading && !audit ? (
        <TableSkeleton rows={5} />
      ) : (
        <section className="pvs-card overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-4 border-b border-[var(--pvs-border)]">
            <div className="flex items-center gap-3">
              <h2 className="text-sm font-semibold text-white">
                Immutable HMAC-SHA256 Audit Trail
              </h2>
              {audit &&
                (audit.integrity_verified ? (
                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 border border-emerald-500/40 px-2.5 py-0.5 text-xs text-emerald-200">
                    <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                    HMAC Chain Verified
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded-full bg-rose-500/20 border border-rose-500/40 px-2.5 py-0.5 text-xs text-rose-200">
                    <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" />
                    Tampered Events Detected ({audit.tampered_event_ids.length})
                  </span>
                ))}
            </div>
            <div className="flex items-center gap-2 text-xs">
              <select
                value={resourceFilter}
                onChange={(e) => setResourceFilter(e.target.value)}
                className="pvs-input px-2.5 py-1.5"
                aria-label="Filter by resource type"
              >
                <option value="">All resources</option>
                <option value="value_stream_run">value_stream_run</option>
                <option value="squad">squad</option>
                <option value="repository">repository</option>
                <option value="finops_budget_override">
                  finops_budget_override
                </option>
                <option value="github_pr">github_pr</option>
                <option value="jira_issue">jira_issue</option>
              </select>
            </div>
          </div>

          {error ? (
            <div role="alert" className="p-5 text-xs text-amber-200">
              {error}
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-900/70 text-slate-400 uppercase tracking-wider text-[11px]">
                  <tr>
                    <th className="px-5 py-3">Timestamp</th>
                    <th className="px-4 py-3">Actor</th>
                    <th className="px-4 py-3">Event Type</th>
                    <th className="px-4 py-3">Action</th>
                    <th className="px-4 py-3">Result</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/80">
                  {(audit?.events ?? []).map((ev, idx) => (
                    <tr
                      key={`${ev.event_id ?? idx}-${ev.timestamp}`}
                      className="hover:bg-slate-800/30"
                    >
                      <td className="px-5 py-2.5 text-slate-400 whitespace-nowrap">
                        {new Date(ev.timestamp).toLocaleString()}
                      </td>
                      <td className="px-4 py-2.5 font-mono text-slate-200">
                        {ev.user_id ?? "system"}
                      </td>
                      <td className="px-4 py-2.5 font-mono text-indigo-300">
                        {ev.event_type}
                      </td>
                      <td className="px-4 py-2.5 text-slate-300">{ev.action}</td>
                      <td className="px-4 py-2.5">
                        <span
                          className={`rounded px-2 py-0.5 font-medium ${
                            ev.result === "success"
                              ? "bg-emerald-500/15 text-emerald-300"
                              : "bg-rose-500/15 text-rose-300"
                          }`}
                        >
                          {ev.result}
                        </span>
                      </td>
                    </tr>
                  ))}
                  {!loading && (audit?.events?.length ?? 0) === 0 && (
                    <tr>
                      <td
                        colSpan={5}
                        className="px-5 py-8 text-center text-slate-400"
                      >
                        No audit events matched the current filter.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
