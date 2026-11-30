"use client";

import React, { useEffect, useState } from "react";
import { CheckCircle2, RefreshCw, ShieldAlert, ShieldCheck } from "lucide-react";
import { pvsApi } from "@/lib/api/client";
import type { AuditSearchResponse, DevXSummaryResponse } from "@/lib/api/types";

export default function GovernancePage() {
  const [audit, setAudit] = useState<AuditSearchResponse | null>(null);
  const [devx, setDevx] = useState<DevXSummaryResponse | null>(null);
  const [resourceFilter, setResourceFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  async function loadGovernance() {
    setLoading(true);
    setError(null);
    try {
      const [auditRes, devxRes] = await Promise.allSettled([
        pvsApi.searchAuditLogs({
          resource_type: resourceFilter || undefined,
          limit: 50,
        }),
        pvsApi.getDevXSummary(),
      ]);
      if (auditRes.status === "fulfilled") setAudit(auditRes.value);
      else
        setError(
          auditRes.reason instanceof Error
            ? auditRes.reason.message
            : "Audit log query requires audit:read or audit:self"
        );
      if (devxRes.status === "fulfilled") setDevx(devxRes.value);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadGovernance();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white flex items-center gap-2.5">
            <ShieldCheck className="h-6 w-6 text-indigo-400" />
            Governance, HMAC Audit & Aggregate DevX
          </h1>
          <p className="text-sm text-slate-400">
            Cryptographically signed SOC2 / EU AI Act audit explorer and
            strictly non-punitive SPACE/DORA team metrics.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadGovernance()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Verify & Refresh
        </button>
      </header>

      {/* Aggregate SPACE / DORA Summary */}
      {devx && (
        <section className="pvs-card p-5 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white">
              SPACE & DORA Aggregate Posture
            </h2>
            <span className="rounded-full bg-emerald-500/15 border border-emerald-500/30 px-2.5 py-0.5 text-[11px] text-emerald-300">
              aggregate_only={String(devx.aggregate_only)} • Zero Individual Tracking
            </span>
          </div>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-5 text-xs">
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
        </section>
      )}

      {/* Audit Log Explorer */}
      <section className="pvs-card overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-4 border-b border-[var(--pvs-border)]">
          <div className="flex items-center gap-3">
            <h2 className="text-sm font-semibold text-white">
              Immutable HMAC-SHA256 Audit Trail
            </h2>
            {audit &&
              (audit.integrity_verified ? (
                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 border border-emerald-500/40 px-2.5 py-0.5 text-xs text-emerald-200">
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  HMAC Chain Verified
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 rounded-full bg-rose-500/20 border border-rose-500/40 px-2.5 py-0.5 text-xs text-rose-200">
                  <ShieldAlert className="h-3.5 w-3.5" />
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
              <option value="finops_budget">finops_budget</option>
            </select>
            <button
              type="button"
              onClick={() => void loadGovernance()}
              className="rounded-lg bg-indigo-600 px-3 py-1.5 font-semibold text-white hover:bg-indigo-500"
            >
              Filter
            </button>
          </div>
        </div>

        {error ? (
          <div className="p-5 text-xs text-amber-200">{error}</div>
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
    </div>
  );
}
