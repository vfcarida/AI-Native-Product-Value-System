"use client";

import { useLocale } from "@/components/LocaleProvider";
import React, { useCallback, useEffect, useState } from "react";
import { Background, Controls, Edge, Node, ReactFlow } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import {
  PolarAngleAxis,
  PolarGrid,
  PolarRadiusAxis,
  Radar,
  RadarChart,
  ResponsiveContainer,
} from "recharts";
import {
  Award,
  CheckCircle2,
  Code2,
  Cpu,
  DollarSign,
  Eye,
  GitBranch,
  GitCommit,
  Layers,
  Network,
  RefreshCw,
  Rocket,
  Scale,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Wrench,
} from "lucide-react";
import { FabricWave19Panels } from "@/components/FabricWave19Panels";
import { usePortalSession } from "@/components/PortalShell";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type {
  BlastRadiusResponse,
  ContextGraphQueryResponse,
  ContextXRayResponse,
  FabricConfigResponse,
  FactoryBlueprintResponse,
  FactoryInitResponse,
  GreenLaneEvaluateResponse,
  MergeQueueStateResponse,
  ReadinessScanResponse,
  SelfHealCIResponse,
  ShadowParityReportResponse,
} from "@/lib/api/types";

const STAGE_COLORS: Record<string, string> = {
  trigger: "#0284c7",
  policy: "#4f46e5",
  ai: "#9333ea",
  hitl: "#d97706",
  action: "#059669",
};

