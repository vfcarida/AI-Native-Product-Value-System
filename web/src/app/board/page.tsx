"use client";

import { useLocale } from "@/components/LocaleProvider";
import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  DndContext,
  DragEndEvent,
  KeyboardSensor,
  PointerSensor,
  useDraggable,
  useDroppable,
  useSensor,
  useSensors,
} from "@dnd-kit/core";
import {
  Bot,
  ExternalLink,
  Flame,
  GripVertical,
  Kanban,
  Link2,
  Plus,
  RefreshCw,
  Rocket,
  Sparkles,
  Trash2,
  User,
  X,
} from "lucide-react";
import { usePortalSession } from "@/components/PortalShell";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type {
  BlastRadiusResponse,
  BoardColumnName,
  WorkItemRecord,
} from "@/lib/api/types";

const BOARD_COLUMNS: ReadonlyArray<{
  id: BoardColumnName;
  label: string;
  accent: string;
}> = [
  { id: "discovery", label: "Discovery", accent: "border-sky-500/40" },
  { id: "spec_ready", label: "Spec Ready", accent: "border-indigo-500/40" },
  { id: "queued", label: "Queued", accent: "border-slate-600/60" },
  { id: "in_progress", label: "In Progress", accent: "border-purple-500/50" },
  { id: "ci_review", label: "CI & Review", accent: "border-amber-500/40" },
  { id: "green_lane", label: "Green Lane", accent: "border-emerald-500/40" },
  { id: "shipped", label: "Shipped", accent: "border-teal-500/40" },
  { id: "measuring", label: "Measuring", accent: "border-pink-500/40" },
];

function extractBlastTier(item: WorkItemRecord): string | null {
  const br = item.metadata?.blast_radius as
    | { risk_tier?: string }
    | undefined;
  return br?.risk_tier ?? null;
}

function blastBadgeClass(tier: string): string {
  if (tier === "critical" || tier === "high") {
    return "bg-rose-500/20 text-rose-200 border-rose-500/40";
  }
  if (tier === "medium") {
    return "bg-amber-500/20 text-amber-200 border-amber-500/40";
  }
  return "bg-emerald-500/20 text-emerald-200 border-emerald-500/40";
}

