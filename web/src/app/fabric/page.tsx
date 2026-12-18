"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  Cpu,
  GitCommit,
  Network,
  RefreshCw,
  Search,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import { usePortalSession } from "@/components/PortalShell";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type {
  BlastRadiusResponse,
  ContextGraphQueryResponse,
  FabricConfigResponse,
  GreenLaneEvaluateResponse,
} from "@/lib/api/types";

export default function AIFabricPage() {
  const { sessionVersion } = usePortalSession();
  const { pushToast } = useToast();

  const [config, setConfig] = useState<FabricConfigResponse | null>(null);
  const [loadingConfig, setLoadingConfig] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [graphQuery, setGraphQuery] = useState("gateway");
  const [graphResult, setGraphResult] = useState<ContextGraphQueryResponse | null>(null);
  const [indexing, setIndexing] = useState(false);

  const [blastFiles, setBlastFiles] = useState(
    "src/product_value_system/fabric/green_lane.py"
  );
  const [blastResult, setBlastResult] = useState<BlastRadiusResponse | null>(null);

  const [glForm, setGlForm] = useState({
    repo: "acme/payments-service",
    pr_number: 101,
    commit_sha: "a1b2c3d4e5f6",
    ci_passed: true,
    changed_lines: 85,
    repo_tier: "tier-2",
  });
  const [glResult, setGlResult] = useState<GreenLaneEvaluateResponse | null>(null);

  const loadConfig = useCallback(async () => {
    setLoadingConfig(true);
    setError(null);
    try {
      const cfg = await pvsApi.getFabricConfig();
      setConfig(cfg);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load AI Fabric configuration"
      );
    } finally {
      setLoadingConfig(false);
    }
  }, []);

  useEffect(() => {
    void loadConfig();
  }, [loadConfig, sessionVersion]);

  async function handleIndexGraph() {
    setIndexing(true);
    try {
      const res = await pvsApi.indexContextGraph();
      pushToast(
        "success",
        "Context Graph indexed",
        `Tenant ${res.tenant_id}: indexed ${String(res.index_summary.nodes_indexed ?? 0)} nodes.`
      );
    } catch (err) {
      pushToast(
        "error",
        "Context indexing failed",
        err instanceof Error ? err.message : "Could not index repository"
      );
    } finally {
      setIndexing(false);
    }
  }

  async function handleQueryGraph(e: React.FormEvent) {
    e.preventDefault();
    try {
      const res = await pvsApi.queryContextGraph(graphQuery, 2000);
      setGraphResult(res);
    } catch (err) {
      pushToast(
        "error",
        "Context query failed",
        err instanceof Error ? err.message : "Query error"
      );
    }
  }

  async function handleBlastRadius(e: React.FormEvent) {
    e.preventDefault();
    const files = blastFiles
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    if (files.length === 0) return;
    try {
      const res = await pvsApi.computeBlastRadius(files, 2);
      setBlastResult(res);
    } catch (err) {
      pushToast(
        "error",
        "Blast radius failed",
        err instanceof Error ? err.message : "Analysis error"
      );
    }
  }

  async function handleEvaluateGreenLane(e: React.FormEvent) {
    e.preventDefault();
    try {
      const res = await pvsApi.evaluateGreenLane({
        ...glForm,
        changed_files: blastFiles
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
      });
      setGlResult(res);
    } catch (err) {
      pushToast(
        "error",
        "Green Lane evaluation failed",
        err instanceof Error ? err.message : "Evaluation error"
      );
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white flex items-center gap-2.5">
            <Cpu className="h-6 w-6 text-indigo-400" aria-hidden="true" />
            AI Fabric & Nested Factory Loops
          </h1>
          <p className="text-sm text-slate-400 mt-1">
            Factory Config as Code, Engineering Context Graph, Blast Radius, and
            Commit-SHA-Bound Green Lane Governance (v5.0).
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void loadConfig()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Refresh Config
          </button>
          <button
            type="button"
            disabled={indexing}
            onClick={() => void handleIndexGraph()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            <Network className="h-3.5 w-3.5" aria-hidden="true" />
            {indexing ? "Indexing..." : "Index Context Graph"}
          </button>
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-rose-500/40 bg-rose-500/15 p-3 text-xs text-rose-200"
        >
          {error}
        </div>
      )}

      {/* Factory Config as Code Summary */}
      <section className="pvs-card p-5 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-white flex items-center gap-2">
            <Sparkles className="h-4 w-4 text-indigo-400" aria-hidden="true" />
            Factory Config as Code (.pvs/ & AGENTS.md)
          </h2>
          {config && (
            <span className="rounded bg-indigo-500/20 px-2 py-0.5 text-xs font-mono text-indigo-300">
              budget {config.budget_tier} · max_auto_fixes={config.max_auto_fixes}
            </span>
          )}
        </div>

        {loadingConfig ? (
          <p className="text-xs text-slate-400">Loading repository config...</p>
        ) : config ? (
          <div className="grid gap-4 md:grid-cols-3 text-xs">
            <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-3 space-y-1.5">
              <div className="font-semibold text-slate-200">
                Validation Checks ({config.validation_checks.length})
              </div>
              {config.validation_checks.map((chk) => (
                <div key={chk.name} className="text-slate-400 font-mono truncate">
                  {chk.name} {chk.fix_command ? "(auto-fix)" : ""}
                </div>
              ))}
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-3 space-y-1.5">
              <div className="font-semibold text-slate-200">
                Team Review Rules ({config.review_rules.length})
              </div>
              {config.review_rules.map((r) => (
                <div key={r.rule_id} className="text-slate-400 truncate">
                  <span className="font-mono text-amber-300">[{r.severity}]</span>{" "}
                  {r.rule_id}
                </div>
              ))}
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-3 space-y-1.5">
              <div className="font-semibold text-slate-200">
                Procedural Skills ({config.skills.length})
              </div>
              {config.skills.map((sk) => (
                <div key={sk.name} className="text-slate-400 truncate">
                  <span className="font-mono text-emerald-300">{sk.name}</span> —{" "}
                  {sk.description}
                </div>
              ))}
            </div>
          </div>
        ) : (
          <p className="text-xs text-slate-400">Sign in to inspect repository config.</p>
        )}
      </section>

      {/* Context Graph Query & Blast Radius */}
      <div className="grid gap-6 lg:grid-cols-2">
        <section className="pvs-card p-5 space-y-4">
          <h2 className="text-sm font-semibold text-white flex items-center gap-2">
            <Search className="h-4 w-4 text-indigo-400" aria-hidden="true" />
            Engineering Context Graph Query
          </h2>
          <form onSubmit={handleQueryGraph} className="flex gap-2">
            <input
              aria-label="Context graph query"
              className="pvs-input flex-1 px-3 py-2 text-xs"
              value={graphQuery}
              onChange={(e) => setGraphQuery(e.target.value)}
              placeholder="Query symbols, ADRs, services, or modules..."
            />
            <button
              type="submit"
              className="rounded-lg bg-indigo-600 px-3 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
            >
              Search
            </button>
          </form>
          {graphResult && (
            <div className="space-y-2 text-xs">
              <div className="text-slate-400">
                {graphResult.node_count} nodes · {graphResult.edge_count} edges · ~
                {graphResult.estimated_tokens} tokens ({graphResult.token_savings_pct}% saved)
              </div>
              <div className="max-h-48 overflow-y-auto space-y-1">
                {graphResult.nodes.map((n) => (
                  <div
                    key={n.node_id}
                    className="rounded border border-slate-800 bg-slate-900/60 px-2.5 py-1.5"
                  >
                    <span className="font-mono text-indigo-300">[{n.node_type}]</span>{" "}
                    <span className="font-semibold text-slate-200">{n.name}</span>{" "}
                    <span className="text-slate-400">{n.path}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </section>

        <section className="pvs-card p-5 space-y-4">
          <h2 className="text-sm font-semibold text-white flex items-center gap-2">
            <Network className="h-4 w-4 text-amber-400" aria-hidden="true" />
            Change Blast Radius Analyzer
          </h2>
          <form onSubmit={handleBlastRadius} className="flex gap-2">
            <input
              aria-label="Changed files CSV"
              className="pvs-input flex-1 px-3 py-2 text-xs font-mono"
              value={blastFiles}
              onChange={(e) => setBlastFiles(e.target.value)}
              placeholder="Comma-separated repo-relative paths..."
            />
            <button
              type="submit"
              className="rounded-lg bg-amber-600 px-3 py-2 text-xs font-semibold text-white hover:bg-amber-500"
            >
              Analyze
            </button>
          </form>
          {blastResult && (
            <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-3 text-xs space-y-1.5">
              <div className="flex items-center justify-between">
                <span className="text-slate-300 font-semibold">
                  Risk Tier:{" "}
                  <span className="uppercase font-mono text-amber-300">
                    {blastResult.risk_tier}
                  </span>
                </span>
                <span className="font-mono text-slate-400">
                  score {blastResult.blast_radius_score}/100
                </span>
              </div>
              <div className="text-slate-400">
                Direct: {blastResult.directly_affected_count} · Transitive:{" "}
                {blastResult.transitively_affected_count} · Protected touched:{" "}
                {blastResult.protected_paths_touched.length}
              </div>
            </div>
          )}
        </section>
      </div>

      {/* Loop 4: Commit-SHA-Bound Green Lane Evaluator */}
      <section className="pvs-card p-5 space-y-4">
        <h2 className="text-sm font-semibold text-white flex items-center gap-2">
          <GitCommit className="h-4 w-4 text-emerald-400" aria-hidden="true" />
          Loop 4 — Risk-Gated Green Lane Evaluator (Commit-SHA-Bound)
        </h2>
        <form
          onSubmit={handleEvaluateGreenLane}
          className="grid gap-3 md:grid-cols-6 text-xs items-end"
        >
          <label className="md:col-span-2 space-y-1">
            <span className="text-slate-400">Repository</span>
            <input
              className="pvs-input w-full px-2.5 py-1.5 font-mono"
              value={glForm.repo}
              onChange={(e) => setGlForm((f) => ({ ...f, repo: e.target.value }))}
            />
          </label>
          <label className="space-y-1">
            <span className="text-slate-400">Commit SHA</span>
            <input
              className="pvs-input w-full px-2.5 py-1.5 font-mono"
              value={glForm.commit_sha}
              onChange={(e) => setGlForm((f) => ({ ...f, commit_sha: e.target.value }))}
            />
          </label>
          <label className="space-y-1">
            <span className="text-slate-400">Changed Lines</span>
            <input
              type="number"
              className="pvs-input w-full px-2.5 py-1.5"
              value={glForm.changed_lines}
              onChange={(e) =>
                setGlForm((f) => ({ ...f, changed_lines: Number(e.target.value) }))
              }
            />
          </label>
          <label className="space-y-1">
            <span className="text-slate-400">Repo Tier</span>
            <select
              className="pvs-input w-full px-2.5 py-1.5"
              value={glForm.repo_tier}
              onChange={(e) => setGlForm((f) => ({ ...f, repo_tier: e.target.value }))}
            >
              <option value="tier-3">tier-3</option>
              <option value="tier-2">tier-2</option>
              <option value="tier-1">tier-1 (human quorum)</option>
            </select>
          </label>
          <button
            type="submit"
            className="rounded-lg bg-emerald-600 px-3 py-2 font-semibold text-white hover:bg-emerald-500"
          >
            Evaluate SHA
          </button>
        </form>

        {glResult && (
          <div
            className={`rounded-lg border p-4 text-xs space-y-2 ${
              glResult.decision.approved
                ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"
                : "border-amber-500/40 bg-amber-500/10 text-amber-200"
            }`}
          >
            <div className="flex items-center gap-2 font-semibold">
              {glResult.decision.approved ? (
                <CheckCircle2 className="h-4 w-4 text-emerald-400" aria-hidden="true" />
              ) : (
                <ShieldAlert className="h-4 w-4 text-amber-400" aria-hidden="true" />
              )}
              <span>
                {glResult.decision.approved
                  ? "GREEN LANE APPROVED"
                  : "ROUTED TO HUMAN REVIEW"}{" "}
                — SHA {glResult.decision.commit_sha} (risk: {glResult.decision.risk_tier})
              </span>
            </div>
            {glResult.decision.blocking_reasons.length > 0 && (
              <ul className="list-disc pl-5 space-y-0.5 text-amber-200/90">
                {glResult.decision.blocking_reasons.map((r) => (
                  <li key={r}>{r}</li>
                ))}
              </ul>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
