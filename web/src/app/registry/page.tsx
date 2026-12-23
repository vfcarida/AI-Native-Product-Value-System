"use client";

import { useLocale } from "@/components/LocaleProvider";
import React, { useCallback, useEffect, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FlaskConical,
  Package,
  Plug,
  Plus,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  XCircle,
} from "lucide-react";
import { usePortalSession } from "@/components/PortalShell";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type {
  InstallTileResponse,
  MCPToolsCatalogResponse,
  SkillEvalRunRecord,
  SkillTileListResponse,
  SkillTileRecord,
  TileLintReport,
  TileSecurityScanReport,
} from "@/lib/api/types";

const KIND_LABELS: Record<string, string> = {
  all: "Todos",
  skill: "Skills",
  library_spec: "Library Specs",
  rule: "Rules",
  playbook: "Playbooks",
};

const KIND_COLORS: Record<string, string> = {
  skill: "bg-indigo-500/20 text-indigo-300 border-indigo-500/40",
  library_spec: "bg-sky-500/20 text-sky-300 border-sky-500/40",
  rule: "bg-amber-500/20 text-amber-300 border-amber-500/40",
  playbook: "bg-purple-500/20 text-purple-300 border-purple-500/40",
};

export default function SkillRegistryPage() {
  const { t } = useLocale();
  const { sessionVersion } = usePortalSession();
  const { pushToast } = useToast();

  const [tilesRes, setTilesRes] = useState<SkillTileListResponse | null>(null);
  const [mcpCatalog, setMcpCatalog] = useState<MCPToolsCatalogResponse | null>(null);
  const [kindFilter, setKindFilter] = useState<string>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [loading, setLoading] = useState(true);

  const [activeEval, setActiveEval] = useState<SkillEvalRunRecord | null>(null);
  const [activeLintScan, setActiveLintScan] = useState<{
    tile_name: string;
    lint: TileLintReport;
    security_scan: TileSecurityScanReport;
  } | null>(null);
  const [installPreview, setInstallPreview] = useState<InstallTileResponse | null>(null);
  const [busyTileId, setBusyTileId] = useState<string | null>(null);
  const [crawling, setCrawling] = useState(false);

  // Publish new tile modal/panel
  const [showPublishForm, setShowPublishForm] = useState(false);
  const [newTileForm, setNewTileForm] = useState({
    name: "",
    version: "1.0.0",
    kind: "skill" as SkillTileRecord["kind"],
    description: "",
    paths: "src/**/*.py",
    instructions:
      "# Custom Team Skill\n\n1. Enforce deterministic input validation and tenant_id scoping.\n2. Run automated tests before opening a Draft PR.",
  });

  const loadRegistry = useCallback(async () => {
    setLoading(true);
    try {
      const [tRes, mRes] = await Promise.all([
        pvsApi.listRegistryTiles({
          kind: kindFilter === "all" ? undefined : kindFilter,
          q: searchQuery.trim() || undefined,
        }),
        pvsApi.listMcpRegistryTools(),
      ]);
      setTilesRes(tRes);
      setMcpCatalog(mRes);
    } catch {
      // unauthenticated or offline
    } finally {
      setLoading(false);
    }
  }, [kindFilter, searchQuery]);

  useEffect(() => {
    void loadRegistry();
  }, [loadRegistry, sessionVersion]);

  async function handlePublishTile(e: React.FormEvent) {
    e.preventDefault();
    if (!newTileForm.name.trim()) return;
    try {
      const res = await pvsApi.createRegistryTile({
        name: newTileForm.name.trim().toLowerCase(),
        version: newTileForm.version.trim(),
        kind: newTileForm.kind,
        description: newTileForm.description.trim(),
        instructions: newTileForm.instructions.trim(),
        paths: newTileForm.paths
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
      });
      setActiveLintScan({
        tile_name: res.tile.name,
        lint: res.lint,
        security_scan: res.security_scan,
      });
      setShowPublishForm(false);
      setNewTileForm((prev) => ({ ...prev, name: "", description: "" }));
      pushToast(
        res.security_scan.clean ? "success" : "error",
        res.security_scan.clean
          ? `Tile '${res.tile.name}' publicado (lint ${res.lint.score}/100)`
          : `Tile '${res.tile.name}' em QUARENTENA (risco ${res.security_scan.risk_level})`,
        res.security_scan.clean
          ? "Execute o Baseline vs. With-Skill Eval para promover a verified."
          : res.security_scan.findings[0]?.message ?? "Prompt injection / secret detectado."
      );
      await loadRegistry();
    } catch (err) {
      pushToast(
        "error",
        "Falha ao publicar tile",
        err instanceof Error ? err.message : "Erro."
      );
    }
  }

  async function handleEvalTile(tile: SkillTileRecord) {
    setBusyTileId(tile.tile_id);
    try {
      const res = await pvsApi.evaluateRegistryTile(tile.tile_id);
      setActiveEval(res.eval_run);
      pushToast(
        res.eval_run.verdict === "approved" ? "success" : "error",
        `Task Eval [${tile.name}]: ${res.eval_run.delta_success_pct >= 0 ? "+" : ""}${res.eval_run.delta_success_pct}%`,
        `Baseline ${res.eval_run.baseline_pass_rate}% → With-Skill ${res.eval_run.with_skill_pass_rate}% (${res.eval_run.verdict}).`
      );
      await loadRegistry();
    } catch (err) {
      pushToast(
        "error",
        "Falha no Task Eval",
        err instanceof Error ? err.message : "Erro."
      );
    } finally {
      setBusyTileId(null);
    }
  }

  async function handleLintScanTile(tile: SkillTileRecord) {
    setBusyTileId(tile.tile_id);
    try {
      const res = await pvsApi.lintScanRegistryTile(tile.tile_id);
      setActiveLintScan({
        tile_name: res.tile_name,
        lint: res.lint,
        security_scan: res.security_scan,
      });
    } catch (err) {
      pushToast(
        "error",
        "Falha no Lint/Scan",
        err instanceof Error ? err.message : "Erro."
      );
    } finally {
      setBusyTileId(null);
    }
  }

  async function handleInstallPreview(tile: SkillTileRecord) {
    setBusyTileId(tile.tile_id);
    try {
      const res = await pvsApi.installRegistryTile(tile.tile_id, true);
      setInstallPreview(res);
      pushToast(
        "success",
        `Install Preview (${tile.name}@${tile.version})`,
        `Lockfile SHA-256 pronto · ${res.files.length} arquivos planejados.`
      );
      await loadRegistry();
    } catch (err) {
      pushToast(
        "error",
        "Instalação bloqueada",
        err instanceof Error ? err.message : "Erro."
      );
    } finally {
      setBusyTileId(null);
    }
  }

  async function handleCrawlSampleOpenApi() {
    setCrawling(true);
    try {
      const res = await pvsApi.crawlOpenApiMcpTools({
        namespace: "internal_payments",
        owner: "payments-core",
      });
      setMcpCatalog(res.catalog);
      pushToast(
        "success",
        `MCPAutoCrawler descobriu ${res.discovered_count} tools`,
        "As novas ferramentas entraram na fila 'pending' aguardando aprovação do owner."
      );
    } catch (err) {
      pushToast(
        "error",
        "Falha no MCPAutoCrawler",
        err instanceof Error ? err.message : "Erro."
      );
    } finally {
      setCrawling(false);
    }
  }

  async function handleApproveMcp(toolName: string) {
    try {
      const res = await pvsApi.approveMcpTool(toolName);
      setMcpCatalog(res.catalog);
      pushToast(
        "success",
        `MCP Tool aprovada: ${toolName}`,
        "Liberada para execução sob política Cedar no MCPGateway."
      );
    } catch (err) {
      pushToast("error", "Falha ao aprovar", err instanceof Error ? err.message : "Erro.");
    }
  }

  async function handleRevokeMcp(toolName: string) {
    try {
      const res = await pvsApi.revokeMcpTool(toolName);
      setMcpCatalog(res.catalog);
      pushToast(
        "info",
        `MCP Tool revogada: ${toolName}`,
        "Execução bloqueada imediatamente no MCPGateway."
      );
    } catch (err) {
      pushToast("error", "Falha ao revogar", err instanceof Error ? err.message : "Erro.");
    }
  }

  const evalChartData = activeEval
    ? [
        {
          mode: "Baseline (Sem Skill)",
          pass_rate: activeEval.baseline_pass_rate,
        },
        {
          mode: `With-Skill (${activeEval.tile_name})`,
          pass_rate: activeEval.with_skill_pass_rate,
        },
      ]
    : [];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white flex items-center gap-2.5" data-testid="page-heading">
          <Package className="h-6 w-6 text-indigo-400" aria-hidden="true" />
          {t("page.registry.title")}</h1>
          <p className="text-sm text-slate-400 mt-1">
            Pacotes versionados (<code>tile.json</code> + <code>pvs-skills.lock</code>),
            Library Usage Specs, Task Evals empíricos (<em>Baseline vs. With-Skill</em>) e
            aprovação de ferramentas <code>MCPAutoCrawler</code>.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            data-testid="publish-tile-btn"
            onClick={() => setShowPublishForm((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            Publicar Tile
          </button>
          <button
            type="button"
            onClick={() => void loadRegistry()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Refresh
          </button>
        </div>
      </div>

      {/* Summary KPIs */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4 text-xs">
        <div className="pvs-card p-4 space-y-1">
          <div className="text-slate-400">Context Tiles no Registry</div>
          <div className="text-2xl font-bold font-mono text-white">
            {tilesRes?.summary.total ?? 0}
          </div>
          <div className="text-emerald-300">
            {tilesRes?.summary.verified ?? 0} verified · {tilesRes?.summary.quarantined ?? 0}{" "}
            quarantined
          </div>
        </div>
        <div className="pvs-card p-4 space-y-1">
          <div className="text-slate-400">Ganho Médio Empírico (Eval Lift)</div>
          <div className="text-2xl font-bold font-mono text-emerald-300">
            +{tilesRes?.summary.avg_eval_delta_pct ?? 0}%
          </div>
          <div className="text-slate-400">Baseline vs. With-Skill verificado</div>
        </div>
        <div className="pvs-card p-4 space-y-1">
          <div className="text-slate-400">Ativações em Sessões da Fábrica</div>
          <div className="text-2xl font-bold font-mono text-sky-300">
            {tilesRes?.summary.total_activations ?? 0}
          </div>
          <div className="text-slate-400">Telemetria real por skill/spec</div>
        </div>
        <div className="pvs-card p-4 space-y-1">
          <div className="text-slate-400">MCP AutoCrawler Queue</div>
          <div className="text-2xl font-bold font-mono text-amber-300">
            {mcpCatalog?.pending_count ?? 0} pendentes
          </div>
          <div className="text-slate-400">
            {mcpCatalog?.approved_count ?? 0} aprovadas no Gateway
          </div>
        </div>
      </div>

      {/* Publish New Tile Form */}
      {showPublishForm && (
        <form
          data-testid="publish-tile-form"
          onSubmit={handlePublishTile}
          className="pvs-card p-5 space-y-4 border-indigo-500/40 text-xs"
        >
          <div className="font-semibold text-white flex items-center gap-2">
            <Sparkles className="h-4 w-4 text-indigo-400" aria-hidden="true" />
            Publicar Novo Context Tile (Auto-Lint + OWASP Prompt-Injection Scan)
          </div>
          <div className="grid gap-3 md:grid-cols-4">
            <input
              required
              className="pvs-input px-3 py-2 font-mono"
              placeholder="nome-do-tile (ex: stripe-idempotency)"
              value={newTileForm.name}
              onChange={(e) => setNewTileForm((f) => ({ ...f, name: e.target.value }))}
            />
            <input
              required
              className="pvs-input px-3 py-2 font-mono"
              placeholder="1.0.0"
              value={newTileForm.version}
              onChange={(e) => setNewTileForm((f) => ({ ...f, version: e.target.value }))}
            />
            <select
              aria-label="Tipo do Tile"
              className="pvs-input px-3 py-2"
              value={newTileForm.kind}
              onChange={(e) =>
                setNewTileForm((f) => ({
                  ...f,
                  kind: e.target.value as SkillTileRecord["kind"],
                }))
              }
            >
              <option value="skill">skill</option>
              <option value="library_spec">library_spec</option>
              <option value="rule">rule</option>
              <option value="playbook">playbook</option>
            </select>
            <input
              className="pvs-input px-3 py-2 font-mono"
              placeholder="paths CSV (ex: src/**/*.py)"
              value={newTileForm.paths}
              onChange={(e) => setNewTileForm((f) => ({ ...f, paths: e.target.value }))}
            />
          </div>
          <input
            required
            className="pvs-input w-full px-3 py-2"
            placeholder="Descrição curta (mín. 15 caracteres) de quando ativar este tile..."
            value={newTileForm.description}
            onChange={(e) => setNewTileForm((f) => ({ ...f, description: e.target.value }))}
          />
          <textarea
            required
            rows={4}
            className="pvs-input w-full px-3 py-2 font-mono"
            value={newTileForm.instructions}
            onChange={(e) => setNewTileForm((f) => ({ ...f, instructions: e.target.value }))}
          />
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowPublishForm(false)}
              className="rounded-lg border border-slate-700 px-3 py-1.5 text-slate-300 hover:bg-slate-800"
            >
              Cancelar
            </button>
            <button
              type="submit"
              className="rounded-lg bg-indigo-600 px-4 py-1.5 font-semibold text-white hover:bg-indigo-500"
            >
              Publicar &amp; Escanear Tile
            </button>
          </div>
        </form>
      )}

      {/* Empirical Baseline vs. With-Skill Comparison Panel */}
      {activeEval && (
        <section
          data-testid="skill-eval-comparison-panel"
          className="pvs-card p-5 space-y-4 border-emerald-500/35"
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold text-white flex items-center gap-2">
                <FlaskConical className="h-4 w-4 text-emerald-400" aria-hidden="true" />
                Empirical Task Eval — {activeEval.tile_name}@{activeEval.tile_version}
              </h2>
              <p className="text-xs text-slate-400">
                Baseline {activeEval.baseline_pass_rate}% → With-Skill{" "}
                {activeEval.with_skill_pass_rate}% · Delta Tokens: {activeEval.delta_tokens} ·
                Delta Turns: {activeEval.delta_turns}
              </p>
            </div>
            <span
              className={`rounded-full border px-3 py-1 text-xs font-mono font-bold uppercase ${
                activeEval.verdict === "approved"
                  ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-200"
                  : "border-rose-500/40 bg-rose-500/15 text-rose-200"
              }`}
            >
              {activeEval.verdict} ·{" "}
              {activeEval.delta_success_pct >= 0 ? "+" : ""}
              {activeEval.delta_success_pct}%
            </span>
          </div>

          <div className="grid gap-6 lg:grid-cols-12 items-center">
            <div className="lg:col-span-5 h-52">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={evalChartData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                  <XAxis dataKey="mode" tick={{ fill: "#cbd5e1", fontSize: 11 }} />
                  <YAxis domain={[0, 100]} tick={{ fill: "#94a3b8", fontSize: 11 }} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#0f172a",
                      borderColor: "#334155",
                      fontSize: "12px",
                    }}
                  />
                  <Bar dataKey="pass_rate" fill="#10b981" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
            <div className="lg:col-span-7 space-y-2 text-xs">
              {activeEval.scenarios.map((sc) => (
                <div
                  key={sc.scenario_id}
                  className="rounded-lg border border-slate-800 bg-slate-900/70 p-2.5 flex flex-wrap items-center justify-between gap-2"
                >
                  <div>
                    <div className="font-semibold text-slate-100">{sc.title}</div>
                    <div className="text-[11px] text-slate-400 font-mono">
                      [{sc.category}] tokens: {sc.baseline_tokens} → {sc.with_skill_tokens} ·
                      turns: {sc.baseline_turns} → {sc.with_skill_turns}
                    </div>
                  </div>
                  <div className="flex items-center gap-2 font-mono text-[11px]">
                    <span
                      className={
                        sc.baseline_passed ? "text-emerald-400" : "text-rose-400"
                      }
                    >
                      Base: {sc.baseline_passed ? "PASS" : "FAIL"}
                    </span>
                    <span className="text-slate-500">→</span>
                    <span
                      className={
                        sc.with_skill_passed ? "text-emerald-300 font-bold" : "text-rose-300"
                      }
                    >
                      Skill: {sc.with_skill_passed ? "PASS" : "FAIL"}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </section>
      )}

      {/* Lint/Security Scan & Install Preview Feedback */}
      {(activeLintScan || installPreview) && (
        <div className="grid gap-4 lg:grid-cols-2 text-xs">
          {activeLintScan && (
            <div
              data-testid="tile-lint-scan-panel"
              className="pvs-card p-4 space-y-2 border-sky-500/35"
            >
              <div className="flex items-center justify-between">
                <span className="font-semibold text-white">
                  Lint &amp; OWASP Scan — <code>{activeLintScan.tile_name}</code>
                </span>
                <span className="font-mono text-emerald-300">
                  Lint {activeLintScan.lint.score}/100 ·{" "}
                  {activeLintScan.security_scan.clean
                    ? "OWASP CLEAN"
                    : `RISK ${activeLintScan.security_scan.risk_level.toUpperCase()}`}
                </span>
              </div>
              <div className="font-mono text-[11px] text-slate-400">
                SHA-256: {activeLintScan.lint.sha256.slice(0, 16)}… · ~
                {activeLintScan.lint.est_tokens} tokens
              </div>
              {activeLintScan.security_scan.findings.map((f, i) => (
                <div
                  key={i}
                  className="rounded bg-rose-950/40 border border-rose-500/40 px-2.5 py-1.5 text-rose-200"
                >
                  [{f.rule_id}] {f.message}
                </div>
              ))}
            </div>
          )}
          {installPreview && (
            <div
              data-testid="tile-install-preview-panel"
              className="pvs-card p-4 space-y-2 border-indigo-500/35"
            >
              <div className="font-semibold text-white">
                In-Repo Lockfile Preview (<code>pvs-skills.lock</code>) —{" "}
                {installPreview.tile_name}@{installPreview.version}
              </div>
              <div className="font-mono text-[11px] text-emerald-200">
                Arquivos: {installPreview.files.join(", ")}
              </div>
              <div className="font-mono text-[11px] text-slate-400">
                SHA-256: {installPreview.sha256.slice(0, 24)}… · Ativações:{" "}
                {installPreview.activation_count}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Tiles Catalog */}
      <section className="pvs-card p-5 space-y-4" data-testid="skills-registry-catalog">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            {Object.entries(KIND_LABELS).map(([k, label]) => (
              <button
                key={k}
                type="button"
                onClick={() => setKindFilter(k)}
                className={`rounded-lg px-3 py-1.5 font-medium transition-colors ${
                  kindFilter === k
                    ? "bg-indigo-600 text-white"
                    : "border border-slate-800 bg-slate-900/60 text-slate-400 hover:text-white"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
          <div className="relative w-full sm:w-64">
            <Search
              className="h-3.5 w-3.5 text-slate-500 absolute left-3 top-2.5"
              aria-hidden="true"
            />
            <input
              aria-label="Filtrar tiles"
              className="pvs-input w-full pl-8 pr-3 py-1.5 text-xs"
              placeholder="Buscar skill, library spec ou tag..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
            />
          </div>
        </div>

        {loading ? (
          <p className="text-xs text-slate-400">Carregando Context Tiles Registry...</p>
        ) : (
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3 text-xs">
            {(tilesRes?.tiles ?? []).map((tile) => (
              <div
                key={tile.tile_id}
                data-testid={`tile-card-${tile.name}`}
                className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 flex flex-col justify-between gap-3"
              >
                <div className="space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <span
                      className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${
                        KIND_COLORS[tile.kind] ?? "bg-slate-800 text-slate-300"
                      }`}
                    >
                      {tile.kind}
                    </span>
                    <span
                      className={`inline-flex items-center gap-1 font-mono text-[10px] ${
                        tile.status === "verified"
                          ? "text-emerald-300"
                          : tile.status === "quarantined"
                          ? "text-rose-300"
                          : "text-amber-300"
                      }`}
                    >
                      {tile.status === "verified" ? (
                        <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                      ) : tile.status === "quarantined" ? (
                        <ShieldAlert className="h-3 w-3" aria-hidden="true" />
                      ) : (
                        <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                      )}
                      {tile.status}
                    </span>
                  </div>
                  <div>
                    <div className="font-semibold text-white text-sm font-mono">
                      {tile.name}{" "}
                      <span className="text-slate-400 text-xs">v{tile.version}</span>
                    </div>
                    <p className="text-slate-400 mt-1 line-clamp-2">{tile.description}</p>
                  </div>
                  <div className="flex flex-wrap gap-2 font-mono text-[10px] text-slate-400">
                    <span>lint {tile.lint_score}/100</span>
                    <span>·</span>
                    <span>~{tile.est_tokens} tok</span>
                    <span>·</span>
                    <span>{tile.activation_count} ativações</span>
                    {tile.last_eval_delta_pct !== null && (
                      <>
                        <span>·</span>
                        <span className="text-emerald-300 font-semibold">
                          eval {tile.last_eval_delta_pct >= 0 ? "+" : ""}
                          {tile.last_eval_delta_pct}%
                        </span>
                      </>
                    )}
                  </div>
                </div>

                <div className="flex flex-wrap gap-1.5 pt-2 border-t border-slate-800">
                  <button
                    type="button"
                    data-testid={`eval-tile-${tile.name}`}
                    disabled={busyTileId === tile.tile_id}
                    onClick={() => void handleEvalTile(tile)}
                    className="inline-flex items-center gap-1 rounded-md bg-emerald-600/20 border border-emerald-500/40 px-2.5 py-1 text-[11px] font-semibold text-emerald-200 hover:bg-emerald-600/30 disabled:opacity-50"
                  >
                    <FlaskConical className="h-3 w-3" aria-hidden="true" />
                    Task Eval
                  </button>
                  <button
                    type="button"
                    data-testid={`lint-scan-tile-${tile.name}`}
                    disabled={busyTileId === tile.tile_id}
                    onClick={() => void handleLintScanTile(tile)}
                    className="inline-flex items-center gap-1 rounded-md border border-slate-700 px-2 py-1 text-[11px] text-slate-200 hover:bg-slate-800"
                  >
                    <ShieldCheck className="h-3 w-3" aria-hidden="true" />
                    Lint/Scan
                  </button>
                  <button
                    type="button"
                    data-testid={`install-preview-tile-${tile.name}`}
                    disabled={busyTileId === tile.tile_id || !tile.security_clean}
                    onClick={() => void handleInstallPreview(tile)}
                    className="inline-flex items-center gap-1 rounded-md border border-indigo-500/40 bg-indigo-500/15 px-2 py-1 text-[11px] text-indigo-200 hover:bg-indigo-500/25 disabled:opacity-40"
                  >
                    <Download className="h-3 w-3" aria-hidden="true" />
                    Install Preview
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* MCP AutoCrawler Governance Console */}
      <section className="pvs-card p-5 space-y-4" data-testid="mcp-autocrawler-console">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-white flex items-center gap-2">
              <Plug className="h-4 w-4 text-sky-400" aria-hidden="true" />
              MCP AutoCrawler Governance Console (Owner Approval Gate)
            </h2>
            <p className="text-xs text-slate-400">
              Ferramentas descobertas via OpenAPI entram bloqueadas (<code>approved=false</code>)
              até aprovação explícita do owner — governança Cedar fail-closed.
            </p>
          </div>
          <button
            type="button"
            data-testid="crawl-sample-openapi-btn"
            disabled={crawling}
            onClick={() => void handleCrawlSampleOpenApi()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3 py-2 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
          >
            <Plug className="h-3.5 w-3.5" aria-hidden="true" />
            {crawling ? "Crawling OpenAPI..." : "Crawl Sample OpenAPI Spec"}
          </button>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-slate-800 text-slate-400">
                <th className="py-2 pr-3">Tool Name</th>
                <th className="py-2 pr-3">Namespace / Owner</th>
                <th className="py-2 pr-3">Origem</th>
                <th className="py-2 pr-3">Status</th>
                <th className="py-2 text-right">Governança</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {(mcpCatalog?.tools ?? []).map((tool) => (
                <tr key={tool.name}>
                  <td className="py-2.5 pr-3">
                    <div className="font-mono font-semibold text-white">{tool.name}</div>
                    <div className="text-[11px] text-slate-400 truncate max-w-md">
                      {tool.description}
                    </div>
                  </td>
                  <td className="py-2.5 pr-3 font-mono text-[11px] text-slate-300">
                    {tool.namespace} · {tool.owner}
                  </td>
                  <td className="py-2.5 pr-3 font-mono text-[11px] text-slate-400">
                    {tool.source_ref}
                  </td>
                  <td className="py-2.5 pr-3">
                    {tool.approved ? (
                      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 border border-emerald-500/40 px-2 py-0.5 text-[10px] font-mono text-emerald-300">
                        <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                        approved
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 rounded-full bg-amber-500/15 border border-amber-500/40 px-2 py-0.5 text-[10px] font-mono text-amber-200">
                        <XCircle className="h-3 w-3" aria-hidden="true" />
                        pending approval
                      </span>
                    )}
                  </td>
                  <td className="py-2.5 text-right">
                    {tool.category === "auto_discovered" ? (
                      tool.approved ? (
                        <button
                          type="button"
                          data-testid={`revoke-mcp-${tool.name}`}
                          onClick={() => void handleRevokeMcp(tool.name)}
                          className="rounded border border-rose-500/40 bg-rose-500/15 px-2.5 py-1 text-[11px] font-semibold text-rose-200 hover:bg-rose-500/25"
                        >
                          Revoke
                        </button>
                      ) : (
                        <button
                          type="button"
                          data-testid={`approve-mcp-${tool.name}`}
                          onClick={() => void handleApproveMcp(tool.name)}
                          className="rounded bg-emerald-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-emerald-500"
                        >
                          Approve
                        </button>
                      )
                    ) : (
                      <span className="text-[11px] text-slate-500 font-mono">platform</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
