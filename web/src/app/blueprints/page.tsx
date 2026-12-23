"use client";

import { useLocale } from "@/components/LocaleProvider";
import React, { useCallback, useEffect, useState } from "react";
import { Background, Controls, Edge, Node, ReactFlow } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { GitFork, Lock, Play, Plus, RefreshCw } from "lucide-react";
import { usePortalSession } from "@/components/PortalShell";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type { BlueprintPermSimResponse, BlueprintRecord } from "@/lib/api/types";

export default function BlueprintsDataModelPage() {
  const { t } = useLocale();
  const { sessionVersion } = usePortalSession();
  const { pushToast } = useToast();

  const [blueprints, setBlueprints] = useState<BlueprintRecord[]>([]);
  const [selectedId, setSelectedId] = useState<string>("service");
  const [loading, setLoading] = useState(true);

  const [showCreate, setShowCreate] = useState(false);
  const [newBp, setNewBp] = useState({
    blueprint_id: "",
    title: "",
    description: "",
  });

  // Visual Schema / Computed Property / Relation Builder state (Wave 14)
  const [showPropBuilder, setShowPropBuilder] = useState(false);
  const [propKind, setPropKind] = useState<"schema" | "calculation" | "relation">("schema");
  const [propKey, setPropKey] = useState("");
  const [propType, setPropType] = useState<"string" | "number" | "boolean">("string");
  const [propSensitive, setPropSensitive] = useState(false);
  const [calcExpr, setCalcExpr] = useState("replicas * memory_mb");
  const [calcUnit, setCalcUnit] = useState("MB");
  const [relTarget, setRelTarget] = useState("environment");
  const [savingProp, setSavingProp] = useState(false);

  // Permissions simulator state
  const [simRole, setSimRole] = useState("developer");
  const [simOp, setSimOp] = useState<"read" | "write" | "delete">("read");
  const [simResult, setSimResult] = useState<BlueprintPermSimResponse | null>(null);

  const loadBlueprints = useCallback(async () => {
    setLoading(true);
    try {
      const res = await pvsApi.listBlueprints();
      setBlueprints(res.blueprints);
      if (res.blueprints.length > 0) {
        setSelectedId((prev) =>
          res.blueprints.some((b) => b.blueprint_id === prev)
            ? prev
            : res.blueprints[0]!.blueprint_id
        );
      }
    } catch {
      // unauthenticated or offline
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadBlueprints();
  }, [loadBlueprints, sessionVersion]);

  const selectedBp =
    blueprints.find((b) => b.blueprint_id === selectedId) ?? null;

  const flowNodes: Node[] = blueprints.map((bp, idx) => ({
    id: bp.blueprint_id,
    position: { x: (idx % 3) * 260 + 30, y: Math.floor(idx / 3) * 160 + 25 },
    data: {
      label: `${bp.title}\n(${bp.blueprint_id}) · ${bp.entity_count ?? 0} entities`,
    },
    style: {
      background: bp.blueprint_id === selectedId ? "#312e81" : "#0f172a",
      color: "#f8fafc",
      border:
        bp.blueprint_id === selectedId
          ? "2px solid #818cf8"
          : "1px solid #334155",
      borderRadius: "10px",
      fontSize: "11px",
      padding: "10px 14px",
      whiteSpace: "pre-line",
    },
  }));

  const flowEdges: Edge[] = blueprints.flatMap((bp) =>
    Object.entries(bp.relations ?? {}).map(([relName, relDef]) => ({
      id: `${bp.blueprint_id}-${relName}-${relDef.target}`,
      source: bp.blueprint_id,
      target: relDef.target,
      label: relName,
      animated: true,
      style: { stroke: "#6366f1" },
    }))
  );

  async function handleCreateBlueprint(e: React.FormEvent) {
    e.preventDefault();
    try {
      const created = await pvsApi.upsertBlueprint({
        blueprint_id: newBp.blueprint_id.trim().toLowerCase(),
        title: newBp.title.trim(),
        description: newBp.description.trim(),
        schema: {
          properties: {
            status: { type: "string", enum: ["active", "deprecated"] },
            owner_email: { type: "string" },
          },
          required: ["status"],
        },
      });
      setShowCreate(false);
      setNewBp({ blueprint_id: "", title: "", description: "" });
      await loadBlueprints();
      setSelectedId(created.blueprint_id);
      pushToast("success", "Blueprint criado", `${created.title} adicionado ao Data Model.`);
    } catch (err) {
      pushToast(
        "error",
        "Falha ao criar Blueprint",
        err instanceof Error ? err.message : "Erro."
      );
    }
  }

  async function handleAddBlueprintProperty(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedBp || !propKey.trim()) return;
    const cleanKey = propKey.trim().toLowerCase().replace(/[^a-z0-9_]/g, "_");
    setSavingProp(true);
    try {
      if (propKind === "schema") {
        const nextProps = {
          ...(selectedBp.schema?.properties ?? {}),
          [cleanKey]: {
            type: propType,
            ...(propSensitive ? { sensitive: true } : {}),
          },
        };
        await pvsApi.patchBlueprint(selectedBp.blueprint_id, {
          schema: { ...(selectedBp.schema ?? {}), properties: nextProps },
        });
      } else if (propKind === "calculation") {
        const nextCalc = {
          ...(selectedBp.calculation_properties ?? {}),
          [cleanKey]: {
            title: cleanKey,
            expression: calcExpr.trim(),
            unit: calcUnit.trim(),
          },
        };
        await pvsApi.patchBlueprint(selectedBp.blueprint_id, {
          calculation_properties: nextCalc,
        });
      } else {
        const nextRels = {
          ...(selectedBp.relations ?? {}),
          [cleanKey]: {
            target: relTarget,
            title: cleanKey,
            many: false,
          },
        };
        await pvsApi.patchBlueprint(selectedBp.blueprint_id, {
          relations: nextRels,
        });
      }
      setPropKey("");
      setPropSensitive(false);
      setShowPropBuilder(false);
      await loadBlueprints();
      pushToast(
        "success",
        "Blueprint atualizado",
        `Campo '${cleanKey}' (${propKind}) adicionado a ${selectedBp.blueprint_id}.`
      );
    } catch (err) {
      pushToast(
        "error",
        "Falha ao atualizar Blueprint",
        err instanceof Error ? err.message : "Erro."
      );
    } finally {
      setSavingProp(false);
    }
  }

  async function handleSimulatePermissions(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedBp) return;
    try {
      const res = await pvsApi.simulateBlueprintPermissions(
        selectedBp.blueprint_id,
        { role: simRole, operation: simOp }
      );
      setSimResult(res);
    } catch (err) {
      pushToast(
        "error",
        "Falha na simulação",
        err instanceof Error ? err.message : "Erro."
      );
    }
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white flex items-center gap-2.5" data-testid="page-heading">
          <GitFork className="h-6 w-6 text-indigo-400" aria-hidden="true" />
          {t("page.blueprints.title")}</h1>
          <p className="text-sm text-slate-400">
            Defina esquemas extensíveis, relações entre entidades, propriedades computadas
            (Mirror/Calculation/Aggregation) e simule permissões RBAC por campo sensível.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setShowCreate((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            Novo Blueprint
          </button>
          <button
            type="button"
            onClick={() => void loadBlueprints()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-2 text-xs text-slate-200 hover:bg-slate-800"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
          </button>
        </div>
      </header>

      {showCreate && (
        <form
          onSubmit={handleCreateBlueprint}
          className="pvs-card p-5 space-y-3 text-xs border-indigo-500/40"
        >
          <div className="font-semibold text-white">Criar Blueprint Customizado</div>
          <div className="grid gap-3 md:grid-cols-3">
            <input
              className="pvs-input px-3 py-2 font-mono"
              placeholder="blueprint_id (ex.: api_endpoint)"
              value={newBp.blueprint_id}
              onChange={(e) => setNewBp({ ...newBp, blueprint_id: e.target.value })}
              required
            />
            <input
              className="pvs-input px-3 py-2"
              placeholder="Título (ex.: API Endpoint)"
              value={newBp.title}
              onChange={(e) => setNewBp({ ...newBp, title: e.target.value })}
              required
            />
            <input
              className="pvs-input px-3 py-2"
              placeholder="Descrição"
              value={newBp.description}
              onChange={(e) => setNewBp({ ...newBp, description: e.target.value })}
            />
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowCreate(false)}
              className="rounded-lg border border-slate-700 px-3 py-1.5 text-slate-300"
            >
              Cancelar
            </button>
            <button
              type="submit"
              className="rounded-lg bg-indigo-600 px-4 py-1.5 font-semibold text-white"
            >
              Criar Blueprint
            </button>
          </div>
        </form>
      )}

      {/* Visual ER Data Model Graph */}
      <section className="pvs-card p-4 space-y-2">
        <div className="flex items-center justify-between text-xs">
          <span className="font-semibold text-white">
            Entity-Relationship Data Model Graph ({blueprints.length} Blueprints)
          </span>
          <span className="text-slate-400">
            Clique em um Blueprint abaixo para inspecionar schema &amp; permissões
          </span>
        </div>
        <div className="h-80 w-full rounded-xl border border-slate-800 bg-slate-950 overflow-hidden">
          <ReactFlow
            nodes={flowNodes}
            edges={flowEdges}
            onNodeClick={(_, node) => setSelectedId(node.id)}
            fitView
          >
            <Background />
            <Controls />
          </ReactFlow>
        </div>
      </section>

      {/* Schema Inspector + Blueprint Permissions Simulator */}
      {selectedBp && (
        <div className="grid gap-6 lg:grid-cols-12 text-xs">
          <section className="lg:col-span-7 pvs-card p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold text-white">
                  {selectedBp.title} (<code>{selectedBp.blueprint_id}</code>)
                </h2>
                <p className="text-slate-400">{selectedBp.description}</p>
              </div>
              <div className="flex items-center gap-2">
                <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-slate-300">
                  {Object.keys(selectedBp.schema?.properties ?? {}).length} props
                </span>
                <button
                  type="button"
                  data-testid="toggle-blueprint-prop-builder"
                  onClick={() => setShowPropBuilder((v) => !v)}
                  className="inline-flex items-center gap-1 rounded-lg border border-indigo-400/40 bg-indigo-500/15 px-2.5 py-1 font-semibold text-indigo-200 hover:bg-indigo-500/25"
                >
                  <Plus className="h-3 w-3" aria-hidden="true" />
                  Propriedade / Computada
                </button>
              </div>
            </div>

            {showPropBuilder && (
              <form
                onSubmit={handleAddBlueprintProperty}
                data-testid="blueprint-prop-builder"
                className="rounded-xl border border-indigo-500/40 bg-slate-950/70 p-4 space-y-3"
              >
                <div className="font-semibold text-indigo-200">
                  Visual Schema &amp; Computed Property Builder
                </div>
                <div className="grid gap-2.5 sm:grid-cols-2">
                  <label className="block space-y-1">
                    <span className="text-slate-300">Tipo de Extensão</span>
                    <select
                      className="pvs-input w-full px-2.5 py-1.5"
                      value={propKind}
                      onChange={(e) =>
                        setPropKind(
                          e.target.value as "schema" | "calculation" | "relation"
                        )
                      }
                    >
                      <option value="schema">Schema Property</option>
                      <option value="calculation">Computed Calculation</option>
                      <option value="relation">Entity Relation</option>
                    </select>
                  </label>
                  <label className="block space-y-1">
                    <span className="text-slate-300">Chave (identifier)</span>
                    <input
                      className="pvs-input w-full px-2.5 py-1.5 font-mono"
                      placeholder="ex.: compliance_tier"
                      value={propKey}
                      onChange={(e) => setPropKey(e.target.value)}
                      required
                    />
                  </label>

                  {propKind === "schema" && (
                    <>
                      <label className="block space-y-1">
                        <span className="text-slate-300">Tipo</span>
                        <select
                          className="pvs-input w-full px-2.5 py-1.5 font-mono"
                          value={propType}
                          onChange={(e) =>
                            setPropType(
                              e.target.value as "string" | "number" | "boolean"
                            )
                          }
                        >
                          <option value="string">string</option>
                          <option value="number">number</option>
                          <option value="boolean">boolean</option>
                        </select>
                      </label>
                      <label className="inline-flex items-center gap-2 self-end pb-1.5 text-slate-300 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={propSensitive}
                          onChange={(e) => setPropSensitive(e.target.checked)}
                        />
                        Campo sensível (mascarar via RBAC)
                      </label>
                    </>
                  )}

                  {propKind === "calculation" && (
                    <>
                      <label className="block space-y-1">
                        <span className="text-slate-300">Expressão AST Segura</span>
                        <input
                          className="pvs-input w-full px-2.5 py-1.5 font-mono"
                          value={calcExpr}
                          onChange={(e) => setCalcExpr(e.target.value)}
                        />
                      </label>
                      <label className="block space-y-1">
                        <span className="text-slate-300">Unidade</span>
                        <input
                          className="pvs-input w-full px-2.5 py-1.5 font-mono"
                          value={calcUnit}
                          onChange={(e) => setCalcUnit(e.target.value)}
                        />
                      </label>
                    </>
                  )}

                  {propKind === "relation" && (
                    <label className="block space-y-1 sm:col-span-2">
                      <span className="text-slate-300">Blueprint Destino</span>
                      <select
                        className="pvs-input w-full px-2.5 py-1.5 font-mono"
                        value={relTarget}
                        onChange={(e) => setRelTarget(e.target.value)}
                      >
                        {blueprints.map((bp) => (
                          <option key={bp.blueprint_id} value={bp.blueprint_id}>
                            {bp.title} ({bp.blueprint_id})
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                </div>
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setShowPropBuilder(false)}
                    className="rounded-lg border border-slate-700 px-3 py-1 text-slate-300"
                  >
                    Cancelar
                  </button>
                  <button
                    type="submit"
                    disabled={savingProp}
                    className="rounded-lg bg-indigo-600 px-3.5 py-1 font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
                  >
                    {savingProp ? "Salvando..." : "Salvar no Blueprint"}
                  </button>
                </div>
              </form>
            )}

            <div className="space-y-1.5">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                Schema Properties
              </div>
              <div className="grid gap-2 sm:grid-cols-2">
                {Object.entries(selectedBp.schema?.properties ?? {}).map(([k, def]) => (
                  <div
                    key={k}
                    className="rounded-lg border border-slate-800 bg-slate-900/60 p-2.5 flex items-center justify-between"
                  >
                    <span className="font-mono text-slate-100">{k}</span>
                    <span className="font-mono text-[10px] text-indigo-300">
                      {def.type ?? "any"}
                      {def.sensitive ? " · 🔒 sensitive" : ""}
                    </span>
                  </div>
                ))}
              </div>
            </div>

            {Object.keys(selectedBp.calculation_properties ?? {}).length > 0 && (
              <div className="space-y-1.5">
                <div className="text-[11px] font-semibold uppercase tracking-wider text-purple-300">
                  Mirror / Calculation / Aggregation Definitions
                </div>
                <pre className="rounded-lg border border-slate-800 bg-slate-950 p-3 font-mono text-[11px] text-slate-300 overflow-x-auto">
                  {JSON.stringify(
                    {
                      mirror: selectedBp.mirror_properties,
                      calculation: selectedBp.calculation_properties,
                      aggregation: selectedBp.aggregation_properties,
                    },
                    null,
                    2
                  )}
                </pre>
              </div>
            )}
          </section>

          <form
            onSubmit={handleSimulatePermissions}
            data-testid="blueprint-perm-simulator"
            className="lg:col-span-5 pvs-card p-5 space-y-4"
          >
            <h2 className="text-sm font-semibold text-white flex items-center gap-2">
              <Lock className="h-4 w-4 text-emerald-400" aria-hidden="true" />
              Blueprint Permissions &amp; Field-Masking Simulator
            </h2>
            <p className="text-slate-400">
              Teste quais papéis podem ler, editar ou excluir entidades de{" "}
              <code>{selectedBp.blueprint_id}</code> e quais campos sensíveis (ex.:{" "}
              <code>db_password</code>, <code>api_key</code>) são mascarados.
            </p>
            <div className="grid grid-cols-2 gap-3">
              <label className="block space-y-1">
                <span className="text-slate-300">Role</span>
                <select
                  className="pvs-input w-full px-2.5 py-2"
                  value={simRole}
                  onChange={(e) => setSimRole(e.target.value)}
                >
                  <option value="viewer">viewer</option>
                  <option value="developer">developer</option>
                  <option value="approver">approver</option>
                  <option value="appsec">appsec</option>
                  <option value="platform_admin">platform_admin</option>
                </select>
              </label>
              <label className="block space-y-1">
                <span className="text-slate-300">Operation</span>
                <select
                  className="pvs-input w-full px-2.5 py-2"
                  value={simOp}
                  onChange={(e) =>
                    setSimOp(e.target.value as "read" | "write" | "delete")
                  }
                >
                  <option value="read">read</option>
                  <option value="write">write</option>
                  <option value="delete">delete</option>
                </select>
              </label>
            </div>
            <button
              type="submit"
              className="w-full inline-flex items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-2 font-semibold text-white hover:bg-indigo-500"
            >
              <Play className="h-3.5 w-3.5" aria-hidden="true" />
              Simular Permissões
            </button>

            {simResult && (
              <div
                className={`rounded-lg border p-3.5 space-y-2 ${
                  simResult.allowed
                    ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"
                    : "border-rose-500/40 bg-rose-500/10 text-rose-200"
                }`}
              >
                <div className="font-mono font-bold uppercase">
                  {simResult.allowed ? "ALLOW" : "DENY"} — {simResult.role} ({simResult.operation})
                </div>
                <div className="text-slate-200">{simResult.reason}</div>
                {simResult.hidden_properties.length > 0 && (
                  <div className="text-[11px] text-amber-200 font-mono">
                    🔒 Masked fields: {simResult.hidden_properties.join(", ")}
                  </div>
                )}
              </div>
            )}
          </form>
        </div>
      )}
    </div>
  );
}
