"use client";

import { useLocale } from "@/components/LocaleProvider";
import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Boxes,
  Clock,
  Download,
  ExternalLink,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  Zap,
} from "lucide-react";
import { usePortalSession } from "@/components/PortalShell";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type { BlueprintRecord, CatalogEntityRecord } from "@/lib/api/types";

const PILL_COLORS: Record<string, string> = {
  production: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
  staging: "bg-sky-500/15 text-sky-300 border-sky-500/40",
  beta: "bg-amber-500/15 text-amber-300 border-amber-500/40",
  ephemeral: "bg-purple-500/15 text-purple-300 border-purple-500/40",
  "tier-1": "bg-rose-500/15 text-rose-300 border-rose-500/40",
  "tier-2": "bg-amber-500/15 text-amber-300 border-amber-500/40",
  "tier-3": "bg-slate-700/60 text-slate-300 border-slate-600",
  gvisor: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
  readonly: "bg-sky-500/15 text-sky-300 border-sky-500/40",
};

export default function SoftwareCatalogPage() {
  const { t } = useLocale();
  const { openCopilot, sessionVersion } = usePortalSession();
  const { pushToast } = useToast();

  const [blueprints, setBlueprints] = useState<BlueprintRecord[]>([]);
  const [selectedBp, setSelectedBp] = useState<string>("service");
  const [entities, setEntities] = useState<CatalogEntityRecord[]>([]);
  const [search, setSearch] = useState("");
  const [groupBy, setGroupBy] = useState<"none" | "team">("none");
  const [loading, setLoading] = useState(true);

  const [showCreateModal, setShowCreateModal] = useState(false);
  const [newForm, setNewForm] = useState({
    identifier: "",
    title: "",
    team: "payments-core",
    lifecycle: "production",
    tier: "tier-2",
    language: "python",
  });

  const loadCatalog = useCallback(async (bpId: string) => {
    setLoading(true);
    try {
      const [bpRes, entRes] = await Promise.all([
        pvsApi.listBlueprints(),
        pvsApi.listCatalogEntities({ blueprintId: bpId }),
      ]);
      setBlueprints(bpRes.blueprints);
      setEntities(entRes.entities);
    } catch {
      // unauthenticated or offline
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadCatalog(selectedBp);
  }, [loadCatalog, selectedBp, sessionVersion]);

  const activeBp = blueprints.find((b) => b.blueprint_id === selectedBp) ?? null;

  const filtered = entities.filter((e) => {
    const q = search.trim().toLowerCase();
    if (!q) return true;
    return (
      e.title.toLowerCase().includes(q) ||
      e.identifier.toLowerCase().includes(q) ||
      e.team.toLowerCase().includes(q)
    );
  });

  const propertyCols = Object.keys(activeBp?.schema?.properties ?? {})
    .filter((k) => !activeBp?.schema?.properties?.[k]?.sensitive)
    .slice(0, 5);

  const computedCols = Object.keys(filtered[0]?.computed_properties ?? {}).slice(0, 2);

  // Bottom segmented distribution bar (by lifecycle / tier / stage / kind)
  const distKey =
    propertyCols.find((k) => ["lifecycle", "stage", "tier", "kind", "sandbox_mode"].includes(k)) ??
    propertyCols[0];
  const distCounts: Record<string, number> = {};
  for (const ent of filtered) {
    const val = String(ent.properties[distKey ?? ""] ?? "other");
    distCounts[val] = (distCounts[val] ?? 0) + 1;
  }

  function exportCsv() {
    const header = ["identifier", "title", "team", ...propertyCols].join(",");
    const rows = filtered.map((e) =>
      [
        e.identifier,
        `"${e.title.replace(/"/g, '""')}"`,
        e.team,
        ...propertyCols.map((c) => JSON.stringify(e.properties[c] ?? "")),
      ].join(",")
    );
    const blob = new Blob([[header, ...rows].join("\n")], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `catalog-${selectedBp}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  async function handleCreateEntity(e: React.FormEvent) {
    e.preventDefault();
    try {
      await pvsApi.upsertCatalogEntity({
        blueprint_id: selectedBp,
        identifier: newForm.identifier.trim(),
        title: newForm.title.trim(),
        team: newForm.team.trim(),
        properties:
          selectedBp === "service"
            ? {
                lifecycle: newForm.lifecycle,
                tier: newForm.tier,
                language: newForm.language,
                replicas: 2,
                memory_mb: 1024,
                has_readme: true,
                has_oncall: false,
                has_slo: false,
                critical_vulns: 0,
                test_coverage_pct: 75,
              }
            : { stage: newForm.lifecycle, region: "us-east-1" },
      });
      setShowCreateModal(false);
      setNewForm({ ...newForm, identifier: "", title: "" });
      await loadCatalog(selectedBp);
      pushToast("success", "Entidade criada no Software Catalog", `${selectedBp}/${newForm.identifier}`);
    } catch (err) {
      pushToast(
        "error",
        "Falha ao criar entidade",
        err instanceof Error ? err.message : "Erro ao salvar."
      );
    }
  }

  const grouped: Record<string, CatalogEntityRecord[]> =
    groupBy === "team"
      ? filtered.reduce<Record<string, CatalogEntityRecord[]>>((acc, item) => {
          const k = item.team || "unassigned";
          acc[k] = [...(acc[k] ?? []), item];
          return acc;
        }, {})
      : { all: filtered };

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white flex items-center gap-2.5" data-testid="page-heading">
          <Boxes className="h-6 w-6 text-indigo-400" aria-hidden="true" />
          {t("page.software_catalog.title")}</h1>
          <p className="text-sm text-slate-400">
            Fonte única de verdade multi-blueprint com propriedades computadas (Mirror,
            Calculation, Aggregation), TTL efêmero e ações Day-2 integradas.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => openCopilot("Como usar o Software Catalog como Context Lake para agentes?")}
            className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-400/40 bg-indigo-500/15 px-3 py-2 text-xs font-semibold text-indigo-200"
          >
            <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
            Ask AI
          </button>
          <button
            type="button"
            onClick={() => setShowCreateModal((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            Nova Entidade
          </button>
          <Link
            href="/blueprints"
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-2 text-xs text-slate-200 hover:bg-slate-800"
          >
            Data Model &amp; Blueprints
          </Link>
        </div>
      </header>

      {/* Blueprint Switcher Pill Tabs */}
      <div className="flex flex-wrap items-center gap-2">
        {blueprints.map((bp) => {
          const active = bp.blueprint_id === selectedBp;
          return (
            <button
              key={bp.blueprint_id}
              type="button"
              onClick={() => setSelectedBp(bp.blueprint_id)}
              className={`inline-flex items-center gap-2 rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors ${
                active
                  ? "border-indigo-400/60 bg-indigo-500/20 text-indigo-100"
                  : "border-slate-800 bg-slate-900/60 text-slate-400 hover:text-white"
              }`}
            >
              <span>{bp.title}</span>
              <span className="rounded-full bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                {bp.entity_count ?? 0}
              </span>
            </button>
          );
        })}
      </div>

      {/* Create Entity Inline Form */}
      {showCreateModal && (
        <form
          onSubmit={handleCreateEntity}
          className="pvs-card p-5 space-y-3 text-xs border-indigo-500/40"
        >
          <div className="font-semibold text-white">
            Nova Entidade em <code>{activeBp?.title ?? selectedBp}</code>
          </div>
          <div className="grid gap-3 md:grid-cols-3">
            <input
              className="pvs-input px-3 py-2 font-mono"
              placeholder="identifier (ex.: billing-worker)"
              value={newForm.identifier}
              onChange={(e) => setNewForm({ ...newForm, identifier: e.target.value })}
              required
            />
            <input
              className="pvs-input px-3 py-2"
              placeholder="Título legível"
              value={newForm.title}
              onChange={(e) => setNewForm({ ...newForm, title: e.target.value })}
              required
            />
            <input
              className="pvs-input px-3 py-2"
              placeholder="Owning Team / Squad"
              value={newForm.team}
              onChange={(e) => setNewForm({ ...newForm, team: e.target.value })}
            />
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowCreateModal(false)}
              className="rounded-lg border border-slate-700 px-3 py-1.5 text-slate-300"
            >
              Cancelar
            </button>
            <button
              type="submit"
              className="rounded-lg bg-indigo-600 px-4 py-1.5 font-semibold text-white"
            >
              Salvar Entidade
            </button>
          </div>
        </form>
      )}

      {/* Port-Style Toolbar */}
      <div className="pvs-card overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 border-b border-[var(--pvs-border)] text-xs">
          <div className="relative flex-1 min-w-[220px] max-w-sm">
            <Search
              className="h-3.5 w-3.5 text-slate-500 absolute left-3 top-1/2 -translate-y-1/2"
              aria-hidden="true"
            />
            <input
              className="pvs-input w-full pl-8 pr-3 py-1.5"
              placeholder={`Buscar em ${activeBp?.title ?? selectedBp}...`}
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Group entities"
              value={groupBy}
              onChange={(e) => setGroupBy(e.target.value as "none" | "team")}
              className="pvs-input px-2.5 py-1.5"
            >
              <option value="none">Group by: None</option>
              <option value="team">Group by: Owning Team</option>
            </select>
            <button
              type="button"
              onClick={exportCsv}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1.5 text-slate-200 hover:bg-slate-800"
            >
              <Download className="h-3.5 w-3.5" aria-hidden="true" />
              Export CSV
            </button>
            <button
              type="button"
              onClick={() => void loadCatalog(selectedBp)}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1.5 text-slate-200 hover:bg-slate-800"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`}
                aria-hidden="true"
              />
            </button>
          </div>
        </div>

        {/* Entity Table */}
        <div className="overflow-x-auto">
          {Object.entries(grouped).map(([groupName, rows]) => (
            <div key={groupName}>
              {groupBy === "team" && (
                <div className="bg-slate-900/90 px-4 py-1.5 text-[11px] font-semibold uppercase tracking-wider text-indigo-300 border-b border-slate-800">
                  Team: {groupName} ({rows.length})
                </div>
              )}
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-900/60 text-slate-400 uppercase text-[10px] tracking-wider">
                  <tr>
                    <th className="px-4 py-2.5">Entity</th>
                    <th className="px-3 py-2.5">Team</th>
                    {propertyCols.map((col) => (
                      <th key={col} className="px-3 py-2.5">
                        {col}
                      </th>
                    ))}
                    {computedCols.map((col) => (
                      <th key={col} className="px-3 py-2.5 text-purple-300">
                        ✦ {col}
                      </th>
                    ))}
                    <th className="px-4 py-2.5 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/80">
                  {rows.map((ent) => (
                    <tr key={ent.entity_id} className="hover:bg-slate-800/35">
                      <td className="px-4 py-3">
                        <Link
                          href={`/software-catalog/${ent.blueprint_id}/${ent.identifier}`}
                          className="font-semibold text-white hover:text-indigo-300 flex items-center gap-1.5"
                        >
                          {ent.title}
                          <ExternalLink className="h-3 w-3 text-slate-500" aria-hidden="true" />
                        </Link>
                        <div className="font-mono text-[10px] text-slate-500 flex items-center gap-2">
                          <span>{ent.identifier}</span>
                          {ent.ttl_expires_at && (
                            <span
                              className={`inline-flex items-center gap-0.5 rounded px-1 py-0.5 ${
                                ent.ttl_expired
                                  ? "bg-rose-500/20 text-rose-300"
                                  : "bg-purple-500/20 text-purple-300"
                              }`}
                            >
                              <Clock className="h-2.5 w-2.5" aria-hidden="true" />
                              {ent.ttl_expired ? "TTL Expired" : "TTL Active"}
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="px-3 py-3 font-mono text-slate-300">
                        {ent.team || "—"}
                      </td>
                      {propertyCols.map((col) => {
                        const raw = ent.properties[col];
                        const str = raw === undefined || raw === null ? "—" : String(raw);
                        const pill = PILL_COLORS[str];
                        return (
                          <td key={col} className="px-3 py-3">
                            {pill ? (
                              <span className={`rounded-full border px-2 py-0.5 text-[10px] font-mono ${pill}`}>
                                {str}
                              </span>
                            ) : (
                              <span className="font-mono text-slate-300">{str}</span>
                            )}
                          </td>
                        );
                      })}
                      {computedCols.map((col) => {
                        const comp = ent.computed_properties?.[col];
                        return (
                          <td key={col} className="px-3 py-3 font-mono text-purple-200">
                            {comp?.value === undefined || comp?.value === null
                              ? "—"
                              : `${String(comp.value)}${comp.unit ? ` ${comp.unit}` : ""}`}
                          </td>
                        );
                      })}
                      <td className="px-4 py-3 text-right">
                        <Link
                          href={`/software-catalog/${ent.blueprint_id}/${ent.identifier}`}
                          className="inline-flex items-center gap-1 rounded-md border border-amber-500/40 bg-amber-500/10 px-2 py-1 text-[11px] font-semibold text-amber-200 hover:bg-amber-500/20"
                        >
                          <Zap className="h-3 w-3" aria-hidden="true" />
                          Inspect / Day-2
                        </Link>
                      </td>
                    </tr>
                  ))}
                  {!loading && rows.length === 0 && (
                    <tr>
                      <td
                        colSpan={propertyCols.length + computedCols.length + 3}
                        className="px-4 py-8 text-center text-slate-400"
                      >
                        Nenhuma entidade encontrada para este filtro.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          ))}
        </div>

        {/* Port-Style Bottom Segmented Column Distribution Bar */}
        {distKey && filtered.length > 0 && (
          <div className="border-t border-[var(--pvs-border)] bg-slate-950/50 px-4 py-2.5 flex flex-wrap items-center gap-3 text-[11px]">
            <span className="text-slate-400 font-medium">
              Distribution ({distKey}):
            </span>
            {Object.entries(distCounts).map(([k, count]) => {
              const pct = Math.round((count / filtered.length) * 100);
              return (
                <span
                  key={k}
                  className="inline-flex items-center gap-1.5 rounded-full border border-slate-800 bg-slate-900 px-2.5 py-0.5 font-mono text-slate-200"
                >
                  <span>{k}</span>
                  <strong className="text-indigo-300">{pct}%</strong>
                </span>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
