"use client";

import { useLocale } from "@/components/LocaleProvider";
import React, { useCallback, useEffect, useState } from "react";
import { Background, Controls, Edge, Node, ReactFlow } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Cpu, Play, Plus, Power, RefreshCw } from "lucide-react";
import { usePortalSession } from "@/components/PortalShell";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type { AutomationRecord, IDPSchedulerStatusResponse } from "@/lib/api/types";

const NODE_COLORS: Record<string, string> = {
  trigger: "#0369a1",
  condition: "#4338ca",
  policy: "#4338ca",
  ai: "#7e22ce",
  hitl: "#b45309",
  action: "#047857",
};

export default function AutomationsWorkflowPage() {
  const { t } = useLocale();
  const { sessionVersion } = usePortalSession();
  const { pushToast } = useToast();

  const [automations, setAutomations] = useState<AutomationRecord[]>([]);
  const [selectedId, setSelectedId] = useState<string>("");
  const [loading, setLoading] = useState(true);
  const [triggering, setTriggering] = useState(false);
  const [schedulerStatus, setSchedulerStatus] =
    useState<IDPSchedulerStatusResponse | null>(null);
  const [sweeping, setSweeping] = useState(false);

  // Reactive Automation Rule & DAG Builder state (Wave 14)
  const [showBuilder, setShowBuilder] = useState(false);
  const [creating, setCreating] = useState(false);
  const [newAuto, setNewAuto] = useState({
    title: "",
    description: "",
    trigger_type: "entity_updated",
    trigger_blueprint_id: "service",
    condition_property: "critical_vulns",
    condition_operator: "gte",
    condition_value: "1",
    operation: "create_board_item",
  });

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const [res, schedRes] = await Promise.all([
        pvsApi.listAutomations(),
        pvsApi.getIdpSchedulerStatus().catch(() => null),
      ]);
      setAutomations(res.automations);
      setSchedulerStatus(schedRes);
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

  async function handleCreateAutomation(e: React.FormEvent) {
    e.preventDefault();
    if (!newAuto.title.trim()) return;
    setCreating(true);
    try {
      const rawVal = newAuto.condition_value.trim();
      const parsedVal =
        rawVal === "true"
          ? true
          : rawVal === "false"
          ? false
          : rawVal !== "" && !Number.isNaN(Number(rawVal))
          ? Number(rawVal)
          : rawVal;
      const created = await pvsApi.createAutomation({
        title: newAuto.title.trim(),
        description: newAuto.description.trim(),
        enabled: true,
        trigger_type: newAuto.trigger_type,
        trigger_blueprint_id: newAuto.trigger_blueprint_id,
        condition: newAuto.condition_property.trim()
          ? {
              property: newAuto.condition_property.trim(),
              operator: newAuto.condition_operator,
              value: parsedVal,
            }
          : {},
        action_config: {
          operation: newAuto.operation,
          column_name: "queued",
          label:
            newAuto.operation === "create_board_item"
              ? "Auto-Create Delivery Board Card"
              : newAuto.operation === "cleanup_expired_ttl"
              ? "Sweep Expired Ephemeral TTL"
              : "Emit Governance Alert",
        },
      });
      setShowBuilder(false);
      setNewAuto({ ...newAuto, title: "", description: "" });
      await loadData();
      setSelectedId(created.automation_id);
      pushToast(
        "success",
        "Automação Reativa criada",
        `DAG visual sintetizado para '${created.title}'.`
      );
    } catch (err) {
      pushToast(
        "error",
        "Falha ao criar automação",
        err instanceof Error ? err.message : "Erro."
      );
    } finally {
      setCreating(false);
    }
  }

  async function handleRunSweep() {
    setSweeping(true);
    try {
      const res = await pvsApi.triggerIdpSweep();
      await loadData();
      pushToast(
        "success",
        "Sweep Autônomo (TTL + SLA) concluído",
        `${res.expired_cleaned.length} TTL(s) limpo(s) · ${res.sla_alerts.length} alerta(s) de SLA.`
      );
    } catch (err) {
      pushToast(
        "error",
        "Falha ao executar sweep autônomo",
        err instanceof Error ? err.message : "Erro."
      );
    } finally {
      setSweeping(false);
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
          <h1 className="text-2xl font-bold tracking-tight text-white flex items-center gap-2.5" data-testid="page-heading">
          <Cpu className="h-6 w-6 text-purple-400" aria-hidden="true" />
          {t("page.automations.title")}</h1>
          <p className="text-sm text-slate-400">
            Regras orientadas a eventos (TTL expirado, queda de Scorecard, criação de
            entidades) com ramos Human-in-the-Loop (<code>Approved</code> /{" "}
            <code>Changes Requested</code> / <code>On Timeout</code>).
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            data-testid="run-idp-sweep-btn"
            disabled={sweeping}
            onClick={() => void handleRunSweep()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/15 px-3 py-2 text-xs font-semibold text-amber-200 hover:bg-amber-500/25 disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" aria-hidden="true" />
            {sweeping ? "Executando Sweep..." : "Sweep Autônomo (TTL + SLA)"}
          </button>
          <button
            type="button"
            data-testid="open-automation-builder-btn"
            onClick={() => setShowBuilder((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            Nova Automação
          </button>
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
        </div>
      </header>

      {schedulerStatus && (
        <div
          data-testid="idp-scheduler-status-bar"
          className="pvs-card px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs"
        >
          <div className="flex flex-wrap items-center gap-3 text-slate-300">
            <span className="inline-flex items-center gap-1.5 font-semibold text-white">
              <span
                className={`h-2 w-2 rounded-full ${
                  schedulerStatus.running ? "bg-emerald-400" : "bg-amber-400"
                }`}
                aria-hidden="true"
              />
              Autonomous Scheduler ({schedulerStatus.running ? "loop ativo" : "on-demand"})
            </span>
            <span>Sweeps: <strong>{schedulerStatus.total_sweeps ?? 0}</strong></span>
            <span>TTLs limpos: <strong>{schedulerStatus.total_expired_cleaned ?? 0}</strong></span>
            <span>Alertas SLA: <strong>{schedulerStatus.total_sla_alerts ?? 0}</strong></span>
            <span>
              Subscribers SSE:{" "}
              <strong>{schedulerStatus.event_bus?.active_subscribers ?? 0}</strong>
            </span>
          </div>
          {schedulerStatus.last_sweep_at && (
            <span className="font-mono text-[11px] text-slate-400">
              Último sweep: {new Date(schedulerStatus.last_sweep_at).toLocaleTimeString()}
            </span>
          )}
        </div>
      )}

      {showBuilder && (
        <form
          onSubmit={handleCreateAutomation}
          data-testid="automation-builder-form"
          className="pvs-card p-5 space-y-4 text-xs border-indigo-500/40"
        >
          <div className="font-semibold text-white">
            Visual Reactive Automation Builder (auto-gera DAG ReactFlow)
          </div>
          <div className="grid gap-3 md:grid-cols-3">
            <label className="block space-y-1">
              <span className="text-slate-300">Título da Automação</span>
              <input
                className="pvs-input w-full px-3 py-1.5"
                placeholder="Ex.: Abrir Card no Board se CVE Crítico >= 1"
                value={newAuto.title}
                onChange={(e) => setNewAuto({ ...newAuto, title: e.target.value })}
                required
              />
            </label>
            <label className="block space-y-1">
              <span className="text-slate-300">Evento Trigger</span>
              <select
                className="pvs-input w-full px-2.5 py-1.5 font-mono"
                value={newAuto.trigger_type}
                onChange={(e) =>
                  setNewAuto({ ...newAuto, trigger_type: e.target.value })
                }
              >
                <option value="entity_updated">entity_updated</option>
                <option value="entity_created">entity_created</option>
                <option value="ttl_expired">ttl_expired</option>
                <option value="scorecard_degraded">scorecard_degraded</option>
              </select>
            </label>
            <label className="block space-y-1">
              <span className="text-slate-300">Blueprint Alvo</span>
              <select
                className="pvs-input w-full px-2.5 py-1.5 font-mono"
                value={newAuto.trigger_blueprint_id}
                onChange={(e) =>
                  setNewAuto({ ...newAuto, trigger_blueprint_id: e.target.value })
                }
              >
                <option value="service">service</option>
                <option value="environment">environment</option>
                <option value="ai_agent">ai_agent</option>
                <option value="cloud_resource">cloud_resource</option>
              </select>
            </label>
            <label className="block space-y-1">
              <span className="text-slate-300">Condição: Propriedade</span>
              <input
                className="pvs-input w-full px-2.5 py-1.5 font-mono"
                value={newAuto.condition_property}
                onChange={(e) =>
                  setNewAuto({ ...newAuto, condition_property: e.target.value })
                }
              />
            </label>
            <label className="block space-y-1">
              <span className="text-slate-300">Operador &amp; Valor</span>
              <div className="flex gap-1.5">
                <select
                  className="pvs-input w-28 px-2 py-1.5 font-mono"
                  value={newAuto.condition_operator}
                  onChange={(e) =>
                    setNewAuto({ ...newAuto, condition_operator: e.target.value })
                  }
                >
                  <option value="equals">equals</option>
                  <option value="gte">gte</option>
                  <option value="lte">lte</option>
                  <option value="contains">contains</option>
                </select>
                <input
                  className="pvs-input flex-1 px-2.5 py-1.5 font-mono"
                  value={newAuto.condition_value}
                  onChange={(e) =>
                    setNewAuto({ ...newAuto, condition_value: e.target.value })
                  }
                />
              </div>
            </label>
            <label className="block space-y-1">
              <span className="text-slate-300">Ação Reativa</span>
              <select
                className="pvs-input w-full px-2.5 py-1.5"
                value={newAuto.operation}
                onChange={(e) => setNewAuto({ ...newAuto, operation: e.target.value })}
              >
                <option value="create_board_item">
                  Criar Card no Delivery Board
                </option>
                <option value="cleanup_expired_ttl">
                  Limpar Ambientes TTL Expirados
                </option>
                <option value="notify_event">Registrar Alerta &amp; Auditoria</option>
              </select>
            </label>
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowBuilder(false)}
              className="rounded-lg border border-slate-700 px-3 py-1.5 text-slate-300"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={creating}
              className="rounded-lg bg-emerald-600 px-4 py-1.5 font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              {creating ? "Criando DAG..." : "Criar Automação Reativa"}
            </button>
          </div>
        </form>
      )}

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
