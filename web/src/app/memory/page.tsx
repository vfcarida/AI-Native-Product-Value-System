"use client";

import { useLocale } from "@/components/LocaleProvider";
import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  Background,
  Controls,
  MiniMap,
  ReactFlow,
  type Edge,
  type Node,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import {
  Brain,
  Check,
  Inbox,
  Network,
  Plus,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { usePortalSession } from "@/components/PortalShell";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type {
  MemoryListResponse,
  UnifiedGraphNode,
  UnifiedMemoryGraphResponse,
} from "@/lib/api/types";

const NODE_COLORS: Record<string, string> = {
  initiative: "#6366f1",
  memory: "#10b981",
  simulation: "#8b5cf6",
};

export default function MemoryHubPage() {
  const { t } = useLocale();
  const { activeInitiativeId, openCopilot, sessionVersion } = usePortalSession();
  const { pushToast } = useToast();

  const [tab, setTab] = useState<"facts" | "graph">("facts");
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [memData, setMemData] = useState<MemoryListResponse | null>(null);
  const [graphData, setGraphData] = useState<UnifiedMemoryGraphResponse | null>(null);
  const [selectedNode, setSelectedNode] = useState<UnifiedGraphNode | null>(null);
  const [graphQuery, setGraphQuery] = useState("");
  const [loading, setLoading] = useState(true);

  const [newContent, setNewContent] = useState("");
  const [newScope, setNewScope] = useState("product");
  const [newCategory, setNewCategory] = useState("customer_insight");
  const [newProvenance, setNewProvenance] = useState("Product Trio workshop");

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [mRes, gRes] = await Promise.all([
        pvsApi.listMemories(statusFilter ? { status: statusFilter } : undefined),
        pvsApi.getUnifiedMemoryGraph(graphQuery),
      ]);
      setMemData(mRes);
      setGraphData(gRes);
    } catch (err) {
      pushToast(
        "error",
        "Falha ao carregar Memória",
        err instanceof Error ? err.message : "Erro de conexão"
      );
    } finally {
      setLoading(false);
    }
  }, [statusFilter, graphQuery, pushToast]);

  useEffect(() => {
    void loadAll();
  }, [loadAll, sessionVersion]);

  async function handleCreateMemory(e: React.FormEvent) {
    e.preventDefault();
    if (!newContent.trim()) return;
    try {
      await pvsApi.createMemory({
        content: newContent,
        initiative_id: activeInitiativeId,
        scope: newScope,
        category: newCategory,
        provenance: newProvenance,
        status: "approved",
      });
      setNewContent("");
      pushToast("success", "Memória gravada", "Fato assinado com SHA-256 (OWASP ASI06).");
      await loadAll();
    } catch (err) {
      pushToast(
        "error",
        "Erro ao salvar memória",
        err instanceof Error ? err.message : "Falha ao gravar"
      );
    }
  }

  async function handleReview(memoryId: string, decision: "approve" | "reject") {
    try {
      await pvsApi.reviewMemory(memoryId, decision);
      pushToast(
        "success",
        decision === "approve" ? "Aprovada no Memory Inbox" : "Rejeitada",
        "Memória compartilhada atualizada."
      );
      await loadAll();
    } catch (err) {
      pushToast(
        "error",
        "Falha na revisão",
        err instanceof Error ? err.message : "Erro"
      );
    }
  }

  async function handleDelete(memoryId: string) {
    try {
      await pvsApi.deleteMemory(memoryId);
      await loadAll();
    } catch (err) {
      pushToast(
        "error",
        "Falha ao excluir",
        err instanceof Error ? err.message : "Erro"
      );
    }
  }

  const flowNodes: Node[] = useMemo(() => {
    const items = graphData?.nodes ?? [];
    const cols = 4;
    return items.map((n, idx) => {
      const col = idx % cols;
      const row = Math.floor(idx / cols);
      const borderColor = NODE_COLORS[n.kind] ?? "#0ea5e9";
      return {
        id: n.id,
        position: { x: col * 240, y: row * 120 },
        data: { label: `[${n.kind}] ${n.label}` },
        style: {
          background: "#0f172a",
          color: "#f1f5f9",
          border: `1.5px solid ${borderColor}`,
          borderRadius: 10,
          fontSize: 11,
          padding: 8,
          width: 210,
        },
      };
    });
  }, [graphData]);

  const flowEdges: Edge[] = useMemo(() => {
    return (graphData?.edges ?? []).map((e) => ({
      id: e.id,
      source: e.source,
      target: e.target,
      label: e.label,
      animated: e.label === "learned" || e.label === "validated_by",
      style: { stroke: "#64748b" },
    }));
  }, [graphData]);

  const pendingMemories = (memData?.memories ?? []).filter(
    (m) => m.status === "pending_review"
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white flex items-center gap-2.5" data-testid="page-heading">
          <Brain className="h-6 w-6 text-emerald-400" aria-hidden="true" />
          {t("page.memory.title")}</h1>
          <p className="text-sm text-slate-400 mt-1">
            Memória compartilhada inspecionável (Memory Inbox com aprovação humana + SHA-256
            OWASP ASI06) e Grafo Visual conectando Iniciativas, Simulações e Código.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => openCopilot("Consulte a memória do produto e o Context Graph atual")}
            className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-3 py-2 text-xs font-semibold text-indigo-200 hover:bg-indigo-500/25"
          >
            <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
            Consultar via Co-Pilot
          </button>
          <button
            type="button"
            onClick={() => void loadAll()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-2 text-xs text-slate-200 hover:bg-slate-800"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Atualizar
          </button>
        </div>
      </div>

      {/* KPI Summary Strip */}
      {memData && (
        <div className="grid gap-3 sm:grid-cols-4 text-xs">
          <div className="pvs-card p-3.5">
            <div className="text-slate-400">Fatos Aprovados</div>
            <div className="text-xl font-bold text-emerald-300 mt-1">
              {memData.summary.approved}
            </div>
          </div>
          <div className="pvs-card p-3.5">
            <div className="text-slate-400">Memory Inbox (Pendentes)</div>
            <div className="text-xl font-bold text-amber-300 mt-1">
              {memData.summary.pending_review}
            </div>
          </div>
          <div className="pvs-card p-3.5">
            <div className="text-slate-400">Nós no Grafo Unificado</div>
            <div className="text-xl font-bold text-indigo-300 mt-1">
              {graphData?.node_count ?? 0}
            </div>
          </div>
          <div className="pvs-card p-3.5">
            <div className="text-slate-400 flex items-center gap-1">
              <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
              Integridade ASI06
            </div>
            <div className="text-xl font-bold text-white mt-1">
              {memData.summary.integrity_failures === 0 ? "100% íntegra" : "Alerta"}
            </div>
          </div>
        </div>
      )}

      {/* View Switcher */}
      <div className="flex gap-2 border-b border-[var(--pvs-border)] pb-2">
        <button
          type="button"
          onClick={() => setTab("facts")}
          className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold ${
            tab === "facts"
              ? "bg-indigo-600 text-white"
              : "text-slate-300 hover:bg-slate-800"
          }`}
        >
          <Inbox className="h-3.5 w-3.5" aria-hidden="true" />
          Memory Inbox &amp; Fatos ({memData?.count ?? 0})
        </button>
        <button
          type="button"
          onClick={() => setTab("graph")}
          className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold ${
            tab === "graph"
              ? "bg-indigo-600 text-white"
              : "text-slate-300 hover:bg-slate-800"
          }`}
        >
          <Network className="h-3.5 w-3.5" aria-hidden="true" />
          Interactive Knowledge Graph ({graphData?.node_count ?? 0})
        </button>
      </div>

      {tab === "facts" ? (
        <div className="space-y-6">
          {/* Pending Memory Inbox */}
          {pendingMemories.length > 0 && (
            <section className="pvs-card p-4 border-amber-500/40 bg-amber-500/5 space-y-3">
              <h2 className="text-sm font-semibold text-amber-200 flex items-center gap-2">
                <Inbox className="h-4 w-4" aria-hidden="true" />
                Memory Inbox — Aguardando Aprovação Humana ({pendingMemories.length})
              </h2>
              <div className="space-y-2">
                {pendingMemories.map((m) => (
                  <div
                    key={m.memory_id}
                    className="rounded-lg border border-amber-500/30 bg-slate-900/70 p-3 flex flex-wrap items-center justify-between gap-3 text-xs"
                  >
                    <div className="space-y-1 max-w-2xl">
                      <div className="text-white font-medium">{m.content}</div>
                      <div className="text-[11px] text-slate-400">
                        Fonte: {m.provenance} · escopo: <span className="font-mono">{m.scope}</span>
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => void handleReview(m.memory_id, "approve")}
                        className="inline-flex items-center gap-1 rounded-md bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500"
                      >
                        <Check className="h-3.5 w-3.5" aria-hidden="true" />
                        Aprovar
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleReview(m.memory_id, "reject")}
                        className="inline-flex items-center gap-1 rounded-md border border-slate-700 px-3 py-1.5 text-xs text-slate-300 hover:bg-slate-800"
                      >
                        <X className="h-3.5 w-3.5" aria-hidden="true" />
                        Rejeitar
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          )}

          {/* Add Memory Form */}
          <form onSubmit={handleCreateMemory} className="pvs-card p-4 space-y-3 text-xs">
            <div className="font-semibold text-white flex items-center gap-1.5">
              <Plus className="h-4 w-4 text-emerald-400" aria-hidden="true" />
              Registrar Novo Fato na Memória do Produto / Squad
            </div>
            <div className="grid gap-3 md:grid-cols-4">
              <input
                required
                aria-label="Conteúdo da memória"
                className="pvs-input md:col-span-2 px-3 py-2"
                placeholder="Ex.: Clínicas PME rejeitam fidelidade anual; preferem cobrança Pix mensal"
                value={newContent}
                onChange={(e) => setNewContent(e.target.value)}
              />
              <select
                aria-label="Escopo da memória"
                className="pvs-input px-3 py-2"
                value={newScope}
                onChange={(e) => setNewScope(e.target.value)}
              >
                <option value="product">product</option>
                <option value="squad">squad</option>
                <option value="organization">organization</option>
                <option value="repository">repository</option>
              </select>
              <select
                aria-label="Categoria da memória"
                className="pvs-input px-3 py-2"
                value={newCategory}
                onChange={(e) => setNewCategory(e.target.value)}
              >
                <option value="customer_insight">customer_insight</option>
                <option value="constraint">constraint</option>
                <option value="decision">decision</option>
                <option value="architecture">architecture</option>
                <option value="experiment">experiment</option>
              </select>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <input
                aria-label="Proveniência"
                className="pvs-input flex-1 min-w-[220px] px-3 py-1.5"
                value={newProvenance}
                onChange={(e) => setNewProvenance(e.target.value)}
                placeholder="Proveniência (ex.: Entrevista #4, Focus Group #2)"
              />
              <button
                type="submit"
                className="rounded-lg bg-emerald-600 px-4 py-1.5 font-semibold text-white hover:bg-emerald-500"
              >
                Salvar Fato
              </button>
            </div>
          </form>

          {/* All Memories List */}
          <section className="pvs-card p-4 space-y-3 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="font-semibold text-white">Fatos Armazenados</div>
              <select
                aria-label="Filtrar por status"
                className="pvs-input px-2.5 py-1 text-xs"
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
              >
                <option value="">Todos os status</option>
                <option value="approved">Aprovados</option>
                <option value="pending_review">Pendentes (Inbox)</option>
                <option value="rejected">Rejeitados</option>
              </select>
            </div>

            {loading ? (
              <p className="text-slate-400">Carregando memórias...</p>
            ) : (memData?.memories ?? []).length === 0 ? (
              <p className="text-slate-400">Nenhum fato de memória registrado ainda.</p>
            ) : (
              <div className="space-y-2">
                {(memData?.memories ?? []).map((m) => (
                  <div
                    key={m.memory_id}
                    className="rounded-lg border border-slate-800 bg-slate-900/60 p-3 flex items-start justify-between gap-3"
                  >
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="rounded bg-indigo-500/20 px-1.5 py-0.5 text-[10px] font-mono text-indigo-300">
                          {m.scope}
                        </span>
                        <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-mono text-slate-300">
                          {m.category}
                        </span>
                        <span
                          className={`rounded px-1.5 py-0.5 text-[10px] font-mono ${
                            m.status === "approved"
                              ? "bg-emerald-500/20 text-emerald-300"
                              : m.status === "pending_review"
                                ? "bg-amber-500/20 text-amber-300"
                                : "bg-rose-500/20 text-rose-300"
                          }`}
                        >
                          {m.status}
                        </span>
                        {m.integrity_verified && (
                          <span className="text-[10px] text-emerald-400 font-mono">
                            SHA-256 ✓
                          </span>
                        )}
                      </div>
                      <div className="text-slate-100">{m.content}</div>
                      <div className="text-[11px] text-slate-400">
                        Proveniência: {m.provenance}
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => void handleDelete(m.memory_id)}
                      aria-label={`Remover memória ${m.memory_id}`}
                      className="rounded p-1.5 text-slate-500 hover:bg-slate-800 hover:text-rose-400"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      ) : (
        <div className="grid gap-4 lg:grid-cols-3">
          <div className="lg:col-span-2 pvs-card p-3 space-y-3">
            <div className="flex gap-2">
              <input
                aria-label="Filtrar nós do grafo"
                className="pvs-input flex-1 px-3 py-1.5 text-xs"
                value={graphQuery}
                onChange={(e) => setGraphQuery(e.target.value)}
                placeholder="Filtrar Context Graph por símbolo, módulo ou serviço..."
              />
              <button
                type="button"
                onClick={() => void loadAll()}
                className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white"
              >
                Buscar
              </button>
            </div>
            <div className="h-[460px] rounded-lg border border-slate-800 overflow-hidden bg-slate-950">
              <ReactFlow
                nodes={flowNodes}
                edges={flowEdges}
                fitView
                onNodeClick={(_evt, node) => {
                  const found =
                    (graphData?.nodes ?? []).find((n) => n.id === node.id) ?? null;
                  setSelectedNode(found);
                }}
              >
                <Background />
                <Controls />
                <MiniMap />
              </ReactFlow>
            </div>
          </div>

          <aside className="pvs-card p-4 space-y-3 text-xs">
            <h2 className="text-sm font-semibold text-white">Inspetor de Proveniência</h2>
            {selectedNode ? (
              <div className="space-y-2">
                <div className="inline-block rounded bg-indigo-500/20 px-2 py-0.5 font-mono text-indigo-300">
                  {selectedNode.kind}
                </div>
                <div className="text-sm font-semibold text-white">{selectedNode.label}</div>
                <div className="text-slate-400">{selectedNode.subtitle}</div>
                <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-2.5 text-slate-300">
                  <div className="text-[10px] uppercase text-slate-500 mb-1">Proveniência</div>
                  {selectedNode.provenance}
                </div>
              </div>
            ) : (
              <p className="text-slate-400">
                Clique em qualquer nó no grafo (Iniciativa, Memória, Simulação ou Código) para
                inspecionar sua origem e conexões.
              </p>
            )}
          </aside>
        </div>
      )}
    </div>
  );
}
