"use client";

import { useLocale } from "@/components/LocaleProvider";
import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { DollarSign, PlusCircle, RefreshCw, ShieldAlert } from "lucide-react";
import { FinOpsMeter } from "@/components/FinOpsMeter";
import { usePortalSession } from "@/components/PortalShell";
import { TableSkeleton } from "@/components/Skeleton";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type { FinOpsSummaryResponse, SquadRecord } from "@/lib/api/types";

export default function FinOpsPage() {
  const { t } = useLocale();
  const { sessionVersion } = usePortalSession();
  const { pushToast } = useToast();

  const [squads, setSquads] = useState<SquadRecord[]>([]);
  const [selectedSquad, setSelectedSquad] = useState<string>("");
  const [summary, setSummary] = useState<FinOpsSummaryResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [additionalUsd, setAdditionalUsd] = useState("100");
  const [ttlHours, setTtlHours] = useState("24");
  const [reason, setReason] = useState("");
  const [overrideResult, setOverrideResult] = useState<{
    ok: boolean;
    message: string;
  } | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const loadSummary = useCallback(async (squadOverride?: string) => {
    setLoading(true);
    setError(null);
    try {
      const [finRes, sqRes] = await Promise.allSettled([
        pvsApi.getFinOpsSummary(squadOverride || undefined, 50),
        pvsApi.listSquads(),
      ]);
      if (finRes.status === "fulfilled") {
        setSummary(finRes.value);
      } else {
        setError(
          finRes.reason instanceof Error
            ? finRes.reason.message
            : "Failed to load FinOps summary"
        );
      }
      if (sqRes.status === "fulfilled") {
        setSquads(sqRes.value.squads);
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSummary(selectedSquad);
  }, [loadSummary, selectedSquad, sessionVersion]);

  async function handleGrantOverride(e: React.FormEvent) {
    e.preventDefault();
    if (!summary?.budget.squad_id) return;
    setSubmitting(true);
    setOverrideResult(null);
    try {
      await pvsApi.grantFinOpsOverride(summary.budget.squad_id, {
        additional_usd: Number(additionalUsd),
        ttl_hours: Number(ttlHours),
        reason: reason.trim(),
      });
      setReason("");
      const msg = `Granted +$${Number(additionalUsd).toFixed(2)} temporary override for ${summary.budget.squad_id} (HMAC audited).`;
      setOverrideResult({ ok: true, message: msg });
      pushToast("success", "FinOps Override Granted", msg);
      await loadSummary(selectedSquad);
    } catch (err) {
      const msg =
        err instanceof Error
          ? err.message
          : "Override failed (requires platform_admin)";
      setOverrideResult({ ok: false, message: msg });
      pushToast("error", "FinOps Override Denied", msg);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white flex items-center gap-2.5" data-testid="page-heading">
          <DollarSign className="h-6 w-6 text-emerald-400" aria-hidden="true" />
          {t("page.finops.title")}</h1>
          <p className="text-sm text-slate-400">
            Real-time token & sandbox spend ledger with 80% soft alerts, 100% hard
            caps (HTTP 402), and audited Platform Admin overrides.
          </p>
        </div>
        <div className="flex items-center gap-2">
          {squads.length > 1 && (
            <select
              aria-label="Inspect squad budget"
              value={selectedSquad}
              onChange={(e) => setSelectedSquad(e.target.value)}
              className="pvs-input px-3 py-2 text-xs"
            >
              <option value="">Active Squad</option>
              {squads.map((sq) => (
                <option key={sq.squad_id} value={sq.squad_id}>
                  {sq.name} ({sq.squad_id})
                </option>
              ))}
            </select>
          )}
          <button
            type="button"
            onClick={() => void loadSummary(selectedSquad)}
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

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-rose-500/40 bg-rose-500/15 p-4 text-xs text-rose-200"
        >
          {error}
        </div>
      )}

      {loading && !summary ? (
        <TableSkeleton rows={4} />
      ) : (
        summary?.budget && <FinOpsMeter budget={summary.budget} />
      )}

      {/* Active Overrides Table */}
      {summary?.budget?.active_overrides &&
        summary.budget.active_overrides.length > 0 && (
          <section className="pvs-card overflow-hidden">
            <div className="px-5 py-3.5 border-b border-[var(--pvs-border)] flex items-center justify-between">
              <h2 className="text-sm font-semibold text-white">
                Active Temporary Overrides (
                {summary.budget.active_overrides.length})
              </h2>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-900/70 text-slate-400 uppercase tracking-wider text-[11px]">
                  <tr>
                    <th className="px-5 py-2.5">Override ID</th>
                    <th className="px-4 py-2.5">Granted By</th>
                    <th className="px-4 py-2.5">Additional USD</th>
                    <th className="px-4 py-2.5">Reason</th>
                    <th className="px-5 py-2.5">Expires At</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/80">
                  {summary.budget.active_overrides.map((ovr) => (
                    <tr key={ovr.override_id}>
                      <td className="px-5 py-2 font-mono text-indigo-300">
                        {ovr.override_id}
                      </td>
                      <td className="px-4 py-2 font-mono text-slate-200">
                        {ovr.granted_by}
                      </td>
                      <td className="px-4 py-2 font-mono text-emerald-300">
                        +${ovr.additional_usd.toFixed(2)}
                      </td>
                      <td className="px-4 py-2 text-slate-300">{ovr.reason}</td>
                      <td className="px-5 py-2 text-slate-400">
                        {new Date(ovr.expires_at).toLocaleString()}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}

      {/* Platform Admin Override Panel */}
      <section className="pvs-card p-5 space-y-4">
        <div className="flex items-center gap-2">
          <ShieldAlert className="h-4 w-4 text-indigo-400" aria-hidden="true" />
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
                <PlusCircle className="h-3.5 w-3.5" aria-hidden="true" />
                Grant
              </button>
            </div>
          </label>
        </form>

        {overrideResult && (
          <div
            role="alert"
            className={`rounded-md border px-3 py-2 text-xs ${
              overrideResult.ok
                ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-200"
                : "border-rose-500/40 bg-rose-500/15 text-rose-200"
            }`}
          >
            {overrideResult.message}
          </div>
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
                <th className="px-4 py-3">Tokens (In / Out / Cache)</th>
                <th className="px-4 py-3">Sandbox</th>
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
                    {entry.run_id ? (
                      <Link
                        href={`/runs/${entry.run_id}`}
                        className="text-indigo-300 hover:underline"
                      >
                        {entry.run_id}
                      </Link>
                    ) : (
                      "—"
                    )}{" "}
                    / {entry.stage_name || "general"}
                  </td>
                  <td className="px-4 py-2.5 text-slate-300">
                    {entry.provider} • {entry.model}
                  </td>
                  <td className="px-4 py-2.5 font-mono text-slate-400">
                    {entry.prompt_tokens} / {entry.completion_tokens} /{" "}
                    {entry.cache_read_tokens}
                  </td>
                  <td className="px-4 py-2.5 font-mono text-slate-400">
                    {entry.sandbox_seconds > 0
                      ? `${entry.sandbox_seconds.toFixed(1)}s`
                      : "—"}
                  </td>
                  <td className="px-5 py-2.5 text-right font-mono text-emerald-300">
                    ${entry.cost_usd.toFixed(5)}
                  </td>
                </tr>
              ))}
              {!loading && (summary?.recent_entries?.length ?? 0) === 0 && (
                <tr>
                  <td
                    colSpan={6}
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
