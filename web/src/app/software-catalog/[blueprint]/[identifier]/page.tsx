"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  Background,
  Controls,
  Edge,
  Node,
  ReactFlow,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import {
  ArrowLeft,
  Award,
  Boxes,
  CheckCircle2,
  Clock,
  FileText,
  GitFork,
  Save,
  XCircle,
  Zap,
} from "lucide-react";
import { useLocale } from "@/components/LocaleProvider";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type { EntityDetailResponse } from "@/lib/api/types";

type DetailTab = "overview" | "relations" | "scorecards" | "actions" | "docs";

export default function EntityDetailPage() {
  const { t } = useLocale();
  const params = useParams<{ blueprint: string; identifier: string }>();
  const blueprintId = decodeURIComponent(params.blueprint);
  const identifier = decodeURIComponent(params.identifier);
  const { pushToast } = useToast();

  const [detail, setDetail] = useState<EntityDetailResponse | null>(null);
  const [tab, setTab] = useState<DetailTab>("overview");
  const [relView, setRelView] = useState<"graph" | "table">("graph");
  const [docsDraft, setDocsDraft] = useState("");
  const [savingDocs, setSavingDocs] = useState(false);
  const [loading, setLoading] = useState(true);

  const loadDetail = useCallback(async () => {
    setLoading(true);
    try {
      const res = await pvsApi.getCatalogEntityDetail(blueprintId, identifier);
      setDetail(res);
      setDocsDraft(res.entity.docs_markdown || "");
    } catch (err) {
      pushToast(
        "error",
        "Entidade não encontrada",
        err instanceof Error ? err.message : "Erro ao carregar."
      );
    } finally {
      setLoading(false);
    }
  }, [blueprintId, identifier, pushToast]);

  useEffect(() => {
    void loadDetail();
  }, [loadDetail]);

  async function handleSaveDocs() {
    setSavingDocs(true);
    try {
      await pvsApi.patchCatalogEntity(blueprintId, identifier, {
        docs_markdown: docsDraft,
      });
      await loadDetail();
      pushToast("success", "Tech Docs atualizados", "Markdown salvo no Context Lake.");
    } catch (err) {
      pushToast(
        "error",
        "Erro ao salvar docs",
        err instanceof Error ? err.message : "Falha."
      );
    } finally {
      setSavingDocs(false);
    }
  }

  async function runQuickDay2Action(actionId: string) {
    try {
      const res = await pvsApi.executeSelfServiceAction(actionId, {
        entity_identifier: identifier,
        inputs: {
          entity_identifier: identifier,
          replicas: Number(detail?.entity.properties.replicas ?? 2) + 1,
          reason: "Triggered from Entity Detail Day-2 menu",
          incident_id: "INC-AUTO",
          justification: "Quick entity action",
        },
      });
      await loadDetail();
      pushToast(
        "success",
        `Action ${res.status}`,
        `${res.action_title} (${res.action_run_id})`
      );
    } catch (err) {
      pushToast(
        "error",
        "Falha ao executar Day-2 Action",
        err instanceof Error ? err.message : "Erro."
      );
    }
  }

  if (loading || !detail) {
    return (
      <div className="pvs-card p-8 text-center text-xs text-slate-400">
        {loading ? "Carregando entidade do Context Lake..." : "Entidade não encontrada."}
      </div>
    );
  }

  const { entity, blueprint, relation_graph, scorecards, actions, action_runs } = detail;

  const flowNodes: Node[] = relation_graph.nodes.map((n, idx) => ({
    id: n.id,
    position: n.is_root
      ? { x: 260, y: 120 }
      : { x: (idx % 3) * 240 + 40, y: idx < 3 ? 10 : 250 },
    data: {
      label: `${n.title}\n[${n.blueprint_id}]`,
    },
    style: {
      background: n.is_root ? "#312e81" : "#0f172a",
      color: "#f8fafc",
      border: n.is_root ? "2px solid #818cf8" : "1px solid #334155",
      borderRadius: "10px",
      fontSize: "11px",
      padding: "8px 12px",
      whiteSpace: "pre-line",
    },
  }));

  const flowEdges: Edge[] = relation_graph.edges.map((e) => ({
    id: e.id,
    source: e.source,
    target: e.target,
    label: e.label,
    animated: true,
    style: { stroke: "#818cf8" },
  }));

  const primaryLevel = scorecards[0]?.result?.level ?? null;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="space-y-1">
          <Link
            href="/software-catalog"
            className="inline-flex items-center gap-1 text-xs text-slate-400 hover:text-white"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            Voltar ao Software Catalog
          </Link>
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 data-testid="page-heading" className="text-2xl font-bold text-white">
              {entity.title}
            </h1>
            <span className="rounded-full border border-sky-400/40 bg-sky-500/15 px-2.5 py-0.5 text-[10px] font-mono text-sky-200">
              {t("page.software_catalog_detail.badge")}
            </span>
            <span className="rounded-full border border-indigo-400/40 bg-indigo-500/15 px-2.5 py-0.5 text-xs font-mono text-indigo-200">
              {blueprint?.title ?? entity.blueprint_id}
            </span>
            {primaryLevel && (
              <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-0.5 text-xs font-semibold text-emerald-200">
                <Award className="h-3.5 w-3.5" aria-hidden="true" />
                {primaryLevel}
              </span>
            )}
            {entity.ttl_expires_at && (
              <span
                className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-mono ${
                  entity.ttl_expired
                    ? "border-rose-500/50 bg-rose-500/15 text-rose-200"
                    : "border-purple-500/40 bg-purple-500/15 text-purple-200"
                }`}
              >
                <Clock className="h-3 w-3" aria-hidden="true" />
                TTL: {entity.ttl_expired ? "EXPIRED" : entity.ttl_expires_at.slice(0, 16)}
              </span>
            )}
          </div>
          <div className="text-xs text-slate-400 font-mono">
            {entity.blueprint_id}/{entity.identifier} · owner: {entity.team || "unassigned"}
          </div>
        </div>

        <Link
          href="/self-service"
          className="inline-flex items-center gap-1.5 rounded-lg border border-amber-400/50 bg-amber-500/15 px-3.5 py-2 text-xs font-semibold text-amber-200 hover:bg-amber-500/25"
        >
          <Zap className="h-3.5 w-3.5" aria-hidden="true" />
          Self-Service Hub
        </Link>
      </div>

      {/* Port-Style Segmented Pill Tabs */}
      <div className="flex flex-wrap gap-1.5 border-b border-[var(--pvs-border)] pb-3 text-xs">
        {(
          [
            ["overview", "Overview & Computed Props", Boxes],
            ["relations", `Related Entities (${relation_graph.nodes.length - 1})`, GitFork],
            ["scorecards", `Scorecards (${scorecards.length})`, Award],
            ["actions", `Day-2 Actions & Runs (${action_runs.length})`, Zap],
            ["docs", "Tech Docs (Markdown)", FileText],
          ] as const
        ).map(([key, label, Icon]) => (
          <button
            key={key}
            type="button"
            onClick={() => setTab(key)}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium transition-colors ${
              tab === key
                ? "bg-indigo-600 text-white"
                : "text-slate-400 hover:bg-slate-800 hover:text-white"
            }`}
          >
            <Icon className="h-3.5 w-3.5" aria-hidden="true" />
            {label}
          </button>
        ))}
      </div>

      {/* Tab 1: Overview */}
      {tab === "overview" && (
        <div className="grid gap-6 lg:grid-cols-2 text-xs">
          <section className="pvs-card p-5 space-y-3">
            <h2 className="text-sm font-semibold text-white">Entity Properties</h2>
            <dl className="divide-y divide-slate-800/80">
              {Object.entries(entity.properties).map(([k, v]) => (
                <div key={k} className="py-2 flex items-center justify-between gap-4">
                  <dt className="font-mono text-slate-400">{k}</dt>
                  <dd className="font-mono text-slate-100 text-right">{String(v)}</dd>
                </div>
              ))}
            </dl>
          </section>

          <section className="pvs-card p-5 space-y-3">
            <h2 className="text-sm font-semibold text-white">
              Computed Properties (Mirror · Calculation · Aggregation)
            </h2>
            {Object.keys(entity.computed_properties ?? {}).length === 0 ? (
              <p className="text-slate-400">
                Este Blueprint não define Mirror/Calculation/Aggregation properties.
              </p>
            ) : (
              <div className="space-y-2">
                {Object.entries(entity.computed_properties ?? {}).map(([k, item]) => (
                  <div
                    key={k}
                    className="rounded-lg border border-purple-500/30 bg-purple-950/20 p-3 flex items-center justify-between"
                  >
                    <div>
                      <div className="font-semibold text-white">{item.title}</div>
                      <span className="font-mono text-[10px] uppercase text-purple-300">
                        {item.kind} · {k}
                      </span>
                    </div>
                    <div className="font-mono text-sm font-bold text-purple-200">
                      {item.value === null || item.value === undefined
                        ? "—"
                        : `${String(item.value)}${item.unit ? ` ${item.unit}` : ""}`}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      )}

      {/* Tab 2: Related Entities (Graph / Table Toggle) */}
      {tab === "relations" && (
        <section className="pvs-card p-5 space-y-4 text-xs">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white">
              Dependency &amp; Relation Topology
            </h2>
            <div className="flex gap-1 rounded-lg bg-slate-900 p-1">
              <button
                type="button"
                onClick={() => setRelView("graph")}
                className={`rounded px-2.5 py-1 ${
                  relView === "graph" ? "bg-indigo-600 text-white" : "text-slate-400"
                }`}
              >
                Graph
              </button>
              <button
                type="button"
                onClick={() => setRelView("table")}
                className={`rounded px-2.5 py-1 ${
                  relView === "table" ? "bg-indigo-600 text-white" : "text-slate-400"
                }`}
              >
                Table
              </button>
            </div>
          </div>

          {relView === "graph" ? (
            <div className="h-80 w-full rounded-xl border border-slate-800 bg-slate-950 overflow-hidden">
              <ReactFlow nodes={flowNodes} edges={flowEdges} fitView>
                <Background />
                <Controls />
              </ReactFlow>
            </div>
          ) : (
            <div className="space-y-2">
              {relation_graph.nodes
                .filter((n) => !n.is_root)
                .map((n) => (
                  <Link
                    key={n.id}
                    href={`/software-catalog/${n.blueprint_id}/${n.identifier}`}
                    className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-900/60 px-4 py-2.5 hover:border-indigo-500/40"
                  >
                    <div>
                      <div className="font-semibold text-white">{n.title}</div>
                      <div className="font-mono text-[11px] text-slate-400">
                        {n.blueprint_id}/{n.identifier} · {n.team || "unassigned"}
                      </div>
                    </div>
                    <span className="text-indigo-300">Abrir →</span>
                  </Link>
                ))}
            </div>
          )}
        </section>
      )}

      {/* Tab 3: Scorecards */}
      {tab === "scorecards" && (
        <div className="space-y-4 text-xs">
          {scorecards.map((sc) => (
            <section key={sc.scorecard_id} className="pvs-card p-5 space-y-3">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold text-white">{sc.title}</h2>
                <span className="rounded-full bg-emerald-500/15 border border-emerald-500/40 px-2.5 py-0.5 font-semibold text-emerald-200">
                  Level: {sc.result?.level ?? "Basic"}
                </span>
              </div>
              <div className="space-y-1.5">
                {(sc.result?.checks ?? []).map((chk) => (
                  <div
                    key={chk.rule_id}
                    className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-900/60 px-3 py-2"
                  >
                    <span className="flex items-center gap-2 text-slate-200">
                      {chk.passed ? (
                        <CheckCircle2 className="h-4 w-4 text-emerald-400" aria-hidden="true" />
                      ) : (
                        <XCircle className="h-4 w-4 text-rose-400" aria-hidden="true" />
                      )}
                      {chk.title}
                    </span>
                    <span className="font-mono text-[11px] text-slate-400">
                      {chk.level} · actual={String(chk.actual ?? "null")}
                    </span>
                  </div>
                ))}
              </div>
            </section>
          ))}
        </div>
      )}

      {/* Tab 4: Day-2 Actions & Runs */}
      {tab === "actions" && (
        <div className="grid gap-6 lg:grid-cols-2 text-xs">
          <section className="pvs-card p-5 space-y-3">
            <h2 className="text-sm font-semibold text-white">Available Day-2 Actions</h2>
            {actions.map((act) => (
              <div
                key={act.action_id}
                className="rounded-lg border border-slate-800 bg-slate-900/60 p-3 flex items-center justify-between gap-3"
              >
                <div>
                  <div className="font-semibold text-white">{act.title}</div>
                  <div className="text-slate-400">{act.description}</div>
                </div>
                <button
                  type="button"
                  onClick={() => void runQuickDay2Action(act.action_id)}
                  className="shrink-0 rounded-lg bg-amber-600 px-3 py-1.5 font-semibold text-white hover:bg-amber-500"
                >
                  {act.cta_label}
                </button>
              </div>
            ))}
          </section>

          <section className="pvs-card p-5 space-y-3">
            <h2 className="text-sm font-semibold text-white">Action Execution History</h2>
            {action_runs.length === 0 ? (
              <p className="text-slate-400">Nenhuma execução registrada para esta entidade.</p>
            ) : (
              action_runs.map((r) => (
                <div
                  key={r.action_run_id}
                  className="rounded-lg border border-slate-800 bg-slate-900/60 p-3 space-y-1"
                >
                  <div className="flex justify-between">
                    <span className="font-semibold text-white">{r.action_title}</span>
                    <span className="font-mono text-indigo-300">{r.status}</span>
                  </div>
                  <div className="text-[11px] text-slate-400">
                    Triggered by {r.triggered_by} · {new Date(r.created_at).toLocaleString()}
                  </div>
                </div>
              ))
            )}
          </section>
        </div>
      )}

      {/* Tab 5: Tech Docs */}
      {tab === "docs" && (
        <section className="pvs-card p-5 space-y-3 text-xs">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white">
              Entity Runbook &amp; Technical Documentation (Markdown)
            </h2>
            <button
              type="button"
              disabled={savingDocs}
              onClick={() => void handleSaveDocs()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              <Save className="h-3.5 w-3.5" aria-hidden="true" />
              {savingDocs ? "Salvando..." : "Salvar Markdown"}
            </button>
          </div>
          <textarea
            rows={12}
            value={docsDraft}
            onChange={(e) => setDocsDraft(e.target.value)}
            className="pvs-input w-full p-3 font-mono text-xs"
            placeholder="# Service Runbook..."
          />
        </section>
      )}
    </div>
  );
}