export default function AIFabricPage() {
  const { t } = useLocale();
  const { sessionVersion } = usePortalSession();
  const { pushToast } = useToast();

  const [config, setConfig] = useState<FabricConfigResponse | null>(null);
  const [blueprint, setBlueprint] = useState<FactoryBlueprintResponse | null>(null);
  const [blueprintMode, setBlueprintMode] = useState<"canvas" | "yaml">("canvas");
  const [initPreview, setInitPreview] = useState<FactoryInitResponse | null>(null);
  const [readiness, setReadiness] = useState<ReadinessScanResponse | null>(null);
  const [scanningReadiness, setScanningReadiness] = useState(false);

  const [xrayPaths, setXrayPaths] = useState(
    "src/product_value_system/api/routes/fabric.py, web/src/app/fabric/page.tsx"
  );
  const [xrayQuery, setXrayQuery] = useState("readiness");
  const [xray, setXray] = useState<ContextXRayResponse | null>(null);
  const [loadingXray, setLoadingXray] = useState(false);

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

  // Wave 18: Shadow Differential Parity Lab & Live Loop 2 / Loop 5 Consoles
  const [shadowReport, setShadowReport] = useState<ShadowParityReportResponse | null>(null);
  const [runningShadow, setRunningShadow] = useState(false);
  const [ciLogInput, setCiLogInput] = useState(
    "FAILED tests/unit/test_billing.py::test_unicode_status - AssertionError: assert 200 == 500"
  );
  const [selfHealResult, setSelfHealResult] = useState<SelfHealCIResponse | null>(null);
  const [runningSelfHeal, setRunningSelfHeal] = useState(false);
  const [mqState, setMqState] = useState<MergeQueueStateResponse | null>(null);
  const [mqDecision, setMqDecision] = useState<{
    pr_number: number;
    commit_sha: string;
    size_class: string;
    action: string;
    reason: string;
  } | null>(null);
  const [submittingMq, setSubmittingMq] = useState(false);

  const loadFabricState = useCallback(async () => {
    setLoadingConfig(true);
    setError(null);
    try {
      const [cfg, bp, queueStatus] = await Promise.all([
        pvsApi.getFabricConfig(),
        pvsApi.getFactoryBlueprint(),
        pvsApi.getMergeQueueStatus().catch(() => null),
      ]);
      setConfig(cfg);
      setBlueprint(bp);
      if (queueStatus) setMqState(queueStatus);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load AI Fabric configuration"
      );
    } finally {
      setLoadingConfig(false);
    }
  }, []);

  useEffect(() => {
    void loadFabricState();
  }, [loadFabricState, sessionVersion]);

  async function handleRunInitPreview() {
    try {
      const res = await pvsApi.runFactoryInit({ dry_run: true, force: false });
      setInitPreview(res);
      pushToast(
        "success",
        "Zero-FDE Factory Preview (pvs init)",
        `Stacks: ${res.profile.stacks.join(", ")} · ${res.files_planned.length} pendente(s), ${res.files_skipped.length} já configurado(s).`
      );
    } catch (err) {
      pushToast(
        "error",
        "Falha no preview pvs init",
        err instanceof Error ? err.message : "Erro."
      );
    }
  }

  async function handleScanReadiness(createBoardItems = false) {
    setScanningReadiness(true);
    try {
      const res = await pvsApi.scanRepositoryReadiness({
        sync_catalog: true,
        entity_identifier: "pvs-core-repo",
        create_board_items: createBoardItems,
      });
      setReadiness(res);
      pushToast(
        "success",
        `Agent Readiness: ${res.overall_score}/100 (${res.maturity_level})`,
        res.catalog_synced
          ? "Score sincronizado no Software Catalog (pvs-core-repo)."
          : "Avaliação dos 7 pilares concluída."
      );
    } catch (err) {
      pushToast(
        "error",
        "Falha no scan de Agent Readiness",
        err instanceof Error ? err.message : "Erro."
      );
    } finally {
      setScanningReadiness(false);
    }
  }

  async function handleInspectXRay(e?: React.FormEvent) {
    e?.preventDefault();
    setLoadingXray(true);
    try {
      const paths = xrayPaths
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      const res = await pvsApi.getContextXRay({ paths, q: xrayQuery.trim() });
      setXray(res);
    } catch (err) {
      pushToast(
        "error",
        "Falha no Context X-Ray",
        err instanceof Error ? err.message : "Erro."
      );
    } finally {
      setLoadingXray(false);
    }
  }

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

  async function handleRunShadowParity(createBoardItems = false) {
    setRunningShadow(true);
    try {
      const res = await pvsApi.runShadowParityVerify({
        service_name: "messages-api-migration",
        primary_label: "python-v1",
        candidate_label: "rust-v2",
        cutover_threshold_pct: 99.5,
        create_board_items: createBoardItems,
      });
      setShadowReport(res);
      pushToast(
        res.cutover_decision === "allow_canary_cutover" ? "success" : "info",
        `Shadow Parity: ${res.parity_pct}% (${res.cutover_decision})`,
        `${res.cluster_count} cluster(s) privacy-safe detectado(s) sem exposição de PII.`
      );
    } catch (err) {
      pushToast(
        "error",
        "Falha no Shadow Parity Lab",
        err instanceof Error ? err.message : "Erro ao executar shadow diff."
      );
    } finally {
      setRunningShadow(false);
    }
  }

  async function handleRunSelfHealCI(simulateWeakenedAssertion = false) {
    setRunningSelfHeal(true);
    try {
      const res = await pvsApi.evaluateSelfHealingCi({
        repo: "acme/payments-service",
        pr_number: 214,
        check_name: "pytest-unit",
        failure_log: ciLogInput,
        original_files: simulateWeakenedAssertion
          ? {
              "tests/unit/test_billing.py":
                "def test_unicode():\n    assert payload['status'] == 'ok'\n",
            }
          : undefined,
        proposed_files: simulateWeakenedAssertion
          ? {
              "tests/unit/test_billing.py":
                "def test_unicode():\n    assert payload is not None\n",
            }
          : undefined,
        attempt_number: 1,
      });
      setSelfHealResult(res);
    } catch (err) {
      pushToast(
        "error",
        "Falha no Loop 2 Self-Healing CI",
        err instanceof Error ? err.message : "Erro na classificação CI."
      );
    } finally {
      setRunningSelfHeal(false);
    }
  }

  async function handleSubmitMergeQueue() {
    setSubmittingMq(true);
    try {
      const res = await pvsApi.submitToMergeQueue({
        pr_number: glForm.pr_number,
        commit_sha: glForm.commit_sha,
        changed_lines: glForm.changed_lines,
        blast_radius_tier: "low",
        utc_hour: 10,
        promote_batch: true,
      });
      setMqDecision(res.decision);
      setMqState(res.state);
      pushToast(
        "success",
        `Loop 5 Merge Queue: ${res.decision.action}`,
        `verified-main promovido para ${res.state.verified_main_sha}`
      );
    } catch (err) {
      pushToast(
        "error",
        "Falha no Loop 5 Merge Queue",
        err instanceof Error ? err.message : "Erro ao enfileirar PR."
      );
    } finally {
      setSubmittingMq(false);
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

  const bpNodes: Node[] = (blueprint?.blueprint_graph.nodes ?? []).map((n) => ({
    id: n.id,
    position: { x: n.x, y: n.y },
    data: { label: `${n.type.toUpperCase()} · ${n.worker}\n${n.label}` },
    style: {
      background: "#0f172a",
      color: "#f8fafc",
      border: `2px solid ${STAGE_COLORS[n.type] ?? "#6366f1"}`,
      borderRadius: "10px",
      fontSize: "11px",
      padding: "10px 14px",
      whiteSpace: "pre-line",
      minWidth: "200px",
    },
  }));

  const bpEdges: Edge[] = (blueprint?.blueprint_graph.edges ?? []).map((e) => ({
    id: e.id,
    source: e.source,
    target: e.target,
    animated: true,
    style: { stroke: "#818cf8" },
  }));

  const radarData = (readiness?.pillars ?? []).map((p) => ({
    pillar: p.title.split(" ")[0],
    score: p.score,
    fullMark: 100,
  }));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white flex items-center gap-2.5" data-testid="page-heading">
          <Cpu className="h-6 w-6 text-indigo-400" aria-hidden="true" />
          {t("page.fabric.title")}</h1>
          <p className="text-sm text-slate-400 mt-1">
            Factories as Code (<code>factory.yaml</code>), Agent Readiness (7 Pilares),
            Context X-Ray &amp; Cost-per-PR, AI Playbooks, Context Graph e Green Lane.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            data-testid="run-factory-init-preview-btn"
            onClick={() => void handleRunInitPreview()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 px-3 py-2 text-xs font-semibold text-sky-200 hover:bg-sky-500/25"
          >
            <Rocket className="h-3.5 w-3.5" aria-hidden="true" />
            Zero-FDE pvs init Preview
          </button>
          <button
            type="button"
            data-testid="scan-readiness-btn"
            disabled={scanningReadiness}
            onClick={() => void handleScanReadiness(false)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
          >
            <Award className="h-3.5 w-3.5" aria-hidden="true" />
            {scanningReadiness ? "Scanning 7 Pillars..." : "Scan Agent Readiness"}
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
          <button
            type="button"
            onClick={() => void loadFabricState()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Refresh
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

      {/* Wave 16: Factory Blueprint Canvas <-> factory.yaml Definition + AI Playbooks */}
      <section className="pvs-card p-5 space-y-4" data-testid="factory-blueprint-studio">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-white flex items-center gap-2">
              <Layers className="h-4 w-4 text-purple-400" aria-hidden="true" />
              Factory Blueprint Studio (Open Factory Spec ·{" "}
              <code>{blueprint?.source ?? "factory.yaml"}</code>)
            </h2>
            <p className="text-xs text-slate-400">
              Alterne entre o grafo visual de estágios/workers e a definição declarativa{" "}
              <code>factory.yaml</code> versionada no Git.
            </p>
          </div>
          <div className="inline-flex rounded-lg border border-slate-700 bg-slate-900 p-0.5 text-xs">
            <button
              type="button"
              data-testid="toggle-blueprint-canvas-btn"
              onClick={() => setBlueprintMode("canvas")}
              className={`rounded-md px-3 py-1 font-medium ${
                blueprintMode === "canvas"
                  ? "bg-indigo-600 text-white"
                  : "text-slate-400 hover:text-white"
              }`}
            >
              Blueprint Canvas
            </button>
            <button
              type="button"
              data-testid="toggle-factory-yaml-btn"
              onClick={() => setBlueprintMode("yaml")}
              className={`inline-flex items-center gap-1 rounded-md px-3 py-1 font-medium ${
                blueprintMode === "yaml"
                  ? "bg-indigo-600 text-white"
                  : "text-slate-400 hover:text-white"
              }`}
            >
              <Code2 className="h-3.5 w-3.5" aria-hidden="true" />
              factory.yaml
            </button>
          </div>
        </div>

        {blueprintMode === "canvas" ? (
          <div className="h-64 rounded-lg border border-slate-800 bg-slate-950/80 overflow-hidden">
            <ReactFlow nodes={bpNodes} edges={bpEdges} fitView>
              <Background color="#1e293b" gap={18} />
              <Controls />
            </ReactFlow>
          </div>
        ) : (
          <pre
            data-testid="factory-yaml-code"
            className="max-h-72 overflow-auto rounded-lg border border-slate-800 bg-slate-950 p-4 font-mono text-[11px] text-emerald-200"
          >
            {blueprint?.factory_yaml ?? "# Loading factory.yaml..."}
          </pre>
        )}

        {initPreview && (
          <div
            data-testid="factory-init-preview-panel"
            className="rounded-lg border border-sky-500/35 bg-sky-950/20 p-3.5 text-xs space-y-1.5"
          >
            <div className="font-semibold text-sky-200">
              Zero-FDE Preview (<code>pvs init --factory --dry-run</code>) — Stacks:{" "}
              {initPreview.profile.stacks.join(", ")}
            </div>
            <div className="text-slate-300 font-mono text-[11px]">
              Planejados: {initPreview.files_planned.join(", ") || "nenhum"} · Já existentes:{" "}
              {initPreview.files_skipped.join(", ") || "nenhum"}
            </div>
          </div>
        )}

        {/* AI Playbooks Gallery (Overcut-grade starter playbooks) */}
        {blueprint && blueprint.playbooks.length > 0 && (
          <div className="space-y-2 pt-2 border-t border-slate-800">
            <div className="text-xs font-semibold text-slate-300">
              AI Factory Playbooks ({blueprint.playbooks.length} prontos para ativação)
            </div>
            <div className="grid gap-3 md:grid-cols-3 lg:grid-cols-5 text-xs">
              {blueprint.playbooks.map((pb) => (
                <div
                  key={pb.playbook_id}
                  className="rounded-lg border border-slate-800 bg-slate-900/70 p-3 space-y-1.5"
                >
                  <div className="flex items-center justify-between gap-1">
                    <span className="rounded bg-indigo-500/20 px-1.5 py-0.5 text-[10px] font-mono text-indigo-300">
                      {pb.category}
                    </span>
                    <span className="font-mono text-[10px] text-emerald-300">
                      {pb.budget_tier}
                    </span>
                  </div>
                  <div className="font-semibold text-white leading-snug">{pb.title}</div>
                  <p className="text-[11px] text-slate-400 line-clamp-2">{pb.description}</p>
                  <div className="font-mono text-[10px] text-sky-300 truncate">
                    trigger: {pb.trigger}
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
      </section>

      {/* Wave 16: Repository Agent Readiness Grader (7 Pillars, L1-L4) */}
      {readiness && (
        <section
          data-testid="agent-readiness-panel"
          className="pvs-card p-5 space-y-4 border-emerald-500/35"
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold text-white flex items-center gap-2">
                <Award className="h-4 w-4 text-emerald-400" aria-hidden="true" />
                Repository Agent Readiness — {readiness.repo_name}
              </h2>
              <p className="text-xs text-slate-400">
                {readiness.maturity_label} ·{" "}
                {readiness.catalog_synced
                  ? "Sincronizado no Scorecard IDP (agent-readiness)"
                  : "Avaliação local"}
              </p>
            </div>
            <div className="flex items-center gap-2">
              <span className="rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3 py-1.5 font-mono text-sm font-bold text-emerald-200">
                {readiness.overall_score}/100 · {readiness.maturity_level}
              </span>
              {readiness.remediation_actions.length > 0 && (
                <button
                  type="button"
                  onClick={() => void handleScanReadiness(true)}
                  className="inline-flex items-center gap-1 rounded-lg border border-amber-500/40 bg-amber-500/15 px-2.5 py-1.5 text-xs font-semibold text-amber-200 hover:bg-amber-500/25"
                >
                  <Wrench className="h-3.5 w-3.5" aria-hidden="true" />
                  Enviar Remediações ao Board
                </button>
              )}
            </div>
          </div>

          <div className="grid gap-6 lg:grid-cols-12 items-center">
            <div className="lg:col-span-5 h-60">
              <ResponsiveContainer width="100%" height="100%">
                <RadarChart data={radarData}>
                  <PolarGrid stroke="#334155" />
                  <PolarAngleAxis dataKey="pillar" tick={{ fill: "#cbd5e1", fontSize: 11 }} />
                  <PolarRadiusAxis domain={[0, 100]} tick={{ fill: "#64748b", fontSize: 10 }} />
                  <Radar
                    name="Readiness"
                    dataKey="score"
                    stroke="#10b981"
                    fill="#10b981"
                    fillOpacity={0.35}
                  />
                </RadarChart>
              </ResponsiveContainer>
            </div>
            <div className="lg:col-span-7 grid gap-2.5 sm:grid-cols-2 text-xs">
              {readiness.pillars.map((p) => (
                <div
                  key={p.pillar_id}
                  className="rounded-lg border border-slate-800 bg-slate-900/70 p-3 space-y-1.5"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-white">{p.title}</span>
                    <span
                      className={`font-mono font-bold ${
                        p.score >= 80
                          ? "text-emerald-300"
                          : p.score >= 50
                          ? "text-amber-300"
                          : "text-rose-300"
                      }`}
                    >
                      {p.score}/100
                    </span>
                  </div>
                  <div className="h-1.5 w-full rounded-full bg-slate-800 overflow-hidden">
                    <div
                      className={`h-full ${
                        p.score >= 80
                          ? "bg-emerald-500"
                          : p.score >= 50
                          ? "bg-amber-500"
                          : "bg-rose-500"
                      }`}
                      style={{ width: `${p.score}%` }}
                    />
                  </div>
                  {p.evidence[0] && (
                    <div className="text-[11px] text-slate-400 truncate">✓ {p.evidence[0]}</div>
                  )}
                  {p.gaps[0] && (
                    <div className="text-[11px] text-amber-300 truncate">! {p.gaps[0]}</div>
                  )}
                </div>
              ))}
            </div>
          </div>
        </section>
      )}

      {/* Wave 16: Context X-Ray Manifest & Transparent Cost-per-PR Inspector */}
      <section className="pvs-card p-5 space-y-4" data-testid="context-xray-section">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-white flex items-center gap-2">
              <Eye className="h-4 w-4 text-sky-400" aria-hidden="true" />
              Context X-Ray Manifest &amp; Transparent Cost-per-PR
            </h2>
            <p className="text-xs text-slate-400">
              Inspecione exatamente quais regras <code>AGENTS.md</code>, skills, símbolos do
              Context Graph e ferramentas MCP entram na sessão do agente (zero caixa-preta).
            </p>
          </div>
        </div>
        <form onSubmit={handleInspectXRay} className="grid gap-2.5 md:grid-cols-12 text-xs">
          <input
            aria-label="X-Ray target paths"
            className="pvs-input md:col-span-6 px-3 py-2 font-mono"
            value={xrayPaths}
            onChange={(e) => setXrayPaths(e.target.value)}
            placeholder="Paths CSV (ex: src/product_value_system/api/routes/fabric.py)"
          />
          <input
            aria-label="X-Ray context query"
            className="pvs-input md:col-span-4 px-3 py-2"
            value={xrayQuery}
            onChange={(e) => setXrayQuery(e.target.value)}
            placeholder="Query semântica no Context Graph..."
          />
          <button
            type="submit"
            data-testid="run-context-xray-btn"
            disabled={loadingXray}
            className="md:col-span-2 rounded-lg bg-sky-600 px-3 py-2 font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
          >
            {loadingXray ? "Analisando..." : "Run Context X-Ray"}
          </button>
        </form>

        {xray && (
          <div data-testid="context-xray-results" className="grid gap-4 md:grid-cols-4 text-xs">
            <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-3 space-y-1">
              <div className="text-slate-400">Context Budget</div>
              <div className="text-lg font-bold font-mono text-white">
                {xray.total_context_tokens.toLocaleString()} tok
              </div>
              <div className="text-[11px] text-sky-300">
                {xray.budget_utilization_pct}% de {xray.context_window_limit.toLocaleString()} ·{" "}
                AGENTS.md: {xray.agents_md_tokens} tok
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-3 space-y-1">
              <div className="text-slate-400">Regras &amp; Skills Ativas</div>
              <div className="text-lg font-bold font-mono text-emerald-300">
                {xray.subdirectory_rules.length} regras · {xray.loaded_skills.length} skills
              </div>
              <div className="text-[11px] text-slate-400 truncate">
                {xray.loaded_skills.map((s) => s.name).join(", ") || "sem skills específicas"}
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-3 space-y-1">
              <div className="text-slate-400">MCP Tools &amp; Checks</div>
              <div className="text-lg font-bold font-mono text-purple-300">
                {xray.mcp_tools_available.length} MCP · {xray.active_validation_checks.length}{" "}
                checks
              </div>
              <div className="text-[11px] text-slate-400 truncate">
                {xray.mcp_tools_available.slice(0, 3).join(", ") || "default gateway"}
              </div>
            </div>
            <div className="rounded-lg border border-emerald-500/30 bg-emerald-950/20 p-3 space-y-1">
              <div className="text-slate-300 flex items-center gap-1">
                <DollarSign className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                Cost-per-PR (USD Real)
              </div>
              <div className="text-lg font-bold font-mono text-emerald-200">
                ${xray.cost_per_pr.total_usd.toFixed(4)}
              </div>
              <div className="text-[11px] text-slate-400 font-mono">
                LLM ${xray.cost_per_pr.inference_usd.toFixed(4)} · Sandbox $
                {xray.cost_per_pr.compute_sandbox_usd.toFixed(4)}
              </div>
            </div>
          </div>
        )}
      </section>

      {/* Factory Config as Code Summary */}
      <section className="pvs-card p-5 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-white flex items-center gap-2">
            <Sparkles className="h-4 w-4 text-indigo-400" aria-hidden="true" />
            Factory Config as Code (.pvs/ &amp; AGENTS.md)
          </h2>
          {config && (
            <span className="rounded bg-indigo-500/20 px-2 py-0.5 text-xs font-mono text-indigo-300">
              budget {config.budget_tier} · max_auto_fixes={config.max_auto_fixes} · AGENTS.md:{" "}
              {config.has_agents_md ? "OK" : "missing"}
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
                  <span className="font-mono text-amber-300">[{r.severity}]</span> {r.rule_id}
                </div>
              ))}
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-3 space-y-1.5">
              <div className="font-semibold text-slate-200">
                Procedural Skills ({config.skills.length})
              </div>
              {config.skills.map((sk) => (
                <div key={sk.name} className="text-slate-400 truncate">
                  <span className="font-mono text-emerald-300">{sk.name}</span> — {sk.description}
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
                {glResult.decision.approved ? "GREEN LANE APPROVED" : "ROUTED TO HUMAN REVIEW"}{" "}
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

      {/* Wave 18: Shadow Differential Verification & Privacy-Safe Parity Lab */}
      <section className="pvs-card p-5 space-y-4 border-indigo-500/35" data-testid="shadow-parity-lab">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-white flex items-center gap-2">
              <Scale className="h-4 w-4 text-indigo-400" aria-hidden="true" />
              Shadow Differential Verification &amp; Privacy-Safe Parity Lab (Cutover Gate &gt;= 99.5%)
            </h2>
            <p className="text-xs text-slate-400">
              Compara <code>python-v1</code> vs <code>rust-v2</code> checkpoint-por-checkpoint com
              fingerprinting estrutural zero-PII, deduplicação de clusters e gerador sintético para o Inner Loop.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              data-testid="run-shadow-parity-btn"
              disabled={runningShadow}
              onClick={() => void handleRunShadowParity(false)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              <Scale className="h-3.5 w-3.5" aria-hidden="true" />
              {runningShadow ? "Comparando..." : "Run Shadow Parity Diff"}
            </button>
            {shadowReport && shadowReport.clusters.length > 0 && (
              <button
                type="button"
                onClick={() => void handleRunShadowParity(true)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/15 px-3 py-2 text-xs font-semibold text-amber-200 hover:bg-amber-500/25"
              >
                <Wrench className="h-3.5 w-3.5" aria-hidden="true" />
                Enviar Clusters ao Board
              </button>
            )}
          </div>
        </div>

        {shadowReport && (
          <div data-testid="shadow-parity-results" className="space-y-4 text-xs">
            <div className="grid gap-3 md:grid-cols-4">
              <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-3">
                <div className="text-slate-400">Parity Score</div>
                <div className="text-xl font-bold font-mono text-white">
                  {shadowReport.parity_pct}%
                </div>
                <div className="mt-1 h-1.5 w-full rounded-full bg-slate-800 overflow-hidden">
                  <div
                    className={`h-full ${
                      shadowReport.parity_pct >= shadowReport.cutover_threshold_pct
                        ? "bg-emerald-500"
                        : "bg-amber-500"
                    }`}
                    style={{ width: `${Math.min(100, shadowReport.parity_pct)}%` }}
                  />
                </div>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-3">
                <div className="text-slate-400">Cutover Decision</div>
                <div className="font-mono font-bold text-amber-300 mt-1">
                  {shadowReport.cutover_decision}
                </div>
                <div className="text-[11px] text-slate-400">
                  Gate &gt;= {shadowReport.cutover_threshold_pct}%
                </div>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-3">
                <div className="text-slate-400">Samples / Clusters</div>
                <div className="font-mono font-bold text-sky-300 mt-1">
                  {shadowReport.matched_samples}/{shadowReport.total_samples} match ·{" "}
                  {shadowReport.cluster_count} clusters
                </div>
                <div className="text-[11px] text-slate-400">
                  Side-effects unsafe: {shadowReport.unsafe_side_effect_samples}
                </div>
              </div>
              <div className="rounded-lg border border-emerald-500/30 bg-emerald-950/20 p-3">
                <div className="text-slate-300">Zero-PII Guarantee</div>
                <div className="font-mono font-bold text-emerald-300 mt-1">
                  {shadowReport.privacy_safe ? "PRIVACY_SAFE (SHA-256)" : "CHECK REQUIRED"}
                </div>
                <div className="text-[11px] text-slate-400">
                  Apenas paths, tipos e deltas estruturais
                </div>
              </div>
            </div>

            {shadowReport.clusters.length > 0 && (
              <div className="grid gap-3 md:grid-cols-2">
                {shadowReport.clusters.map((cls) => (
                  <div
                    key={cls.cluster_id}
                    className="rounded-lg border border-slate-800 bg-slate-950/70 p-3 space-y-1.5"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="rounded bg-rose-500/20 px-1.5 py-0.5 font-mono text-[10px] text-rose-200">
                        {cls.mismatch_kind}
                      </span>
                      <span className="font-mono text-[10px] text-slate-400">
                        fp:{cls.fingerprint} · {cls.occurrence_count}x
                      </span>
                    </div>
                    <div className="font-mono text-sky-300">
                      {cls.stage} → {cls.json_path}
                    </div>
                    <p className="text-[11px] text-slate-300">{cls.remediation_hint}</p>
                    <pre className="overflow-x-auto rounded bg-slate-900 p-2 font-mono text-[10px] text-emerald-200">
                      {JSON.stringify(cls.synthetic_reproducer)}
                    </pre>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </section>

      {/* Wave 18: Live Loop 2 (Self-Healing CI + AST Guard) & Loop 5 (Merge Queue) Console */}
      <section className="grid gap-6 lg:grid-cols-2" data-testid="loops-235-console">
        <div className="pvs-card p-5 space-y-3">
          <h2 className="text-sm font-semibold text-white flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-emerald-400" aria-hidden="true" />
            Loop 2 — Live Self-Healing CI &amp; AST Assertion Guard
          </h2>
          <p className="text-xs text-slate-400">
            Classifica falhas de CI (<code>infra_flake</code> vs <code>test_failure</code>) e bloqueia
            automaticamente patches que enfraquecem assertions (Anthropic AST Guard).
          </p>
          <textarea
            aria-label="CI Failure Log"
            rows={2}
            className="pvs-input w-full px-3 py-2 text-xs font-mono"
            value={ciLogInput}
            onChange={(e) => setCiLogInput(e.target.value)}
          />
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              data-testid="run-self-heal-ci-btn"
              disabled={runningSelfHeal}
              onClick={() => void handleRunSelfHealCI(true)}
              className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              {runningSelfHeal ? "Verificando..." : "Testar Loop 2 + Guard AST"}
            </button>
          </div>
          {selfHealResult && (
            <div
              data-testid="self-heal-ci-result"
              className={`rounded-lg border p-3 text-xs space-y-1.5 ${
                selfHealResult.invariants_passed
                  ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"
                  : "border-rose-500/40 bg-rose-500/10 text-rose-200"
              }`}
            >
              <div className="font-mono font-semibold">
                category: {selfHealResult.category} · invariants_passed:{" "}
                {String(selfHealResult.invariants_passed)}
              </div>
              <div className="text-[11px] text-slate-200">{selfHealResult.reason}</div>
              {selfHealResult.invariant_violations.length > 0 && (
                <ul className="list-disc pl-4 text-[11px]">
                  {selfHealResult.invariant_violations.map((v) => (
                    <li key={v}>{v}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>

        <div className="pvs-card p-5 space-y-3">
          <h2 className="text-sm font-semibold text-white flex items-center gap-2">
            <GitBranch className="h-4 w-4 text-sky-400" aria-hidden="true" />
            Loop 5 — Merge Queue Traffic Controller (<code>main → verified-main</code>)
          </h2>
          <p className="text-xs text-slate-400">
            Controla admissão por tamanho/blast radius e promove lotes verdes de{" "}
            <code>main</code> para <code>verified-main</code>.
          </p>
          <div className="flex flex-wrap items-center gap-3 text-xs font-mono text-slate-300">
            <span>main: {mqState?.main_sha ?? "0c4197a00000"}</span>
            <span>verified-main: {mqState?.verified_main_sha ?? "0c4197a00000"}</span>
            <span>pending: {mqState?.pending_count ?? 0}</span>
          </div>
          <button
            type="button"
            data-testid="submit-merge-queue-btn"
            disabled={submittingMq}
            onClick={() => void handleSubmitMergeQueue()}
            className="rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
          >
            {submittingMq ? "Processando lote..." : "Enfileirar PR & Promover verified-main"}
          </button>
          {mqDecision && mqState && (
            <div
              data-testid="merge-queue-result"
              className="rounded-lg border border-sky-500/40 bg-sky-950/30 p-3 text-xs space-y-1 text-sky-100"
            >
              <div className="font-mono font-semibold">
                action: {mqDecision.action} ({mqDecision.size_class}) · verified-main:{" "}
                {mqState.verified_main_sha}
              </div>
              <div className="text-[11px] text-slate-300">{mqDecision.reason}</div>
            </div>
          )}
        </div>
      </section>

      {/* Wave 19: Outermost Loop Rule Compiler, Autonomous SRE Agent & BYO Harness Federation */}
      <FabricWave19Panels />
    </div>
  );
}
