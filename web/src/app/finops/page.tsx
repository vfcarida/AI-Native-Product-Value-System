"use client";

import React, { useEffect, useState } from "react";
import { DollarSign, PlusCircle, RefreshCw, ShieldAlert } from "lucide-react";
import { FinOpsMeter } from "@/components/FinOpsMeter";
import { pvsApi } from "@/lib/api/client";
import type { FinOpsSummaryResponse } from "@/lib/api/types";

export default function FinOpsPage() {
  const [summary, setSummary] = useState<FinOpsSummaryResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [additionalUsd, setAdditionalUsd] = useState("100");
  const [ttlHours, setTtlHours] = useState("24");
  const [reason, setReason] = useState("");
  const [overrideFeedback, setOverrideFeedback] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function loadSummary() {
    setLoading(true);
    setError(null);
    try {
      const res = await pvsApi.getFinOpsSummary(undefined, 50);
      setSummary(res);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load FinOps summary"
      );
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadSummary();
  }, []);

  async function handleGrantOverride(e: React.FormEvent) {
    e.preventDefault();
    if (!summary?.budget.squad_id) return;
    setSubmitting(true);
    setOverrideFeedback(null);
    try {
      await pvsApi.grantFinOpsOverride(summary.budget.squad_id, {
        additional_usd: Number(additionalUsd),
        ttl_hours: Number(ttlHours),
        reason: reason.trim(),
      });
      setReason("");
      setOverrideFeedback(
        "Temporary budget override granted and recorded in HMAC audit trail."
      );
      await loadSummary();
    } catch (err) {
      setOverrideFeedback(
        err instanceof Error ? err.message : "Override failed (requires platform_admin)"
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white flex items-center gap-2.5">
            <DollarSign className="h-6 w-6 text-emerald-400" />
            Distributed FinOps & Squad Chargeback
          </h1>
          <p className="text-sm text-slate-400">
            Real-time token & sandbox spend ledger with 80% soft alerts, 100% hard
            caps (HTTP 402), and audited Platform Admin overrides.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadSummary()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </header>

      {error && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/15 p-4 text-xs text-rose-200">
          {error}
        </div>
      )}

      {summary?.budget && <FinOpsMeter budget={summary.budget} />}

      {/* Platform Admin Override Panel */}
      <section className="pvs-card p-5 space-y-4">
        <div className="flex items-center gap-2">
          <ShieldAlert className="h-4 w-4 text-indigo-400" />
          <h2 className="text-sm font-semibold text-white">
            Grant Temporary Budget Override (platform_admin only)
          </h2>
        </div>

        <form
          onSubmit={handleGrantOverride}
          className="grid grid-cols-1 gap-3 md:grid-cols-4 items-end text-xs"
        >
          <label className="space-y-1">
            <span className="text-slate-300">Additional USD</span>
            <input
              type="number"
              min="1"
              step="1"
              className="pvs-input w-full px-3 py-2"
              value={additionalUsd}
              onChange={(e) => setAdditionalUsd(e.target.value)}
              required
            />
          </label>
          <label className="space-y-1">
            <span className="text-slate-300">TTL (Hours)</span>
            <input
              type="number"
              min="1"
              max="720"
              className="pvs-input w-full px-3 py-2"
              value={ttlHours}
              onChange={(e) => setTtlHours(e.target.value)}
              required
            />
          </label>
          <label className="space-y-1 md:col-span-2">
            <span className="text-slate-300">Audit Reason *</span>
            <div className="flex gap-2">
              <input
                type="text"
                minLength={3}
                className="pvs-input flex-1 px-3 py-2"
                placeholder="Incident hotfix or Q4 migration sprint..."
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                required
              />
              <button
                type="submit"
                disabled={submitting || !summary?.budget}
                className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
              >
                <PlusCircle className="h-3.5 w-3.5" />
                Grant
              </button>
            </div>
          </label>
        </form>

        {overrideFeedback && (
          <p className="text-xs text-indigo-300">{overrideFeedback}</p>
        )}
      </section>

      {/* Spend Ledger Table */}
      <section className="pvs-card overflow-hidden">
        <div className="px-5 py-4 border-b border-[var(--pvs-border)] flex justify-between items-center">
          <h2 className="text-sm font-semibold text-white">
            Recent Budget Ledger Entries
          </h2>
          <span className="text-xs text-slate-400">
            {summary?.recent_entries_count ?? 0} entries
          </span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-900/70 text-slate-400 uppercase tracking-wider text-[11px]">
              <tr>
                <th className="px-5 py-3">Timestamp</th>
                <th className="px-4 py-3">Run / Stage</th>
                <th className="px-4 py-3">Provider / Model</th>
                <th className="px-4 py-3">Tokens (Prompt / Out / Cache)</th>
                <th className="px-5 py-3 text-right">Cost USD</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/80">
              {(summary?.recent_entries ?? []).map((entry) => (
                <tr key={entry.entry_id} className="hover:bg-slate-800/30">
                  <td className="px-5 py-2.5 text-slate-400">
                    {new Date(entry.created_at).toLocaleString()}
                  </td>
                  <td className="px-4 py-2.5 font-mono text-slate-200">
                    {entry.run_id || "—"} / {entry.stage_name || "general"}
                  </td>
                  <td className="px-4 py-2.5 text-slate-300">
                    {entry.provider} • {entry.model}
                  </td>
                  <td className="px-4 py-2.5 font-mono text-slate-400">
                    {entry.prompt_tokens} / {entry.completion_tokens} /{" "}
                    {entry.cache_read_tokens}
                  </td>
                  <td className="px-5 py-2.5 text-right font-mono text-emerald-300">
                    ${entry.cost_usd.toFixed(5)}
                  </td>
                </tr>
              ))}
              {!loading && (summary?.recent_entries?.length ?? 0) === 0 && (
                <tr>
                  <td
                    colSpan={5}
                    className="px-5 py-8 text-center text-slate-400"
                  >
                    No spend entries recorded yet for this squad.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
