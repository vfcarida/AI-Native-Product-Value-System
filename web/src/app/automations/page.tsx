"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Background, Controls, Edge, Node, ReactFlow } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Cpu, Play, Power, RefreshCw } from "lucide-react";
import { usePortalSession } from "@/components/PortalShell";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type { AutomationRecord } from "@/lib/api/types";

const NODE_COLORS: Record<string, string> = {
  trigger: "#0369a1",
  policy: "#4338ca",
  ai: "#7e22ce",
  hitl: "#b45309",
  action: "#047857",
};

export default function AutomationsWorkflowPage() {
  const { sessionVersion } = usePortalSession();
  const { pushToast } = useToast();

  const [automations, setAutomations] = useState<AutomationRecord[]>([]);
  const [selectedId, setSelectedId] = useState<string>("");
  const [loading, setLoading] = useState(true);
  const [triggering, setTriggering] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const res = await pvsApi.listAutomations();
      setAutomations(res.automations);
      if (res.automations.length > 0) {
        setSelectedId((prev) =>
          res.automations.some((a) => a.automation_id === prev)
            ? prev
            : res.automations[0]!.automation_id
        );
      }
    } catch {
      // unauthenticated or offline
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData, sessionVersion]);

  const active =
    automations.find((a) => a.automation_id === selectedId) ?? null;

  async function handleToggle(auto: AutomationRecord) {
    try {
      const updated = await pvsApi.patchAutomation(auto.automation_id, {
        enabled: !auto.enabled,
      });
      setAutomations((prev) =>
        prev.map((a) => (a.automation_id === updated.automation_id ? updated : a))
      );
      pushToast(
        "info",
        updated.enabled ? "Automação ativada" : "Automação pausada",
        updated.title
      );
    } catch (err) {
      pushToast(
        "error",
        "Falha ao alternar automação",
        err instanceof Error ? err.message : "Erro."
      );
    }
  }

  async function handleTrigger(auto: AutomationRecord) {
    setTriggering(true);
    try {
      const res = await pvsApi.triggerAutomation(auto.automation_id);
      setAutomations((prev) =>
        prev.map((a) =>
          a.automation_id === res.automation.automation_id ? res.automation : a
        )
      );
      pushToast(
        "success",
        "Automação executada",
        res.affected_entities.length > 0
          ? `Entidades processadas/limpas: ${res.affected_entities.join(", ")}`
          : `Run #${res.automation.run_count} concluído com sucesso.`
      );
    } catch (err) {
      pushToast(
        "error",
        "Erro ao disparar automação",
        err instanceof Error ? err.message : "Erro."
      );
    } finally {
      setTriggering(false);
    }
  }

  const flowNodes: Node[] = (active?.dag_nodes ?? []).map((n) => ({
    id: n.id,
    position: { x: n.x, y: n.y },
    data: { label: `${n.type.toUpperCase()}\n${n.label}` },
    style: {
      background: "#0f172a",
      color: "#f8fafc",
      border: `2px solid ${NODE_COLORS[n.type] ?? "#6366f1"}`,
      borderRadius: "10px",
      fontSize: "11px",
      padding: "10px 14px",
      whiteSpace: "pre-line",
      minWidth: "185px",
    },
  }));

  const flowEdges: Edge[] = (active?.dag_edges ?? []).map((e) => ({
    id: e.id,
    source: e.source,
    target: e.target,
    label: e.label,
    animated: Boolean(active?.enabled),
    style: { stroke: "#818cf8" },
  }));

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white flex items-center gap-2.5">
            <Cpu className="h-6 w-6 text-purple-400" aria-hidden="true" />
            Event Automations &amp; Visual Workflow DAGs
          </h1>
          <p className="text-sm text-slate-400">
            Regras orientadas a eventos (TTL expirado, queda de Scorecard, criação de
            entidades) com ramos Human-in-the-Loop (<code>Approved</code> /{" "}
            <code>Changes Requested</code> / <code>On Timeout</code>).
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadData()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-2 text-xs text-slate-200 hover:bg-slate-800"
        >
          <RefreshCw
            className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`}
            aria-hidden="true"
          />
          Atualizar
        </button>
      </header>

      <div className="grid gap-6 lg:grid-cols-12">
        <aside className="lg:col-span-4 space-y-2.5 text-xs">
          {automations.map((auto) => {
            const isSel = auto.automation_id === selectedId;
            return (
              <div
                key={auto.automation_id}
                onClick={() => setSelectedId(auto.automation_id)}
                className={`pvs-card p-4 space-y-2 cursor-pointer transition-colors ${
                  isSel ? "border-indigo-400 bg-indigo-500/10" : "hover:border-slate-700"
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="font-semibold text-white">{auto.title}</div>
                  <span
                    className={`shrink-0 rounded-full px-2 py-0.5 font-mono text-[10px] ${
                      auto.enabled
                        ? "bg-emerald-500/15 text-emerald-300"
                        : "bg-slate-800 text-slate-400"
                    }`}
                  >
                    {auto.enabled ? "ACTIVE" : "PAUSED"}
                  </span>
                </div>
                <p className="text-slate-400">{auto.description}</p>
                <div className="flex items-center justify-between font-mono text-[10px] text-slate-400">
                  <span>trigger: {auto.trigger_type}</span>
                  <span>runs: {auto.run_count}</span>
                </div>
              </div>
            );
          })}
        </aside>

        <section className="lg:col-span-8 space-y-4">
          {active && (
            <div className="pvs-card p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="text-base font-bold text-white">{active.title}</h2>
                  <p className="text-xs text-slate-400">
                    Trigger: <code>{active.trigger_type}</code>
                    {active.trigger_blueprint_id
                      ? ` on blueprint '${active.trigger_blueprint_id}'`
                      : ""}
                    {active.last_triggered_at
                      ? ` · Last run: ${new Date(active.last_triggered_at).toLocaleString()}`
                      : ""}
                  </p>
                </div>
                <div className="flex items-center gap-2 text-xs">
                  <button
                    type="button"
                    onClick={() => void handleToggle(active)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-1.5 text-slate-200 hover:bg-slate-800"
                  >
                    <Power className="h-3.5 w-3.5" aria-hidden="true" />
                    {active.enabled ? "Pausar" : "Ativar"}
                  </button>
                  <button
                    type="button"
                    disabled={triggering}
                    onClick={() => void handleTrigger(active)}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
                  >
                    <Play className="h-3.5 w-3.5" aria-hidden="true" />
                    {triggering ? "Disparando..." : "Executar Trigger Agora"}
                  </button>
                </div>
              </div>

              <div className="h-80 w-full rounded-xl border border-slate-800 bg-slate-950 overflow-hidden">
                <ReactFlow nodes={flowNodes} edges={flowEdges} fitView>
                  <Background />
                  <Controls />
                </ReactFlow>
              </div>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
