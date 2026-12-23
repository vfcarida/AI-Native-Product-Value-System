"use client";

import { useLocale } from "@/components/LocaleProvider";
import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  CheckCircle2,
  Clock,
  ExternalLink,
  History,
  Plus,
  RefreshCw,
  ShieldCheck,
  Trash2,
  X,
  XCircle,
  Zap,
} from "lucide-react";
import { usePortalSession } from "@/components/PortalShell";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type {
  ActionRunRecord,
  CatalogEntityRecord,
  SelfServiceActionRecord,
} from "@/lib/api/types";

const OP_BADGE: Record<string, string> = {
  create: "border-emerald-500/40 bg-emerald-500/15 text-emerald-200",
  "day-2": "border-amber-500/40 bg-amber-500/15 text-amber-200",
  delete: "border-rose-500/40 bg-rose-500/15 text-rose-200",
};

export default function SelfServiceHubPage() {
  const { t } = useLocale();
  const { sessionVersion } = usePortalSession();
  const { pushToast } = useToast();

  const [actions, setActions] = useState<SelfServiceActionRecord[]>([]);
  const [runs, setRuns] = useState<ActionRunRecord[]>([]);
  const [entities, setEntities] = useState<CatalogEntityRecord[]>([]);
  const [loading, setLoading] = useState(true);

  // Active Dynamic Form Modal state
  const [activeAction, setActiveAction] = useState<SelfServiceActionRecord | null>(
    null
  );
  const [formValues, setFormValues] = useState<Record<string, unknown>>({});
  const [executing, setExecuting] = useState(false);

  // Visual Self-Service Action Form Builder state (Wave 14)
  const [showBuilder, setShowBuilder] = useState(false);
  const [savingAction, setSavingAction] = useState(false);
  const [builderMeta, setBuilderMeta] = useState({
    identifier: "",
    title: "",
    description: "",
    category: "1. Feature Release Line",
    operation: "day-2" as "create" | "day-2" | "delete",
    blueprint_id: "service",
    cta_label: "Run Action",
    execution_backend: "pvs_run" as
      | "catalog_upsert"
      | "catalog_patch"
      | "pvs_run"
      | "webhook"
      | "github_workflow"
      | "gitops_pr",
    webhook_url: "",
    github_repo: "",
    workflow_id: "",
    require_approval: false,
    ttl_hours: "",
  });
  const [builderFields, setBuilderFields] = useState<
    Array<{ key: string; title: string; type: "string" | "number" | "entity"; required: boolean }>
  >([
    { key: "entity_identifier", title: "Target Service", type: "entity", required: true },
    { key: "notes", title: "Execution Notes", type: "string", required: false },
  ]);
  const [newFieldKey, setNewFieldKey] = useState("");
  const [newFieldTitle, setNewFieldTitle] = useState("");
  const [newFieldType, setNewFieldType] = useState<"string" | "number" | "entity">("string");

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const [actRes, runRes, entRes] = await Promise.all([
        pvsApi.listSelfServiceActions(),
        pvsApi.listActionRuns(),
        pvsApi.listCatalogEntities(),
      ]);
      setActions(actRes.actions);
      setRuns(runRes.runs);
      setEntities(entRes.entities);
    } catch {
      // unauthenticated or offline
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData, sessionVersion]);

  function openActionModal(act: SelfServiceActionRecord) {
    const defaults: Record<string, unknown> = {};
    for (const [key, prop] of Object.entries(act.input_schema?.properties ?? {})) {
      if (prop.default !== undefined) defaults[key] = prop.default;
      else if (prop.enum && prop.enum.length > 0) defaults[key] = prop.enum[0];
      else if (prop.type === "entity") {
        const match = entities.find((e) => e.blueprint_id === prop.blueprint);
        defaults[key] = match?.identifier ?? "";
      } else {
        defaults[key] = "";
      }
    }
    setFormValues(defaults);
    setActiveAction(act);
  }

  async function handleExecute(e: React.FormEvent) {
    e.preventDefault();
    if (!activeAction) return;
    setExecuting(true);
    try {
      const res = await pvsApi.executeSelfServiceAction(activeAction.action_id, {
        inputs: formValues,
        entity_identifier: formValues.entity_identifier
          ? String(formValues.entity_identifier)
          : null,
      });
      setActiveAction(null);
      await loadData();
      pushToast(
        res.status === "pending_approval" ? "warning" : "success",
        `${res.action_title} — ${res.status}`,
        res.status === "pending_approval"
          ? "Aguardando aprovação humana (HITL) na fila abaixo."
          : `Executado com sucesso (${res.action_run_id}).`
      );
    } catch (err) {
      pushToast(
        "error",
        "Falha ao executar ação",
        err instanceof Error ? err.message : "Erro na execução."
      );
    } finally {
      setExecuting(false);
    }
  }

  function handleAddBuilderField() {
    const clean = newFieldKey.trim().toLowerCase().replace(/[^a-z0-9_]/g, "_");
    if (!clean) return;
    setBuilderFields((prev) => [
      ...prev,
      {
        key: clean,
        title: newFieldTitle.trim() || clean,
        type: newFieldType,
        required: true,
      },
    ]);
    setNewFieldKey("");
    setNewFieldTitle("");
  }

  async function handleSaveNewAction(e: React.FormEvent) {
    e.preventDefault();
    if (!builderMeta.identifier.trim() || !builderMeta.title.trim()) return;
    setSavingAction(true);
    try {
      const properties: Record<string, unknown> = {};
      for (const fld of builderFields) {
        properties[fld.key] = {
          type: fld.type,
          title: fld.title,
          required: fld.required,
          ...(fld.type === "entity" ? { blueprint: builderMeta.blueprint_id } : {}),
        };
      }
      const executionConfig: Record<string, unknown> = {
        target_blueprint: builderMeta.blueprint_id,
      };
      if (builderMeta.execution_backend === "webhook" && builderMeta.webhook_url.trim()) {
        executionConfig.webhook_url = builderMeta.webhook_url.trim();
      }
      if (
        (builderMeta.execution_backend === "github_workflow" ||
          builderMeta.execution_backend === "gitops_pr") &&
        builderMeta.github_repo.trim()
      ) {
        executionConfig.repo = builderMeta.github_repo.trim();
      }
      if (builderMeta.execution_backend === "github_workflow" && builderMeta.workflow_id.trim()) {
        executionConfig.workflow_id = builderMeta.workflow_id.trim();
      }
      const created = await pvsApi.createSelfServiceAction({
        identifier: builderMeta.identifier.trim().toLowerCase().replace(/[^a-z0-9_-]/g, "_"),
        title: builderMeta.title.trim(),
        description: builderMeta.description.trim(),
        category: builderMeta.category,
        operation: builderMeta.operation,
        blueprint_id: builderMeta.blueprint_id,
        cta_label: builderMeta.cta_label.trim() || "Execute",
        input_schema: { properties },
        execution_backend: builderMeta.execution_backend,
        execution_config: executionConfig,
        require_approval: builderMeta.require_approval,
        ttl_hours: builderMeta.ttl_hours ? Number(builderMeta.ttl_hours) : null,
      });
      setShowBuilder(false);
      setBuilderMeta({ ...builderMeta, identifier: "", title: "", description: "" });
      await loadData();
      pushToast("success", "Self-Service Action criada", `${created.title} publicada no Hub.`);
    } catch (err) {
      pushToast(
        "error",
        "Falha ao criar ação",
        err instanceof Error ? err.message : "Erro ao salvar ação."
      );
    } finally {
      setSavingAction(false);
    }
  }

  async function handleDecision(runId: string, approve: boolean) {
    try {
      const res = approve
        ? await pvsApi.approveActionRun(runId, "Approved via Self-Service Hub")
        : await pvsApi.rejectActionRun(runId, "Rejected via Self-Service Hub");
      await loadData();
      pushToast(
        approve ? "success" : "info",
        approve ? "Ação aprovada e executada" : "Ação rejeitada",
        `${res.action_title} (${res.status}).`
      );
    } catch (err) {
      pushToast(
        "error",
        "Falha na decisão",
        err instanceof Error ? err.message : "Erro."
      );
    }
  }

  // Group actions by Factory Line category
  const byCategory = actions.reduce<Record<string, SelfServiceActionRecord[]>>(
    (acc, act) => {
      const cat = act.category || "General Actions";
      acc[cat] = [...(acc[cat] ?? []), act];
      return acc;
    },
    {}
  );

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white flex items-center gap-2.5" data-testid="page-heading">
          <Zap className="h-6 w-6 text-amber-400" aria-hidden="true" />
          {t("page.self_service.title")}</h1>
          <p className="text-sm text-slate-400">
            Execute golden paths de engenharia (Create, Day-2, Delete) com formulários
            dinâmicos JSON-Schema, ambientes efêmeros com TTL automático e guardrails HITL.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            data-testid="open-action-builder-btn"
            onClick={() => setShowBuilder(true)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            Nova Ação (Form Builder)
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

      {/* Factory Line Categorized Action Cards */}
      <div className="space-y-6">
        {Object.entries(byCategory).map(([category, list]) => (
          <section key={category} className="space-y-3">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              {category}
            </h2>
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {list.map((act) => (
                <div
                  key={act.action_id}
                  data-testid={`action-card-${act.identifier}`}
                  className="pvs-card p-5 flex flex-col justify-between gap-4 hover:border-indigo-500/50 transition-colors"
                >
                  <div className="space-y-2.5">
                    <div className="flex items-center justify-between gap-2">
                      <span
                        className={`rounded-full border px-2 py-0.5 font-mono text-[10px] uppercase ${
                          OP_BADGE[act.operation] ?? OP_BADGE.create
                        }`}
                      >
                        {act.operation}
                      </span>
                      <div className="flex items-center gap-1.5">
                        {act.ttl_hours && (
                          <span className="inline-flex items-center gap-0.5 rounded bg-purple-500/15 px-1.5 py-0.5 font-mono text-[10px] text-purple-300">
                            <Clock className="h-2.5 w-2.5" aria-hidden="true" />
                            TTL {act.ttl_hours}h
                          </span>
                        )}
                        {act.require_approval && (
                          <span className="inline-flex items-center gap-0.5 rounded bg-amber-500/15 px-1.5 py-0.5 font-mono text-[10px] text-amber-200">
                            <ShieldCheck className="h-2.5 w-2.5" aria-hidden="true" />
                            HITL
                          </span>
                        )}
                      </div>
                    </div>
                    <h3 className="text-sm font-bold text-white">{act.title}</h3>
                    <p className="text-xs text-slate-400 leading-relaxed">
                      {act.description}
                    </p>
                  </div>

                  <button
                    type="button"
                    onClick={() => openActionModal(act)}
                    className="w-full rounded-lg border border-indigo-400/40 bg-indigo-500/15 px-3 py-2 text-xs font-semibold text-indigo-100 hover:bg-indigo-600 hover:text-white transition-colors"
                  >
                    ⚡ {act.cta_label}
                  </button>
                </div>
              ))}
            </div>
          </section>
        ))}
      </div>

      {/* Action Runs History & HITL Approval Queue */}
      <section className="pvs-card overflow-hidden">
        <div className="px-5 py-4 border-b border-[var(--pvs-border)] flex items-center justify-between">
          <h2 className="text-sm font-semibold text-white flex items-center gap-2">
            <History className="h-4 w-4 text-indigo-400" aria-hidden="true" />
            Self-Service Execution Runs &amp; Approval Queue ({runs.length})
          </h2>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-900/70 text-slate-400 uppercase text-[10px]">
              <tr>
                <th className="px-5 py-3">Action</th>
                <th className="px-4 py-3">Target</th>
                <th className="px-4 py-3">Triggered By</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Latest Log</th>
                <th className="px-4 py-3 text-right">Controls</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/80">
              {runs.map((r) => (
                <tr key={r.action_run_id} className="hover:bg-slate-800/30">
                  <td className="px-5 py-3 font-semibold text-white">
                    {r.action_title}
                  </td>
                  <td className="px-4 py-3 font-mono text-slate-300">
                    {r.entity_identifier || "—"}
                  </td>
                  <td className="px-4 py-3 font-mono text-slate-400">
                    {r.triggered_by}
                  </td>
                  <td className="px-4 py-3">
                    <span
                      className={`rounded-full px-2 py-0.5 font-mono text-[10px] uppercase ${
                        r.status === "succeeded"
                          ? "bg-emerald-500/15 text-emerald-300"
                          : r.status === "pending_approval"
                          ? "bg-amber-500/20 text-amber-200"
                          : "bg-rose-500/15 text-rose-300"
                      }`}
                    >
                      {r.status}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-slate-300 max-w-xs truncate">
                    {r.logs[r.logs.length - 1]?.msg ?? "—"}
                  </td>
                  <td className="px-4 py-3 text-right space-x-1.5 whitespace-nowrap">
                    {r.status === "pending_approval" && (
                      <>
                        <button
                          type="button"
                          onClick={() => void handleDecision(r.action_run_id, true)}
                          className="inline-flex items-center gap-1 rounded bg-emerald-600 px-2 py-1 text-[11px] font-semibold text-white hover:bg-emerald-500"
                        >
                          <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                          Approve
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleDecision(r.action_run_id, false)}
                          className="inline-flex items-center gap-1 rounded border border-rose-500/40 px-2 py-1 text-[11px] text-rose-300 hover:bg-rose-500/15"
                        >
                          <XCircle className="h-3 w-3" aria-hidden="true" />
                          Reject
                        </button>
                      </>
                    )}
                    {r.linked_run_id && (
                      <Link
                        href={`/runs/${r.linked_run_id}`}
                        className="inline-flex items-center gap-1 text-indigo-300 hover:text-indigo-200 font-semibold"
                      >
                        PVS Run
                        <ExternalLink className="h-3 w-3" aria-hidden="true" />
                      </Link>
                    )}
                  </td>
                </tr>
              ))}
              {!loading && runs.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-5 py-8 text-center text-slate-400">
                    Nenhuma ação executada ainda. Clique em qualquer card acima para testar.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>

      {/* Dynamic JSON-Schema Form Modal */}
      {activeAction && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4"
          onClick={(e) => {
            if (e.target === e.currentTarget) setActiveAction(null);
          }}
        >
          <form
            role="dialog"
            aria-modal="true"
            onSubmit={handleExecute}
            data-testid="self-service-modal"
            className="pvs-card w-full max-w-lg p-6 space-y-4 text-xs shadow-2xl"
          >
            <div className="flex items-start justify-between gap-2">
              <div>
                <h2 className="text-base font-bold text-white">
                  {activeAction.title}
                </h2>
                <p className="text-slate-400">{activeAction.description}</p>
              </div>
              <button
                type="button"
                aria-label="Fechar modal"
                onClick={() => setActiveAction(null)}
                className="rounded p-1 text-slate-400 hover:text-white"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>

            <div className="space-y-3 max-h-[60vh] overflow-y-auto pr-1">
              {Object.entries(activeAction.input_schema?.properties ?? {}).map(
                ([key, spec]) => {
                  const val = formValues[key] ?? "";
                  return (
                    <label key={key} className="block space-y-1">
                      <span className="text-slate-200 font-medium">
                        {spec.title ?? key}
                        {spec.required && (
                          <span className="text-rose-400 ml-0.5">*</span>
                        )}
                      </span>
                      {spec.type === "entity" ? (
                        <select
                          className="pvs-input w-full px-3 py-2"
                          value={String(val)}
                          onChange={(e) =>
                            setFormValues((f) => ({ ...f, [key]: e.target.value }))
                          }
                          required={Boolean(spec.required)}
                        >
                          <option value="">Select {spec.blueprint ?? "entity"}...</option>
                          {entities
                            .filter(
                              (ent) =>
                                !spec.blueprint || ent.blueprint_id === spec.blueprint
                            )
                            .map((ent) => (
                              <option key={ent.entity_id} value={ent.identifier}>
                                {ent.title} ({ent.identifier})
                              </option>
                            ))}
                        </select>
                      ) : spec.enum ? (
                        <select
                          className="pvs-input w-full px-3 py-2"
                          value={String(val)}
                          onChange={(e) =>
                            setFormValues((f) => ({ ...f, [key]: e.target.value }))
                          }
                        >
                          {spec.enum.map((opt) => (
                            <option key={opt} value={opt}>
                              {opt}
                            </option>
                          ))}
                        </select>
                      ) : spec.type === "number" ? (
                        <input
                          type="number"
                          className="pvs-input w-full px-3 py-2 font-mono"
                          value={String(val)}
                          onChange={(e) =>
                            setFormValues((f) => ({
                              ...f,
                              [key]: Number(e.target.value) || 0,
                            }))
                          }
                          required={Boolean(spec.required)}
                        />
                      ) : (
                        <input
                          className="pvs-input w-full px-3 py-2"
                          value={String(val)}
                          onChange={(e) =>
                            setFormValues((f) => ({ ...f, [key]: e.target.value }))
                          }
                          required={Boolean(spec.required)}
                        />
                      )}
                    </label>
                  );
                }
              )}
            </div>

            <div className="flex justify-end gap-2 pt-2 border-t border-slate-800">
              <button
                type="button"
                onClick={() => setActiveAction(null)}
                className="rounded-lg border border-slate-700 px-3 py-1.5 text-slate-300"
              >
                Cancelar
              </button>
              <button
                type="submit"
                disabled={executing}
                className="rounded-lg bg-indigo-600 px-4 py-1.5 font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
              >
                {executing ? "Executando..." : activeAction.cta_label}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Visual Self-Service Action Form Builder Modal with Live Preview */}
      {showBuilder && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4"
          onClick={(e) => {
            if (e.target === e.currentTarget) setShowBuilder(false);
          }}
        >
          <form
            role="dialog"
            aria-modal="true"
            onSubmit={handleSaveNewAction}
            data-testid="action-builder-modal"
            className="pvs-card w-full max-w-4xl max-h-[88vh] overflow-y-auto p-6 space-y-5 text-xs shadow-2xl"
          >
            <div className="flex items-start justify-between gap-2">
              <div>
                <h2 className="text-base font-bold text-white">
                  Self-Service Action Form Builder (JSON-Schema + Live Preview)
                </h2>
                <p className="text-slate-400">
                  Modele golden paths com campos dinâmicos, guardrails HITL e TTL automático.
                </p>
              </div>
              <button
                type="button"
                aria-label="Fechar Form Builder"
                onClick={() => setShowBuilder(false)}
                className="rounded p-1 text-slate-400 hover:text-white"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>

            <div className="grid gap-6 lg:grid-cols-12">
              {/* Left: Builder Configuration */}
              <div className="lg:col-span-7 space-y-3">
                <div className="grid grid-cols-2 gap-2.5">
                  <label className="block space-y-1">
                    <span className="text-slate-300">Identifier</span>
                    <input
                      className="pvs-input w-full px-2.5 py-1.5 font-mono"
                      placeholder="rotate_service_secrets"
                      value={builderMeta.identifier}
                      onChange={(e) =>
                        setBuilderMeta({ ...builderMeta, identifier: e.target.value })
                      }
                      required
                    />
                  </label>
                  <label className="block space-y-1">
                    <span className="text-slate-300">Título</span>
                    <input
                      className="pvs-input w-full px-2.5 py-1.5"
                      placeholder="Rotate Service Secrets"
                      value={builderMeta.title}
                      onChange={(e) =>
                        setBuilderMeta({ ...builderMeta, title: e.target.value })
                      }
                      required
                    />
                  </label>
                  <label className="block space-y-1">
                    <span className="text-slate-300">Operação</span>
                    <select
                      className="pvs-input w-full px-2.5 py-1.5"
                      value={builderMeta.operation}
                      onChange={(e) =>
                        setBuilderMeta({
                          ...builderMeta,
                          operation: e.target.value as "create" | "day-2" | "delete",
                        })
                      }
                    >
                      <option value="create">create (Day-1)</option>
                      <option value="day-2">day-2 (Ops)</option>
                      <option value="delete">delete</option>
                    </select>
                  </label>
                  <label className="block space-y-1">
                    <span className="text-slate-300">Blueprint Alvo</span>
                    <select
                      className="pvs-input w-full px-2.5 py-1.5 font-mono"
                      value={builderMeta.blueprint_id}
                      onChange={(e) =>
                        setBuilderMeta({ ...builderMeta, blueprint_id: e.target.value })
                      }
                    >
                      <option value="service">service</option>
                      <option value="environment">environment</option>
                      <option value="ai_agent">ai_agent</option>
                      <option value="cloud_resource">cloud_resource</option>
                    </select>
                  </label>
                </div>

                <label className="block space-y-1">
                  <span className="text-slate-300">Descrição</span>
                  <input
                    className="pvs-input w-full px-2.5 py-1.5"
                    placeholder="Rotaciona segredos no Vault/ESO com auditoria HMAC."
                    value={builderMeta.description}
                    onChange={(e) =>
                      setBuilderMeta({ ...builderMeta, description: e.target.value })
                    }
                  />
                </label>

                <div className="grid grid-cols-2 gap-2.5">
                  <label className="block space-y-1">
                    <span className="text-slate-300">Execution Backend</span>
                    <select
                      data-testid="action-backend-select"
                      className="pvs-input w-full px-2.5 py-1.5 font-mono"
                      value={builderMeta.execution_backend}
                      onChange={(e) =>
                        setBuilderMeta({
                          ...builderMeta,
                          execution_backend: e.target.value as typeof builderMeta.execution_backend,
                        })
                      }
                    >
                      <option value="catalog_upsert">catalog_upsert (Catalog Entity)</option>
                      <option value="catalog_patch">catalog_patch (Day-2 Update)</option>
                      <option value="pvs_run">pvs_run (Governed Value Stream)</option>
                      <option value="webhook">webhook (HMAC Signed HTTP + Callback)</option>
                      <option value="github_workflow">github_workflow (Actions Dispatch)</option>
                      <option value="gitops_pr">gitops_pr (GitHub Draft PR Scaffolder)</option>
                    </select>
                  </label>
                  {builderMeta.execution_backend === "webhook" && (
                    <label className="block space-y-1">
                      <span className="text-slate-300">Webhook URL (HTTPS)</span>
                      <input
                        className="pvs-input w-full px-2.5 py-1.5 font-mono"
                        placeholder="https://hooks.internal.corp/deploy"
                        value={builderMeta.webhook_url}
                        onChange={(e) =>
                          setBuilderMeta({ ...builderMeta, webhook_url: e.target.value })
                        }
                      />
                    </label>
                  )}
                  {(builderMeta.execution_backend === "github_workflow" ||
                    builderMeta.execution_backend === "gitops_pr") && (
                    <label className="block space-y-1">
                      <span className="text-slate-300">GitHub Repo (owner/repo)</span>
                      <input
                        className="pvs-input w-full px-2.5 py-1.5 font-mono"
                        placeholder="acme/platform-infra"
                        value={builderMeta.github_repo}
                        onChange={(e) =>
                          setBuilderMeta({ ...builderMeta, github_repo: e.target.value })
                        }
                      />
                    </label>
                  )}
                </div>
                {builderMeta.execution_backend === "github_workflow" && (
                  <label className="block space-y-1">
                    <span className="text-slate-300">Workflow File / ID</span>
                    <input
                      className="pvs-input w-full px-2.5 py-1.5 font-mono"
                      placeholder="deploy-service.yml"
                      value={builderMeta.workflow_id}
                      onChange={(e) =>
                        setBuilderMeta({ ...builderMeta, workflow_id: e.target.value })
                      }
                    />
                  </label>
                )}

                <div className="flex flex-wrap items-center gap-4">
                  <label className="inline-flex items-center gap-2 text-slate-300 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={builderMeta.require_approval}
                      onChange={(e) =>
                        setBuilderMeta({
                          ...builderMeta,
                          require_approval: e.target.checked,
                        })
                      }
                    />
                    Exigir Aprovação Humana (HITL)
                  </label>
                  <label className="inline-flex items-center gap-2 text-slate-300">
                    <span>TTL (h):</span>
                    <input
                      type="number"
                      min="1"
                      className="pvs-input w-20 px-2 py-1 font-mono"
                      placeholder="opcional"
                      value={builderMeta.ttl_hours}
                      onChange={(e) =>
                        setBuilderMeta({ ...builderMeta, ttl_hours: e.target.value })
                      }
                    />
                  </label>
                </div>

                {/* Schema Fields Editor */}
                <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 space-y-2">
                  <div className="font-semibold text-white">
                    Campos JSON-Schema ({builderFields.length})
                  </div>
                  {builderFields.map((fld) => (
                    <div
                      key={fld.key}
                      className="flex items-center justify-between rounded border border-slate-800 bg-slate-900/70 px-2.5 py-1.5"
                    >
                      <span>
                        <strong className="text-white">{fld.title}</strong>{" "}
                        <code className="text-indigo-300">
                          ({fld.key}: {fld.type})
                        </code>
                      </span>
                      <button
                        type="button"
                        aria-label={`Remover campo ${fld.key}`}
                        onClick={() =>
                          setBuilderFields((prev) =>
                            prev.filter((x) => x.key !== fld.key)
                          )
                        }
                        className="text-slate-500 hover:text-rose-300"
                      >
                        <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                      </button>
                    </div>
                  ))}
                  <div className="grid grid-cols-3 gap-2 pt-1">
                    <input
                      className="pvs-input px-2 py-1 font-mono"
                      placeholder="field_key"
                      value={newFieldKey}
                      onChange={(e) => setNewFieldKey(e.target.value)}
                    />
                    <input
                      className="pvs-input px-2 py-1"
                      placeholder="Label do campo"
                      value={newFieldTitle}
                      onChange={(e) => setNewFieldTitle(e.target.value)}
                    />
                    <div className="flex gap-1">
                      <select
                        className="pvs-input flex-1 px-2 py-1 font-mono"
                        value={newFieldType}
                        onChange={(e) =>
                          setNewFieldType(
                            e.target.value as "string" | "number" | "entity"
                          )
                        }
                      >
                        <option value="string">string</option>
                        <option value="number">number</option>
                        <option value="entity">entity</option>
                      </select>
                      <button
                        type="button"
                        onClick={handleAddBuilderField}
                        className="rounded bg-slate-800 px-2 py-1 text-indigo-200 hover:bg-slate-700"
                      >
                        +
                      </button>
                    </div>
                  </div>
                </div>
              </div>

              {/* Right: Live Modal Preview */}
              <div className="lg:col-span-5 rounded-xl border border-indigo-500/35 bg-slate-950/70 p-4 space-y-3">
                <div className="text-[10px] uppercase tracking-wider text-indigo-300 font-semibold">
                  Live Developer Form Preview
                </div>
                <div className="font-bold text-sm text-white">
                  {builderMeta.title || "Título da Ação"}
                </div>
                <p className="text-slate-400">
                  {builderMeta.description || "Descrição exibida ao desenvolvedor."}
                </p>
                <div className="space-y-2">
                  {builderFields.map((fld) => (
                    <div key={fld.key} className="space-y-1">
                      <div className="text-slate-200 font-medium">
                        {fld.title}
                        {fld.required && <span className="text-rose-400"> *</span>}
                      </div>
                      <div className="rounded border border-slate-800 bg-slate-900 px-2.5 py-1.5 font-mono text-slate-500">
                        [{fld.type}] {fld.key}
                      </div>
                    </div>
                  ))}
                </div>
                <div className="pt-2">
                  <div className="w-full rounded-lg bg-indigo-600/80 py-1.5 text-center font-semibold text-white">
                    ⚡ {builderMeta.cta_label || "Execute"}
                  </div>
                </div>
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-2 border-t border-slate-800">
              <button
                type="button"
                onClick={() => setShowBuilder(false)}
                className="rounded-lg border border-slate-700 px-3 py-1.5 text-slate-300"
              >
                Cancelar
              </button>
              <button
                type="submit"
                disabled={savingAction}
                className="rounded-lg bg-emerald-600 px-4 py-1.5 font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
              >
                {savingAction ? "Publicando..." : "Publicar Self-Service Action"}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