function DraggableBoardCard({
  item,
  onSelect,
}: {
  item: WorkItemRecord;
  onSelect: (item: WorkItemRecord) => void;
}) {
  const { attributes, listeners, setNodeRef, transform, isDragging } =
    useDraggable({
      id: item.item_id,
      data: { column: item.column_name },
    });

  const style = transform
    ? {
        transform: `translate3d(${transform.x}px, ${transform.y}px, 0)`,
      }
    : undefined;

  const isAgent = item.assignee_type === "agent";
  const blastTier = extractBlastTier(item);

  return (
    <div
      ref={setNodeRef}
      style={style}
      data-testid={`board-card-${item.item_id}`}
      className={`rounded-lg border p-3 text-xs space-y-2 transition-shadow cursor-pointer ${
        isAgent
          ? "border-purple-500/40 bg-purple-950/25 hover:border-purple-400/70"
          : "border-slate-800 bg-slate-900/80 hover:border-slate-600"
      } ${isDragging ? "opacity-60 shadow-xl ring-2 ring-indigo-500" : ""}`}
      onClick={() => onSelect(item)}
    >
      <div className="flex items-start justify-between gap-1.5">
        <span className="font-semibold text-slate-100 leading-snug line-clamp-2">
          {item.title}
        </span>
        <button
          type="button"
          {...listeners}
          {...attributes}
          aria-label={`Arrastar card ${item.title}`}
          onClick={(e) => e.stopPropagation()}
          className="shrink-0 rounded p-0.5 text-slate-500 hover:text-slate-200 cursor-grab active:cursor-grabbing"
        >
          <GripVertical className="h-3.5 w-3.5" aria-hidden="true" />
        </button>
      </div>

      <div className="flex flex-wrap items-center gap-1.5">
        <span
          className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-medium ${
            isAgent
              ? "bg-purple-500/20 text-purple-200 border border-purple-500/40"
              : "bg-slate-800 text-slate-300 border border-slate-700"
          }`}
        >
          {isAgent ? (
            <Bot className="h-3 w-3" aria-hidden="true" />
          ) : (
            <User className="h-3 w-3" aria-hidden="true" />
          )}
          {item.assignee_id || (isAgent ? "@pvs-blueprint-agent" : "Unassigned")}
        </span>

        {item.external_ref && (
          <span className="rounded bg-sky-500/15 border border-sky-500/30 px-1.5 py-0.5 font-mono text-[10px] text-sky-200">
            {item.external_ref}
          </span>
        )}

        {blastTier && (
          <span
            className={`inline-flex items-center gap-0.5 rounded border px-1.5 py-0.5 font-mono text-[10px] uppercase ${blastBadgeClass(
              blastTier
            )}`}
          >
            <Flame className="h-2.5 w-2.5" aria-hidden="true" />
            {blastTier}
          </span>
        )}
      </div>

      {item.run_id && (
        <div className="pt-1 border-t border-slate-800/80 flex items-center justify-between text-[10px]">
          <span className="text-slate-400 font-mono truncate">{item.run_id}</span>
          <Link
            href={`/runs/${item.run_id}`}
            onClick={(e) => e.stopPropagation()}
            className="inline-flex items-center gap-0.5 text-indigo-300 hover:text-indigo-200 font-semibold"
          >
            Run
            <ExternalLink className="h-2.5 w-2.5" aria-hidden="true" />
          </Link>
        </div>
      )}
    </div>
  );
}

function DroppableBoardColumn({
  col,
  items,
  onSelectItem,
}: {
  col: { id: BoardColumnName; label: string; accent: string };
  items: WorkItemRecord[];
  onSelectItem: (item: WorkItemRecord) => void;
}) {
  const { setNodeRef, isOver } = useDroppable({ id: col.id });

  return (
    <div
      ref={setNodeRef}
      data-testid={`board-col-${col.id}`}
      className={`flex flex-col w-64 shrink-0 rounded-xl border bg-slate-950/60 transition-colors ${
        isOver ? "border-indigo-400 bg-indigo-950/25" : "border-slate-800/90"
      }`}
    >
      <div
        className={`flex items-center justify-between px-3 py-2.5 border-b-2 ${col.accent}`}
      >
        <span className="text-xs font-semibold text-white">{col.label}</span>
        <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[10px] font-mono text-slate-300">
          {items.length}
        </span>
      </div>
      <div className="p-2.5 space-y-2.5 min-h-[280px] flex-1">
        {items.map((item) => (
          <DraggableBoardCard
            key={item.item_id}
            item={item}
            onSelect={onSelectItem}
          />
        ))}
        {items.length === 0 && (
          <div className="rounded-lg border border-dashed border-slate-800/80 p-4 text-center text-[11px] text-slate-600">
            Arraste cards aqui
          </div>
        )}
      </div>
    </div>
  );
}

export default function ProductDeliveryBoardPage() {
  const { t } = useLocale();
  const { activeInitiativeId, initiatives, openCopilot, sessionVersion } =
    usePortalSession();
  const { pushToast } = useToast();

  const [items, setItems] = useState<WorkItemRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [filterByInitiative, setFilterByInitiative] = useState(false);
  const [assigneeFilter, setAssigneeFilter] = useState<"all" | "human" | "agent">(
    "all"
  );

  // Create card bar
  const [showNewForm, setShowNewForm] = useState(false);
  const [newTitle, setNewTitle] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [newColumn, setNewColumn] = useState<BoardColumnName>("queued");
  const [newPaths, setNewPaths] = useState("");

  // Selected card drawer
  const [selectedItemId, setSelectedItemId] = useState<string | null>(null);
  const [agentId, setAgentId] = useState("@pvs-blueprint-agent");
  const [budgetTier, setBudgetTier] = useState<"$" | "$$" | "$$$">("$$");
  const [agentPaths, setAgentPaths] = useState("");
  const [requireApproval, setRequireApproval] = useState(true);
  const [assigningAgent, setAssigningAgent] = useState(false);
  const [lastBlast, setLastBlast] = useState<BlastRadiusResponse | null>(null);

  // External tracker sync
  const [syncProvider, setSyncProvider] = useState<
    "linear" | "jira" | "github_issues"
  >("linear");
  const [syncProjectKey, setSyncProjectKey] = useState("PVS");
  const [syncingExternal, setSyncingExternal] = useState(false);

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
    useSensor(KeyboardSensor)
  );

  const activeInitiative =
    initiatives.find((i) => i.initiative_id === activeInitiativeId) ?? null;

  const loadItems = useCallback(async () => {
    setLoading(true);
    try {
      const res = await pvsApi.listBoardItems({
        initiativeId:
          filterByInitiative && activeInitiativeId
            ? activeInitiativeId
            : undefined,
      });
      setItems(res.items);
    } catch {
      // unauthenticated or offline
    } finally {
      setLoading(false);
    }
  }, [activeInitiativeId, filterByInitiative]);

  useEffect(() => {
    void loadItems();
  }, [loadItems, sessionVersion]);

  const selectedItem =
    items.find((i) => i.item_id === selectedItemId) ?? null;

  function openItemDrawer(item: WorkItemRecord) {
    setSelectedItemId(item.item_id);
    const existingPaths = Array.isArray(item.metadata?.target_paths)
      ? (item.metadata.target_paths as string[]).join(", ")
      : "";
    setAgentPaths(existingPaths);
    const existingBlast = item.metadata?.blast_radius as
      | BlastRadiusResponse
      | undefined;
    setLastBlast(existingBlast ?? null);
  }

  async function moveItemToColumn(itemId: string, nextCol: BoardColumnName) {
    const current = items.find((i) => i.item_id === itemId);
    if (!current || current.column_name === nextCol) return;

    setItems((prev) =>
      prev.map((i) =>
        i.item_id === itemId ? { ...i, column_name: nextCol } : i
      )
    );
    try {
      const updated = await pvsApi.updateBoardItem(itemId, {
        column_name: nextCol,
      });
      setItems((prev) =>
        prev.map((i) => (i.item_id === updated.item_id ? updated : i))
      );
    } catch (err) {
      setItems((prev) =>
        prev.map((i) =>
          i.item_id === itemId ? { ...i, column_name: current.column_name } : i
        )
      );
      pushToast(
        "error",
        "Falha ao mover card",
        err instanceof Error ? err.message : "Erro ao mover card."
      );
    }
  }

  function handleDragEnd(event: DragEndEvent) {
    const { active, over } = event;
    if (!over) return;
    const targetCol = over.id as BoardColumnName;
    if (BOARD_COLUMNS.some((c) => c.id === targetCol)) {
      void moveItemToColumn(String(active.id), targetCol);
    }
  }

  async function handleCreateCard(e: React.FormEvent) {
    e.preventDefault();
    if (!newTitle.trim()) return;
    try {
      const paths = newPaths
        .split(",")
        .map((p) => p.trim())
        .filter(Boolean);
      const created = await pvsApi.createBoardItem({
        title: newTitle.trim(),
        description: newDesc.trim(),
        initiative_id: activeInitiativeId,
        column_name: newColumn,
        target_paths: paths,
      });
      setItems((prev) => [created, ...prev]);
      setNewTitle("");
      setNewDesc("");
      setNewPaths("");
      setShowNewForm(false);
      pushToast("success", "Card criado", `Adicionado na coluna ${newColumn}.`);
    } catch (err) {
      pushToast(
        "error",
        "Erro ao criar card",
        err instanceof Error ? err.message : "Não foi possível criar o card."
      );
    }
  }

  async function handleAssignAgent(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedItem) return;
    setAssigningAgent(true);
    try {
      const paths = agentPaths
        .split(",")
        .map((p) => p.trim())
        .filter(Boolean);
      const res = await pvsApi.assignBoardItemToAgent(selectedItem.item_id, {
        agent_id: agentId,
        budget_tier: budgetTier,
        target_paths: paths,
        require_human_approval: requireApproval,
      });
      setItems((prev) =>
        prev.map((i) => (i.item_id === res.item.item_id ? res.item : i))
      );
      setLastBlast(res.blast_radius);
      pushToast(
        "success",
        "Agente Autônomo atribuído",
        `Run ${res.run_id} iniciado e card movido para In Progress.`
      );
    } catch (err) {
      pushToast(
        "error",
        "Falha ao atribuir agente",
        err instanceof Error ? err.message : "Erro ao disparar agente."
      );
    } finally {
      setAssigningAgent(false);
    }
  }

  async function handleSyncExternal(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedItem) return;
    setSyncingExternal(true);
    try {
      const res = await pvsApi.syncBoardItemExternal(selectedItem.item_id, {
        provider: syncProvider,
        project_key: syncProjectKey.trim() || "PVS",
      });
      setItems((prev) =>
        prev.map((i) => (i.item_id === res.item.item_id ? res.item : i))
      );
      pushToast(
        "success",
        "Sincronizado com Tracker Externo",
        `Referência ${res.external_ref} (${res.provider}) vinculada ao card.`
      );
    } catch (err) {
      pushToast(
        "error",
        "Falha na sincronização externa",
        err instanceof Error ? err.message : "Erro ao sincronizar tracker."
      );
    } finally {
      setSyncingExternal(false);
    }
  }

  async function handleDeleteCard(itemId: string) {
    try {
      await pvsApi.deleteBoardItem(itemId);
      setItems((prev) => prev.filter((i) => i.item_id !== itemId));
      setSelectedItemId(null);
      pushToast("info", "Card removido", "Removido do Product Delivery Board.");
    } catch (err) {
      pushToast(
        "error",
        "Falha ao remover card",
        err instanceof Error ? err.message : "Erro ao deletar."
      );
    }
  }

  const visibleItems = items.filter((it) => {
    if (assigneeFilter !== "all" && it.assignee_type !== assigneeFilter) {
      return false;
    }
    return true;
  });

  const agentCount = items.filter((i) => i.assignee_type === "agent").length;
  const humanCount = items.length - agentCount;

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white flex items-center gap-2.5" data-testid="page-heading">
          <Kanban className="h-6 w-6 text-indigo-400" aria-hidden="true" />
          {t("page.board.title")}</h1>
          <p className="text-sm text-slate-400">
            Kanban unificado de 8 estágios (Discovery → Measuring) com drag-and-drop,
            atribuição a humanos ou agentes autônomos e sync bidirecional Linear/Jira/GitHub.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() =>
              openCopilot(
                "Quais cards do Delivery Board são bons candidatos para atribuição ao agente autônomo?"
              )
            }
            className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-400/40 bg-indigo-500/15 px-3 py-2 text-xs font-semibold text-indigo-200 hover:bg-indigo-500/25"
          >
            <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
            Triagem com Co-Pilot
          </button>
          <button
            type="button"
            onClick={() => setShowNewForm((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            Novo Card
          </button>
          <button
            type="button"
            onClick={() => void loadItems()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-2 text-xs text-slate-200 hover:bg-slate-800"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
            Atualizar
          </button>
        </div>
      </header>

      {/* Filter & Summary Bar */}
      <div className="pvs-card px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          {(["all", "human", "agent"] as const).map((mode) => (
            <button
              key={mode}
              type="button"
              onClick={() => setAssigneeFilter(mode)}
              className={`rounded-md px-2.5 py-1 font-medium transition-colors ${
                assigneeFilter === mode
                  ? "bg-indigo-600 text-white"
                  : "bg-slate-900 text-slate-400 hover:text-white"
              }`}
            >
              {mode === "all"
                ? `Todos (${items.length})`
                : mode === "human"
                ? `Humanos (${humanCount})`
                : `Agentes (${agentCount})`}
            </button>
          ))}
          {activeInitiative && (
            <label className="ml-2 inline-flex items-center gap-1.5 text-slate-300 cursor-pointer">
              <input
                type="checkbox"
                checked={filterByInitiative}
                onChange={(e) => setFilterByInitiative(e.target.checked)}
                className="rounded border-slate-700"
              />
              Somente iniciativa: <strong>{activeInitiative.title}</strong>
            </label>
          )}
        </div>
        <div className="text-[11px] text-slate-400">
          Clique em um card para atribuir a <code>@pvs-blueprint-agent</code> ou
          sincronizar com Linear/Jira/GitHub.
        </div>
      </div>

      {/* Create Card Inline Form */}
      {showNewForm && (
        <form
          onSubmit={handleCreateCard}
          className="pvs-card p-5 space-y-3 text-xs border-indigo-500/40"
        >
          <div className="text-sm font-semibold text-white">Novo Card no Board</div>
          <div className="grid gap-3 md:grid-cols-3">
            <label className="block space-y-1">
              <span className="text-slate-300">Título</span>
              <input
                className="pvs-input w-full px-3 py-2"
                placeholder="Ex.: Implementar idempotency key no webhook Pix"
                value={newTitle}
                onChange={(e) => setNewTitle(e.target.value)}
                required
              />
            </label>
            <label className="block space-y-1">
              <span className="text-slate-300">Coluna Inicial</span>
              <select
                className="pvs-input w-full px-3 py-2"
                value={newColumn}
                onChange={(e) => setNewColumn(e.target.value as BoardColumnName)}
              >
                {BOARD_COLUMNS.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="block space-y-1">
              <span className="text-slate-300">
                Arquivos-alvo (opcional, p/ Blast Radius)
              </span>
              <input
                className="pvs-input w-full px-3 py-2 font-mono"
                placeholder="src/product_value_system/api/routes/runs.py"
                value={newPaths}
                onChange={(e) => setNewPaths(e.target.value)}
              />
            </label>
          </div>
          <label className="block space-y-1">
            <span className="text-slate-300">Descrição / Critérios</span>
            <textarea
              rows={2}
              className="pvs-input w-full px-3 py-2"
              value={newDesc}
              onChange={(e) => setNewDesc(e.target.value)}
            />
          </label>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowNewForm(false)}
              className="rounded-lg border border-slate-700 px-3 py-1.5 text-slate-300"
            >
              Cancelar
            </button>
            <button
              type="submit"
              className="rounded-lg bg-indigo-600 px-4 py-1.5 font-semibold text-white hover:bg-indigo-500"
            >
              Adicionar Card
            </button>
          </div>
        </form>
      )}

      {/* 8-Column Horizontal Kanban with @dnd-kit/core */}
      <DndContext sensors={sensors} onDragEnd={handleDragEnd}>
        <div
          data-testid="delivery-board-grid"
          className="flex gap-3 overflow-x-auto pb-4"
        >
          {BOARD_COLUMNS.map((col) => (
            <DroppableBoardColumn
              key={col.id}
              col={col}
              items={visibleItems.filter((i) => i.column_name === col.id)}
              onSelectItem={openItemDrawer}
            />
          ))}
        </div>
      </DndContext>

      {/* Slide-Over Card Detail Drawer */}
      {selectedItem && (
        <div
          className="fixed inset-0 z-50 flex justify-end bg-black/60"
          onClick={(e) => {
            if (e.target === e.currentTarget) setSelectedItemId(null);
          }}
        >
          <aside
            role="dialog"
            aria-modal="true"
            aria-label="Detalhes do Card"
            data-testid="board-card-drawer"
            className="w-full max-w-lg h-full overflow-y-auto border-l border-[var(--pvs-border)] bg-[var(--pvs-surface)] p-6 space-y-5 text-xs shadow-2xl"
          >
            <div className="flex items-start justify-between gap-3">
              <div className="space-y-1">
                <div className="font-mono text-[11px] text-slate-400">
                  {selectedItem.item_id}
                  {selectedItem.spec_id ? ` · ${selectedItem.spec_id}` : ""}
                </div>
                <h2 className="text-base font-bold text-white">
                  {selectedItem.title}
                </h2>
              </div>
              <button
                type="button"
                aria-label="Fechar detalhes"
                onClick={() => setSelectedItemId(null)}
                className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-white"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>

            {selectedItem.description && (
              <p className="rounded-lg border border-slate-800 bg-slate-900/60 p-3 text-slate-300 whitespace-pre-wrap">
                {selectedItem.description}
              </p>
            )}

            {/* Accessible Column Mover */}
            <div className="space-y-1.5">
              <label className="text-slate-300 font-medium block">
                Coluna do Ciclo de Vida
              </label>
              <select
                aria-label="Mover coluna do card"
                className="pvs-input w-full px-3 py-2"
                value={selectedItem.column_name}
                onChange={(e) =>
                  void moveItemToColumn(
                    selectedItem.item_id,
                    e.target.value as BoardColumnName
                  )
                }
              >
                {BOARD_COLUMNS.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.label}
                  </option>
                ))}
              </select>
            </div>

            {/* Assign to Autonomous Agent */}
            <form
              onSubmit={handleAssignAgent}
              className="rounded-xl border border-purple-500/35 bg-purple-950/20 p-4 space-y-3"
            >
              <div className="flex items-center justify-between">
                <span className="font-semibold text-purple-200 flex items-center gap-1.5">
                  <Rocket className="h-4 w-4" aria-hidden="true" />
                  Atribuir a Agente Autônomo (AI Fabric)
                </span>
                {selectedItem.run_id && (
                  <Link
                    href={`/runs/${selectedItem.run_id}`}
                    className="inline-flex items-center gap-1 text-[11px] font-semibold text-indigo-300 underline"
                  >
                    Abrir Run {selectedItem.run_id.slice(0, 10)}
                    <ExternalLink className="h-3 w-3" aria-hidden="true" />
                  </Link>
                )}
              </div>

              <div className="grid grid-cols-2 gap-2">
                <label className="block space-y-1">
                  <span className="text-slate-300">Agente</span>
                  <select
                    className="pvs-input w-full px-2.5 py-1.5"
                    value={agentId}
                    onChange={(e) => setAgentId(e.target.value)}
                  >
                    <option value="@pvs-blueprint-agent">
                      @pvs-blueprint-agent
                    </option>
                    <option value="@pvs-spec-agent">@pvs-spec-agent</option>
                    <option value="@pvs-refactor-agent">
                      @pvs-refactor-agent
                    </option>
                  </select>
                </label>
                <label className="block space-y-1">
                  <span className="text-slate-300">Budget Tier</span>
                  <select
                    className="pvs-input w-full px-2.5 py-1.5"
                    value={budgetTier}
                    onChange={(e) =>
                      setBudgetTier(e.target.value as "$" | "$$" | "$$$")
                    }
                  >
                    <option value="$">$ (Low / Fast)</option>
                    <option value="$$">$$ (Balanced)</option>
                    <option value="$$$">$$$ (Deep / Frontier)</option>
                  </select>
                </label>
              </div>

              <label className="block space-y-1">
                <span className="text-slate-300">
                  Target Paths (calcula Blast Radius no Context Graph)
                </span>
                <input
                  className="pvs-input w-full px-2.5 py-1.5 font-mono"
                  placeholder="src/product_value_system/api/routes/runs.py"
                  value={agentPaths}
                  onChange={(e) => setAgentPaths(e.target.value)}
                />
              </label>

              <label className="inline-flex items-center gap-2 text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={requireApproval}
                  onChange={(e) => setRequireApproval(e.target.checked)}
                />
                Exigir aprovação humana (HITL Gate) antes do merge
              </label>

              <button
                type="submit"
                disabled={assigningAgent}
                className="w-full rounded-lg bg-purple-600 px-3 py-2 font-semibold text-white hover:bg-purple-500 disabled:opacity-50"
              >
                {assigningAgent
                  ? "Calculando Blast Radius & Iniciando Run..."
                  : "Disparar Agente Autônomo"}
              </button>

              {lastBlast && (
                <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3 space-y-1.5">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-slate-200">
                      Context Graph Blast Radius
                    </span>
                    <span
                      className={`rounded border px-2 py-0.5 font-mono uppercase text-[10px] ${blastBadgeClass(
                        lastBlast.risk_tier
                      )}`}
                    >
                      {lastBlast.risk_tier} (score {lastBlast.blast_radius_score})
                    </span>
                  </div>
                  <div className="text-[11px] text-slate-400">
                    Diretos: {lastBlast.directly_affected_count} · Transitivos:{" "}
                    {lastBlast.transitively_affected_count} · Serviços:{" "}
                    {lastBlast.affected_services.join(", ") || "nenhum"}
                  </div>
                </div>
              )}
            </form>

            {/* Sync External Issue Tracker */}
            <form
              onSubmit={handleSyncExternal}
              className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-3"
            >
              <div className="font-semibold text-white flex items-center gap-1.5">
                <Link2 className="h-4 w-4 text-sky-400" aria-hidden="true" />
                Sincronizar Tracker Externo (Linear / Jira / GitHub)
              </div>
              <div className="grid grid-cols-2 gap-2">
                <select
                  aria-label="Provider externo"
                  className="pvs-input px-2.5 py-1.5"
                  value={syncProvider}
                  onChange={(e) =>
                    setSyncProvider(
                      e.target.value as "linear" | "jira" | "github_issues"
                    )
                  }
                >
                  <option value="linear">Linear</option>
                  <option value="jira">Jira</option>
                  <option value="github_issues">GitHub Issues</option>
                </select>
                <input
                  aria-label="Project Key"
                  className="pvs-input px-2.5 py-1.5 font-mono"
                  placeholder="PVS ou org/repo"
                  value={syncProjectKey}
                  onChange={(e) => setSyncProjectKey(e.target.value)}
                />
              </div>
              <div className="flex items-center justify-between">
                <span className="text-slate-400">
                  Ref atual:{" "}
                  <strong className="font-mono text-sky-300">
                    {selectedItem.external_ref || "não sincronizado"}
                  </strong>
                </span>
                <button
                  type="submit"
                  disabled={syncingExternal}
                  className="rounded-lg border border-sky-500/40 bg-sky-500/15 px-3 py-1.5 font-semibold text-sky-200 hover:bg-sky-500/25 disabled:opacity-50"
                >
                  {syncingExternal ? "Sincronizando..." : "Sincronizar"}
                </button>
              </div>
            </form>

            <div className="pt-2 border-t border-slate-800 flex justify-between items-center">
              <button
                type="button"
                onClick={() => void handleDeleteCard(selectedItem.item_id)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 px-3 py-1.5 text-rose-300 hover:bg-rose-500/15"
              >
                <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                Excluir Card
              </button>
              <button
                type="button"
                onClick={() => setSelectedItemId(null)}
                className="rounded-lg border border-slate-700 px-3 py-1.5 text-slate-300 hover:bg-slate-800"
              >
                Fechar
              </button>
            </div>
          </aside>
        </div>
      )}
    </div>
  );
}
