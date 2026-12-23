"use client";

import { useLocale } from "@/components/LocaleProvider";
import React, { useCallback, useEffect, useState } from "react";
import {
  BarChart3,
  Flag,
  History,
  Play,
  PlusCircle,
  RefreshCw,
  Search,
  Sliders,
  Trash2,
} from "lucide-react";
import { usePortalSession } from "@/components/PortalShell";
import { TableSkeleton } from "@/components/Skeleton";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type {
  FeatureFlagAnalyticsResponse,
  FeatureFlagAuditEntry,
  FeatureFlagEvaluationResult,
  FeatureFlagRecord,
} from "@/lib/api/types";

export default function FeatureFlagsPage() {
  const { t } = useLocale();
  const { sessionVersion } = usePortalSession();
  const { pushToast } = useToast();

  const [flags, setFlags] = useState<FeatureFlagRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [enabledFilter, setEnabledFilter] = useState<"all" | "enabled" | "disabled">("all");
  const [autoRefresh, setAutoRefresh] = useState(false);

  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [analytics, setAnalytics] = useState<FeatureFlagAnalyticsResponse | null>(null);
  const [auditEntries, setAuditEntries] = useState<FeatureFlagAuditEntry[]>([]);
  const [evalUserId, setEvalUserId] = useState("user-demo-1");
  const [evalAttrsJson, setEvalAttrsJson] = useState('{"tier": "enterprise"}');
  const [evalResult, setEvalResult] = useState<FeatureFlagEvaluationResult | null>(null);

  const [showCreate, setShowCreate] = useState(false);
  const [newKey, setNewKey] = useState("");
  const [newName, setNewName] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [newRollout, setNewRollout] = useState(25);
  const [newEnabled, setNewEnabled] = useState(true);
  const [newTags, setNewTags] = useState("progressive-delivery");
  const [creating, setCreating] = useState(false);

  const loadFlags = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const enabledParam =
        enabledFilter === "all" ? undefined : enabledFilter === "enabled";
      const list = await pvsApi.listFlags({
        search: search.trim() || undefined,
        enabled: enabledParam,
      });
      setFlags(list);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load feature flags");
    } finally {
      setLoading(false);
    }
  }, [enabledFilter, search]);

  const loadInspector = useCallback(async (flagKey: string) => {
    setEvalResult(null);
    const [anRes, auRes] = await Promise.allSettled([
      pvsApi.getFlagAnalytics(flagKey),
      pvsApi.getFlagAudit(flagKey, 25),
    ]);
    setAnalytics(anRes.status === "fulfilled" ? anRes.value : null);
    setAuditEntries(auRes.status === "fulfilled" ? auRes.value.audit_log : []);
  }, []);

  useEffect(() => {
    void loadFlags();
  }, [loadFlags, sessionVersion]);

  useEffect(() => {
    if (!selectedKey) return;
    void loadInspector(selectedKey);
  }, [selectedKey, loadInspector]);

  useEffect(() => {
    if (!autoRefresh) return;
    const id = window.setInterval(() => {
      void loadFlags();
    }, 10000);
    return () => window.clearInterval(id);
  }, [autoRefresh, loadFlags]);

  async function handleCreateFlag(e: React.FormEvent) {
    e.preventDefault();
    if (!newKey.trim() || !newName.trim()) return;
    setCreating(true);
    try {
      const created = await pvsApi.createFlag({
        key: newKey.trim().toLowerCase(),
        name: newName.trim(),
        description: newDesc.trim() || undefined,
        flag_type: "percentage",
        enabled: newEnabled,
        rollout_percentage: newRollout,
        tags: newTags
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean),
        reason: "Created via PVS Control Plane Portal",
      });
      pushToast("success", "Feature Flag Created", `Flag '${created.key}' registered.`);
      setNewKey("");
      setNewName("");
      setNewDesc("");
      setShowCreate(false);
      setSelectedKey(created.key);
      await loadFlags();
    } catch (err) {
      pushToast(
        "error",
        "Create Flag Failed",
        err instanceof Error ? err.message : "Unable to create feature flag"
      );
    } finally {
      setCreating(false);
    }
  }

  async function handleToggle(flag: FeatureFlagRecord) {
    try {
      const res = await pvsApi.toggleFlag(
        flag.key,
        !flag.enabled,
        "Toggled via PVS Portal"
      );
      pushToast(
        "success",
        "Flag Updated",
        `${flag.key} is now ${res.enabled ? "ENABLED" : "DISABLED"}.`
      );
      await loadFlags();
      if (selectedKey === flag.key) {
        await loadInspector(flag.key);
      }
    } catch (err) {
      pushToast(
        "error",
        "Toggle Failed",
        err instanceof Error ? err.message : "Unable to toggle feature flag"
      );
    }
  }

  async function handleRolloutUpdate(flagKey: string, rolloutPercentage: number) {
    try {
      await pvsApi.updateFlag(flagKey, {
        rollout_percentage: rolloutPercentage,
        reason: `Rollout adjusted to ${rolloutPercentage}% via PVS Portal`,
      });
      pushToast("success", "Rollout Updated", `${flagKey} rollout set to ${rolloutPercentage}%.`);
      await loadFlags();
      if (selectedKey === flagKey) {
        await loadInspector(flagKey);
      }
    } catch (err) {
      pushToast(
        "error",
        "Rollout Update Failed",
        err instanceof Error ? err.message : "Unable to update rollout"
      );
    }
  }

  async function handleDelete(flagKey: string) {
    try {
      await pvsApi.deleteFlag(flagKey, "Deleted via PVS Portal");
      pushToast("success", "Flag Deleted", `Removed '${flagKey}'.`);
      if (selectedKey === flagKey) setSelectedKey(null);
      await loadFlags();
    } catch (err) {
      pushToast(
        "error",
        "Delete Failed",
        err instanceof Error ? err.message : "Unable to delete flag"
      );
    }
  }

  async function handleEvaluate(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedKey || !evalUserId.trim()) return;
    try {
      const attrs = evalAttrsJson.trim()
        ? (JSON.parse(evalAttrsJson) as Record<string, unknown>)
        : undefined;
      const res = await pvsApi.evaluateFlag(selectedKey, evalUserId.trim(), attrs, true);
      setEvalResult(res);
      await loadInspector(selectedKey);
    } catch (err) {
      pushToast(
        "error",
        "Evaluation Failed",
        err instanceof Error ? err.message : "Check JSON attributes and try again"
      );
    }
  }

  const selectedFlag = flags.find((f) => f.key === selectedKey) ?? null;

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white flex items-center gap-2.5" data-testid="page-heading">
          <Flag className="h-6 w-6 text-indigo-400" aria-hidden="true" />
          {t("page.flags.title")}</h1>
          <p className="text-sm text-slate-400">
            Authenticated via HttpOnly BFF session cookie (/api/v1/flags) with HMAC
            audit trail, percentage rollouts, and instant kill switches.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setAutoRefresh((v) => !v)}
            className={`rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
              autoRefresh
                ? "border-emerald-500/50 bg-emerald-500/10 text-emerald-300"
                : "border-[var(--pvs-border)] text-slate-300 hover:bg-slate-800/60"
            }`}
          >
            Auto-refresh: {autoRefresh ? "ON" : "OFF"}
          </button>
          <button
            type="button"
            onClick={() => void loadFlags()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--pvs-border)] px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800/60"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Refresh
          </button>
          <button
            type="button"
            onClick={() => setShowCreate((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-indigo-500"
          >
            <PlusCircle className="h-3.5 w-3.5" aria-hidden="true" />
            New Flag
          </button>
        </div>
      </header>

      {showCreate && (
        <form
          onSubmit={handleCreateFlag}
          className="rounded-xl border border-[var(--pvs-border)] bg-[var(--pvs-surface)] p-5 space-y-4"
        >
          <div className="text-sm font-semibold text-white">Create Feature Flag</div>
          <div className="grid gap-4 md:grid-cols-3">
            <label className="space-y-1 text-xs text-slate-300">
              <span>Flag Key (snake_case / kebab-case)</span>
              <input
                type="text"
                required
                value={newKey}
                onChange={(e) => setNewKey(e.target.value)}
                placeholder="adaptive_model_routing"
                className="w-full rounded-lg border border-[var(--pvs-border)] bg-slate-900/70 px-3 py-2 text-sm text-white"
              />
            </label>
            <label className="space-y-1 text-xs text-slate-300">
              <span>Display Name</span>
              <input
                type="text"
                required
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                placeholder="Adaptive Model Routing"
                className="w-full rounded-lg border border-[var(--pvs-border)] bg-slate-900/70 px-3 py-2 text-sm text-white"
              />
            </label>
            <label className="space-y-1 text-xs text-slate-300">
              <span>Rollout Percentage ({newRollout}%)</span>
              <input
                type="range"
                min={0}
                max={100}
                value={newRollout}
                onChange={(e) => setNewRollout(Number(e.target.value))}
                className="w-full accent-indigo-500 mt-2"
              />
            </label>
          </div>
          <div className="grid gap-4 md:grid-cols-2">
            <label className="space-y-1 text-xs text-slate-300">
              <span>Description</span>
              <input
                type="text"
                value={newDesc}
                onChange={(e) => setNewDesc(e.target.value)}
                placeholder="Gradual canary rollout for ModelGateway Pareto routing"
                className="w-full rounded-lg border border-[var(--pvs-border)] bg-slate-900/70 px-3 py-2 text-sm text-white"
              />
            </label>
            <label className="space-y-1 text-xs text-slate-300">
              <span>Tags (comma-separated)</span>
              <input
                type="text"
                value={newTags}
                onChange={(e) => setNewTags(e.target.value)}
                className="w-full rounded-lg border border-[var(--pvs-border)] bg-slate-900/70 px-3 py-2 text-sm text-white"
              />
            </label>
          </div>
          <div className="flex items-center justify-between">
            <label className="inline-flex items-center gap-2 text-xs text-slate-300">
              <input
                type="checkbox"
                checked={newEnabled}
                onChange={(e) => setNewEnabled(e.target.checked)}
                className="rounded border-slate-600"
              />
              Enable immediately
            </label>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setShowCreate(false)}
                className="rounded-lg border border-[var(--pvs-border)] px-3 py-1.5 text-xs text-slate-300"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={creating}
                className="rounded-lg bg-indigo-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
              >
                {creating ? "Creating..." : "Create Flag"}
              </button>
            </div>
          </div>
        </form>
      )}

      <div className="flex flex-wrap items-center gap-3">
        <div className="relative flex-1 min-w-[220px]">
          <Search
            className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400"
            aria-hidden="true"
          />
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search flags by key or name..."
            className="w-full rounded-lg border border-[var(--pvs-border)] bg-[var(--pvs-surface)] py-2 pl-9 pr-3 text-sm text-white"
          />
        </div>
        <select
          aria-label="Filter by enabled status"
          value={enabledFilter}
          onChange={(e) =>
            setEnabledFilter(e.target.value as "all" | "enabled" | "disabled")
          }
          className="rounded-lg border border-[var(--pvs-border)] bg-[var(--pvs-surface)] px-3 py-2 text-sm text-white"
        >
          <option value="all">All Statuses</option>
          <option value="enabled">Enabled</option>
          <option value="disabled">Disabled</option>
        </select>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-4 text-sm text-rose-200">
          {error}
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        <section className="lg:col-span-2 rounded-xl border border-[var(--pvs-border)] bg-[var(--pvs-surface)] overflow-hidden">
          {loading ? (
            <div className="p-4">
              <TableSkeleton rows={4} />
            </div>
          ) : flags.length === 0 ? (
            <div className="p-8 text-center text-sm text-slate-400">
              No feature flags registered yet. Click &ldquo;New Flag&rdquo; to create one.
            </div>
          ) : (
            <ul className="divide-y divide-[var(--pvs-border)]">
              {flags.map((flag) => {
                const isSelected = flag.key === selectedKey;
                return (
                  <li
                    key={flag.key}
                    className={`p-4 transition ${
                      isSelected ? "bg-indigo-500/10" : "hover:bg-slate-800/40"
                    }`}
                  >
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <button
                        type="button"
                        onClick={() => setSelectedKey(flag.key)}
                        className="text-left space-y-1 flex-1"
                      >
                        <div className="flex items-center gap-2">
                          <span className="font-mono text-sm font-semibold text-white">
                            {flag.key}
                          </span>
                          <span
                            className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                              flag.enabled
                                ? "bg-emerald-500/15 text-emerald-300"
                                : "bg-slate-700/60 text-slate-400"
                            }`}
                          >
                            {flag.enabled ? "ON" : "OFF"}
                          </span>
                        </div>
                        <div className="text-xs text-slate-300">{flag.name}</div>
                        {flag.description && (
                          <p className="text-xs text-slate-400">{flag.description}</p>
                        )}
                      </button>

                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => void handleToggle(flag)}
                          className={`rounded-lg px-3 py-1 text-xs font-semibold ${
                            flag.enabled
                              ? "bg-amber-500/15 text-amber-300 hover:bg-amber-500/25"
                              : "bg-emerald-500/15 text-emerald-300 hover:bg-emerald-500/25"
                          }`}
                        >
                          {flag.enabled ? "Disable" : "Enable"}
                        </button>
                        <button
                          type="button"
                          aria-label={`Delete ${flag.key}`}
                          onClick={() => void handleDelete(flag.key)}
                          className="rounded-lg border border-rose-500/30 p-1.5 text-rose-300 hover:bg-rose-500/15"
                        >
                          <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                        </button>
                      </div>
                    </div>

                    <div className="mt-3 flex flex-wrap items-center gap-3">
                      <Sliders className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
                      <span className="text-xs text-slate-400">
                        Rollout: {Math.round(flag.rollout_percentage)}%
                      </span>
                      <div className="flex gap-1">
                        {[0, 10, 25, 50, 100].map((pct) => (
                          <button
                            key={pct}
                            type="button"
                            onClick={() => void handleRolloutUpdate(flag.key, pct)}
                            className={`rounded px-2 py-0.5 text-[11px] font-medium ${
                              Math.round(flag.rollout_percentage) === pct
                                ? "bg-indigo-600 text-white"
                                : "bg-slate-800 text-slate-300 hover:bg-slate-700"
                            }`}
                          >
                            {pct}%
                          </button>
                        ))}
                      </div>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        <aside className="rounded-xl border border-[var(--pvs-border)] bg-[var(--pvs-surface)] p-5 space-y-5">
          {!selectedFlag ? (
            <div className="text-sm text-slate-400">
              Select a feature flag to inspect live evaluation, analytics, and HMAC audit
              history.
            </div>
          ) : (
            <>
              <div>
                <h2 className="text-sm font-semibold text-white font-mono">
                  {selectedFlag.key}
                </h2>
                <p className="text-xs text-slate-400">{selectedFlag.name}</p>
              </div>

              <form onSubmit={handleEvaluate} className="space-y-2.5">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-200">
                  <Play className="h-3.5 w-3.5 text-indigo-400" aria-hidden="true" />
                  Live Evaluator
                </div>
                <input
                  type="text"
                  value={evalUserId}
                  onChange={(e) => setEvalUserId(e.target.value)}
                  placeholder="user_id"
                  className="w-full rounded-lg border border-[var(--pvs-border)] bg-slate-900/70 px-2.5 py-1.5 text-xs text-white"
                />
                <textarea
                  rows={2}
                  value={evalAttrsJson}
                  onChange={(e) => setEvalAttrsJson(e.target.value)}
                  className="w-full rounded-lg border border-[var(--pvs-border)] bg-slate-900/70 px-2.5 py-1.5 font-mono text-xs text-white"
                />
                <button
                  type="submit"
                  className="w-full rounded-lg bg-indigo-600 py-1.5 text-xs font-semibold text-white hover:bg-indigo-500"
                >
                  Evaluate
                </button>
                {evalResult && (
                  <div className="rounded-lg border border-[var(--pvs-border)] bg-slate-900/60 p-2.5 text-xs space-y-1">
                    <div className="font-semibold text-white">
                      Result: {evalResult.enabled ? "ENABLED" : "DISABLED"}
                    </div>
                    <div className="text-slate-400">
                      Variant: {evalResult.variant ?? "default"} · Reason: {evalResult.reason}
                    </div>
                  </div>
                )}
              </form>

              <div className="space-y-2">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-200">
                  <BarChart3 className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                  Analytics
                </div>
                <div className="rounded-lg border border-[var(--pvs-border)] bg-slate-900/50 p-3 text-xs text-slate-300">
                  Total evaluations: {analytics?.total_evaluations ?? 0}
                </div>
              </div>

              <div className="space-y-2">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-200">
                  <History className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
                  Recent Audit Trail ({auditEntries.length})
                </div>
                <ul className="space-y-1.5 max-h-48 overflow-y-auto text-xs">
                  {auditEntries.length === 0 ? (
                    <li className="text-slate-500">No audit entries recorded.</li>
                  ) : (
                    auditEntries.slice(0, 10).map((entry, idx) => (
                      <li
                        key={`${entry.action}-${idx}`}
                        className="rounded border border-[var(--pvs-border)] bg-slate-900/40 px-2.5 py-1.5 text-slate-300"
                      >
                        <span className="font-semibold text-white">{entry.action}</span>{" "}
                        <span className="text-slate-400">
                          by {entry.changed_by ?? "system"}
                        </span>
                      </li>
                    ))
                  )}
                </ul>
              </div>
            </>
          )}
        </aside>
      </div>
    </div>
  );
}
