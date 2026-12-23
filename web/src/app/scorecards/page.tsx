"use client";

import { useLocale } from "@/components/LocaleProvider";
import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
} from "recharts";
import {
  Award,
  Calendar,
  Code2,
  Eye,
  Flag,
  Plus,
  RefreshCw,
  Save,
  SlidersHorizontal,
  Trash2,
  Trophy,
} from "lucide-react";
import { usePortalSession } from "@/components/PortalShell";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type {
  CampaignProgressResponse,
  ScorecardEvalResponse,
  ScorecardPreviewResponse,
  ScorecardRuleDefinition,
} from "@/lib/api/types";

const LEVEL_BADGE: Record<string, string> = {
  Gold: "border-emerald-400/50 bg-emerald-500/15 text-emerald-200",
  Silver: "border-sky-400/50 bg-sky-500/15 text-sky-200",
  Bronze: "border-amber-400/50 bg-amber-500/15 text-amber-200",
  Basic: "border-slate-600 bg-slate-800 text-slate-300",
};

function parseRuleValue(raw: string, operator: string): unknown {
  if (operator === "exists") return true;
  const trimmed = raw.trim();
  if (trimmed === "true") return true;
  if (trimmed === "false") return false;
  if (trimmed !== "" && !Number.isNaN(Number(trimmed))) return Number(trimmed);
  return trimmed;
}

export default function ScorecardsAndCampaignsPage() {
  const { t } = useLocale();
  const { sessionVersion } = usePortalSession();
  const { pushToast } = useToast();

  const [tab, setTab] = useState<"scorecards" | "rules" | "campaigns">("scorecards");
  const [scorecards, setScorecards] = useState<ScorecardEvalResponse[]>([]);
  const [campaigns, setCampaigns] = useState<CampaignProgressResponse[]>([]);
  const [selectedScId, setSelectedScId] = useState<string>("");
  const [loading, setLoading] = useState(true);

  // Rules Studio state (Port.io /governance/scorecards-rules parity)
  const [draftRules, setDraftRules] = useState<ScorecardRuleDefinition[]>([]);
  const [editorMode, setEditorMode] = useState<"visual" | "json">("visual");
  const [rawJsonText, setRawJsonText] = useState("");
  const [preview, setPreview] = useState<ScorecardPreviewResponse | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [savingRules, setSavingRules] = useState(false);
  const [newRule, setNewRule] = useState({
    title: "",
    level: "Silver",
    property: "test_coverage_pct",
    operator: "gte",
    value: "80",
  });

  // Campaign creation form state
  const [showCampaignForm, setShowCampaignForm] = useState(false);
  const [campForm, setCampForm] = useState({
    title: "",
    blueprint_id: "service",
    scorecard_id: "prod-readiness",
    target_level: "Gold",
    due_date: "2027-01-31",
    owner_team: "platform-infra",
  });

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const [scRes, campRes] = await Promise.all([
        pvsApi.listScorecards(),
        pvsApi.listCampaigns(),
      ]);
      setScorecards(scRes.scorecards);
      setCampaigns(campRes.campaigns);
      if (scRes.scorecards.length > 0) {
        setSelectedScId((prev) =>
          scRes.scorecards.some((s) => s.scorecard.scorecard_id === prev)
            ? prev
            : scRes.scorecards[0]!.scorecard.scorecard_id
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

  const activeSc =
    scorecards.find((s) => s.scorecard.scorecard_id === selectedScId) ?? null;

  useEffect(() => {
    if (activeSc) {
      setDraftRules(activeSc.scorecard.rules);
      setRawJsonText(JSON.stringify(activeSc.scorecard.rules, null, 2));
      setPreview(null);
    }
  }, [activeSc]);

  function handleAddDraftRule(e: React.FormEvent) {
    e.preventDefault();
    if (!newRule.title.trim() || !newRule.property.trim()) return;
    const ruleId = `rule_${newRule.property.trim().toLowerCase().replace(/[^a-z0-9_]/g, "_")}_${draftRules.length + 1}`;
    const entry: ScorecardRuleDefinition = {
      id: ruleId,
      title: newRule.title.trim(),
      level: newRule.level,
      property: newRule.property.trim(),
      operator: newRule.operator,
      value: parseRuleValue(newRule.value, newRule.operator),
    };
    const next = [...draftRules, entry];
    setDraftRules(next);
    setRawJsonText(JSON.stringify(next, null, 2));
    setNewRule({ ...newRule, title: "" });
    setPreview(null);
  }

  function handleRemoveDraftRule(ruleId: string) {
    const next = draftRules.filter((r) => r.id !== ruleId);
    setDraftRules(next);
    setRawJsonText(JSON.stringify(next, null, 2));
    setPreview(null);
  }

  function resolveRulesForSubmit(): ScorecardRuleDefinition[] | null {
    if (editorMode === "visual") return draftRules;
    try {
      const parsed = JSON.parse(rawJsonText);
      if (!Array.isArray(parsed)) {
        pushToast("error", "JSON inválido", "As regras devem ser um array JSON.");
        return null;
      }
      setDraftRules(parsed as ScorecardRuleDefinition[]);
      return parsed as ScorecardRuleDefinition[];
    } catch (err) {
      pushToast(
        "error",
        "Erro de sintaxe JSON",
        err instanceof Error ? err.message : "JSON inválido."
      );
      return null;
    }
  }

  async function handleDryRunPreview() {
    if (!activeSc) return;
    const rules = resolveRulesForSubmit();
    if (!rules) return;
    setPreviewing(true);
    try {
      const res = await pvsApi.previewScorecard({
        scorecard_id: activeSc.scorecard.scorecard_id,
        blueprint_id: activeSc.scorecard.blueprint_id,
        title: activeSc.scorecard.title,
        levels: activeSc.scorecard.levels,
        rules,
      });
      setPreview(res);
      pushToast(
        "info",
        "Dry-Run Preview concluído",
        `${res.pass_rate_pct}% de conformidade projetada (${res.changed_count} entidade(s) mudam de nível).`
      );
    } catch (err) {
      pushToast(
        "error",
        "Falha no Dry-Run",
        err instanceof Error ? err.message : "Erro ao simular regras."
      );
    } finally {
      setPreviewing(false);
    }
  }

  async function handleSaveRules() {
    if (!activeSc) return;
    const rules = resolveRulesForSubmit();
    if (!rules) return;
    setSavingRules(true);
    try {
      await pvsApi.patchScorecard(activeSc.scorecard.scorecard_id, { rules });
      await loadData();
      pushToast(
        "success",
        "Regras do Scorecard salvas",
        `${rules.length} regra(s) ativa(s) em ${activeSc.scorecard.title}.`
      );
    } catch (err) {
      pushToast(
        "error",
        "Falha ao salvar regras",
        err instanceof Error ? err.message : "Erro ao persistir."
      );
    } finally {
      setSavingRules(false);
    }
  }

  async function handleCreateCampaign(e: React.FormEvent) {
    e.preventDefault();
    try {
      await pvsApi.createCampaign(campForm);
      setShowCampaignForm(false);
      setCampForm({ ...campForm, title: "" });
      await loadData();
      pushToast(
        "success",
        "Campanha de Engenharia criada",
        "Monitorando conformidade por time."
      );
    } catch (err) {
      pushToast(
        "error",
        "Falha ao criar campanha",
        err instanceof Error ? err.message : "Erro."
      );
    }
  }

  const donutData = activeSc
    ? [
        { name: "Passed", value: activeSc.rules_passed, color: "#10b981" },
        {
          name: "Failed",
          value: Math.max(0, activeSc.rules_tested - activeSc.rules_passed),
          color: "#f43f5e",
        },
      ]
    : [];

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white flex items-center gap-2.5" data-testid="page-heading">
          <Award className="h-6 w-6 text-emerald-400" aria-hidden="true" />
          {t("page.scorecards.title")}</h1>
          <p className="text-sm text-slate-400">
            Padrões de produção e segurança em níveis (Basic → Bronze → Silver → Gold),
            editor visual de regras com Dry-Run ao vivo e campanhas com leaderboard de squads.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setTab("rules")}
            className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3 py-2 text-xs font-semibold text-emerald-200 hover:bg-emerald-500/25"
          >
            <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden="true" />
            Rules Studio
          </button>
          <button
            type="button"
            onClick={() => {
              setTab("campaigns");
              setShowCampaignForm((v) => !v);
            }}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            Nova Campanha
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
          </button>
        </div>
      </header>

      {/* Main Mode Tabs */}
      <div className="flex flex-wrap gap-2 text-xs">
        <button
          type="button"
          onClick={() => setTab("scorecards")}
          className={`rounded-lg px-3.5 py-2 font-semibold ${
            tab === "scorecards"
              ? "bg-indigo-600 text-white"
              : "border border-slate-800 bg-slate-900/60 text-slate-400 hover:text-white"
          }`}
        >
          Scorecards ({scorecards.length})
        </button>
        <button
          type="button"
          data-testid="tab-rules-studio"
          onClick={() => setTab("rules")}
          className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 font-semibold ${
            tab === "rules"
              ? "bg-indigo-600 text-white"
              : "border border-slate-800 bg-slate-900/60 text-slate-400 hover:text-white"
          }`}
        >
          <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden="true" />
          Rules Studio ({draftRules.length})
        </button>
        <button
          type="button"
          onClick={() => setTab("campaigns")}
          className={`rounded-lg px-3.5 py-2 font-semibold ${
            tab === "campaigns"
              ? "bg-indigo-600 text-white"
              : "border border-slate-800 bg-slate-900/60 text-slate-400 hover:text-white"
          }`}
        >
          Engineering Campaigns ({campaigns.length})
        </button>
      </div>

      {/* Scorecard Switcher (shared by Scorecards & Rules Studio tabs) */}
      {(tab === "scorecards" || tab === "rules") && (
        <div className="flex flex-wrap gap-2">
          {scorecards.map((sc) => (
            <button
              key={sc.scorecard.scorecard_id}
              type="button"
              onClick={() => setSelectedScId(sc.scorecard.scorecard_id)}
              className={`rounded-lg border px-3 py-2 text-xs text-left transition-colors ${
                sc.scorecard.scorecard_id === selectedScId
                  ? "border-indigo-400 bg-indigo-500/15 text-white"
                  : "border-slate-800 bg-slate-900/60 text-slate-400 hover:text-white"
              }`}
            >
              <div className="font-semibold">{sc.scorecard.title}</div>
              <div className="font-mono text-[10px] text-slate-400">
                {sc.scorecard.blueprint_id} · {sc.pass_rate_pct}% passed
              </div>
            </button>
          ))}
        </div>
      )}

      {/* SCORECARDS OVERVIEW TAB */}
      {tab === "scorecards" && activeSc && (
        <div className="space-y-6">
          <div className="grid gap-4 lg:grid-cols-12">
            <div
              className={`lg:col-span-4 rounded-xl border p-5 flex flex-col justify-between ${
                activeSc.pass_rate_pct >= 80
                  ? "border-emerald-500/40 bg-emerald-950/20"
                  : activeSc.pass_rate_pct >= 50
                  ? "border-amber-500/40 bg-amber-950/20"
                  : "border-rose-500/40 bg-rose-950/20"
              }`}
            >
              <div className="text-xs uppercase tracking-wider text-slate-300">
                Overall Pass Rate
              </div>
              <div className="text-5xl font-bold font-mono text-white my-3">
                {activeSc.pass_rate_pct}%
              </div>
              <div className="text-xs text-slate-300">
                {activeSc.rules_passed} / {activeSc.rules_tested} checks passed across{" "}
                <strong>{activeSc.entity_count}</strong> entities
              </div>
            </div>

            <div className="lg:col-span-4 pvs-card p-5">
              <div className="text-xs font-semibold text-white mb-2">
                Rules Passed vs. Failed
              </div>
              <div className="h-40 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <PieChart>
                    <Pie
                      data={donutData}
                      dataKey="value"
                      nameKey="name"
                      innerRadius={42}
                      outerRadius={64}
                      paddingAngle={3}
                    >
                      {donutData.map((entry) => (
                        <Cell key={entry.name} fill={entry.color} />
                      ))}
                    </Pie>
                    <Tooltip />
                  </PieChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="lg:col-span-4 pvs-card p-5 space-y-2.5 text-xs">
              <div className="font-semibold text-white">Maturity Tier Distribution</div>
              {Object.entries(activeSc.level_distribution).map(([lv, cnt]) => (
                <div key={lv} className="flex items-center justify-between">
                  <span
                    className={`rounded-full border px-2.5 py-0.5 font-semibold text-[11px] ${
                      LEVEL_BADGE[lv] ?? LEVEL_BADGE.Basic
                    }`}
                  >
                    {lv}
                  </span>
                  <span className="font-mono text-white font-bold">
                    {cnt} entity(ies)
                  </span>
                </div>
              ))}
            </div>
          </div>

          <div className="grid gap-6 lg:grid-cols-12 text-xs">
            <section className="lg:col-span-7 pvs-card p-5 space-y-3">
              <h2 className="text-sm font-semibold text-white">Rule Results Summary</h2>
              <div className="space-y-2.5">
                {activeSc.rule_summary.map((r) => {
                  const tot = r.passed + r.failed;
                  const pct = tot ? Math.round((r.passed / tot) * 100) : 0;
                  return (
                    <div
                      key={r.id}
                      className="rounded-lg border border-slate-800 bg-slate-900/60 p-3 space-y-1.5"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-medium text-white">{r.title}</span>
                        <span
                          className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
                            LEVEL_BADGE[r.level] ?? LEVEL_BADGE.Basic
                          }`}
                        >
                          {r.level}
                        </span>
                      </div>
                      <div className="flex items-center gap-2">
                        <div className="flex-1 h-2 rounded-full bg-rose-500/40 overflow-hidden">
                          <div
                            className="h-full bg-emerald-500"
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                        <span className="font-mono text-[11px] text-slate-300 w-24 text-right">
                          {r.passed}/{tot} ({pct}%)
                        </span>
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>

            <section className="lg:col-span-5 pvs-card p-5 space-y-3">
              <h2 className="text-sm font-semibold text-white">Rule Results by Team</h2>
              <div className="space-y-2">
                {activeSc.rule_results_by_team.map((t) => (
                  <div
                    key={t.team}
                    className="rounded-lg border border-slate-800 bg-slate-900/60 p-3 space-y-1"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-mono font-semibold text-indigo-200">
                        {t.team}
                      </span>
                      <span className="font-mono font-bold text-white">
                        {t.pass_rate_pct}%
                      </span>
                    </div>
                    <div className="h-1.5 rounded-full bg-slate-800 overflow-hidden">
                      <div
                        className="h-full bg-indigo-500"
                        style={{ width: `${t.pass_rate_pct}%` }}
                      />
                    </div>
                    <div className="text-[10px] text-slate-400">
                      {t.entities} entity(ies) · {t.rules_passed}/{t.rules_total} checks
                    </div>
                  </div>
                ))}
              </div>
            </section>
          </div>
        </div>
      )}

      {/* RULES STUDIO TAB (Port.io /governance/scorecards-rules Visual + JSON + Live Dry-Run) */}
      {tab === "rules" && activeSc && (
        <div className="space-y-5 text-xs" data-testid="scorecard-rules-studio">
          <div className="pvs-card p-4 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-bold text-white">
                Rules Studio — {activeSc.scorecard.title} (
                <code>{activeSc.scorecard.blueprint_id}</code>)
              </h2>
              <p className="text-slate-400">
                Edite regras visualmente ou em JSON, rode Dry-Run Preview para ver o
                impacto nas entidades reais e publique.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() =>
                  setEditorMode((m) => (m === "visual" ? "json" : "visual"))
                }
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-1.5 text-slate-200 hover:bg-slate-800"
              >
                <Code2 className="h-3.5 w-3.5" aria-hidden="true" />
                {editorMode === "visual" ? "Modo JSON" : "Modo Visual"}
              </button>
              <button
                type="button"
                data-testid="scorecard-dry-run-btn"
                disabled={previewing}
                onClick={() => void handleDryRunPreview()}
                className="inline-flex items-center gap-1.5 rounded-lg border border-sky-400/50 bg-sky-500/15 px-3 py-1.5 font-semibold text-sky-200 hover:bg-sky-500/25 disabled:opacity-50"
              >
                <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                {previewing ? "Simulando..." : "Dry-Run Preview"}
              </button>
              <button
                type="button"
                data-testid="scorecard-save-rules-btn"
                disabled={savingRules}
                onClick={() => void handleSaveRules()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
              >
                <Save className="h-3.5 w-3.5" aria-hidden="true" />
                {savingRules ? "Salvando..." : "Salvar Regras"}
              </button>
            </div>
          </div>

          <div className="grid gap-6 lg:grid-cols-12">
            {/* Left: Rule List / JSON Editor + Add Rule Form */}
            <div className="lg:col-span-7 space-y-4">
              {editorMode === "visual" ? (
                <>
                  <div className="pvs-card p-4 space-y-2.5">
                    <div className="font-semibold text-white">
                      Regras Configuradas ({draftRules.length})
                    </div>
                    {draftRules.map((r) => (
                      <div
                        key={r.id}
                        className="rounded-lg border border-slate-800 bg-slate-900/60 p-3 flex items-center justify-between gap-3"
                      >
                        <div className="min-w-0 space-y-0.5">
                          <div className="flex items-center gap-2">
                            <span
                              className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
                                LEVEL_BADGE[r.level] ?? LEVEL_BADGE.Basic
                              }`}
                            >
                              {r.level}
                            </span>
                            <span className="font-semibold text-white truncate">
                              {r.title}
                            </span>
                          </div>
                          <div className="font-mono text-[11px] text-slate-400">
                            {r.property} <span className="text-indigo-300">{r.operator}</span>{" "}
                            {JSON.stringify(r.value)}
                          </div>
                        </div>
                        <button
                          type="button"
                          aria-label={`Remover regra ${r.title}`}
                          onClick={() => handleRemoveDraftRule(r.id)}
                          className="rounded p-1.5 text-slate-500 hover:bg-rose-500/15 hover:text-rose-300"
                        >
                          <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                        </button>
                      </div>
                    ))}
                  </div>

                  <form
                    onSubmit={handleAddDraftRule}
                    data-testid="add-scorecard-rule-form"
                    className="pvs-card p-4 space-y-3 border-indigo-500/35"
                  >
                    <div className="font-semibold text-white">
                      Adicionar Nova Regra ao Scorecard
                    </div>
                    <div className="grid gap-3 sm:grid-cols-2">
                      <label className="block space-y-1 sm:col-span-2">
                        <span className="text-slate-300">Título da Regra</span>
                        <input
                          className="pvs-input w-full px-3 py-1.5"
                          placeholder="Ex.: Cobertura de Testes >= 85%"
                          value={newRule.title}
                          onChange={(e) =>
                            setNewRule({ ...newRule, title: e.target.value })
                          }
                          required
                        />
                      </label>
                      <label className="block space-y-1">
                        <span className="text-slate-300">Nível Alvo</span>
                        <select
                          className="pvs-input w-full px-2.5 py-1.5"
                          value={newRule.level}
                          onChange={(e) =>
                            setNewRule({ ...newRule, level: e.target.value })
                          }
                        >
                          <option value="Bronze">Bronze</option>
                          <option value="Silver">Silver</option>
                          <option value="Gold">Gold</option>
                        </select>
                      </label>
                      <label className="block space-y-1">
                        <span className="text-slate-300">Propriedade da Entidade</span>
                        <input
                          className="pvs-input w-full px-2.5 py-1.5 font-mono"
                          placeholder="test_coverage_pct"
                          value={newRule.property}
                          onChange={(e) =>
                            setNewRule({ ...newRule, property: e.target.value })
                          }
                          required
                        />
                      </label>
                      <label className="block space-y-1">
                        <span className="text-slate-300">Operador</span>
                        <select
                          className="pvs-input w-full px-2.5 py-1.5 font-mono"
                          value={newRule.operator}
                          onChange={(e) =>
                            setNewRule({ ...newRule, operator: e.target.value })
                          }
                        >
                          <option value="equals">equals</option>
                          <option value="not_equals">not_equals</option>
                          <option value="gte">gte (&gt;=)</option>
                          <option value="lte">lte (&lt;=)</option>
                          <option value="contains">contains</option>
                          <option value="exists">exists</option>
                        </select>
                      </label>
                      <label className="block space-y-1">
                        <span className="text-slate-300">Valor Esperado</span>
                        <input
                          className="pvs-input w-full px-2.5 py-1.5 font-mono"
                          placeholder="true, 85, production..."
                          value={newRule.value}
                          onChange={(e) =>
                            setNewRule({ ...newRule, value: e.target.value })
                          }
                        />
                      </label>
                    </div>
                    <button
                      type="submit"
                      className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-1.5 font-semibold text-white hover:bg-indigo-500"
                    >
                      <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                      Adicionar Regra
                    </button>
                  </form>
                </>
              ) : (
                <div className="pvs-card p-4 space-y-2">
                  <div className="font-semibold text-white">
                    Definição Raw JSON das Regras
                  </div>
                  <textarea
                    aria-label="Scorecard Rules JSON"
                    rows={16}
                    className="pvs-input w-full p-3 font-mono text-[11px]"
                    value={rawJsonText}
                    onChange={(e) => setRawJsonText(e.target.value)}
                  />
                </div>
              )}
            </div>

            {/* Right: Live Dry-Run Impact Preview */}
            <section
              data-testid="scorecard-dry-run-panel"
              className="lg:col-span-5 pvs-card p-5 space-y-4"
            >
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-semibold text-white flex items-center gap-1.5">
                  <Eye className="h-4 w-4 text-sky-400" aria-hidden="true" />
                  Live Dry-Run Impact Preview
                </h3>
                {preview && (
                  <span className="rounded-full border border-sky-500/40 bg-sky-500/15 px-2.5 py-0.5 font-mono text-[11px] text-sky-200">
                    {preview.pass_rate_pct}% projected
                  </span>
                )}
              </div>

              {!preview ? (
                <div className="rounded-lg border border-dashed border-slate-800 p-6 text-center text-slate-400">
                  Adicione ou altere regras ao lado e clique em{" "}
                  <strong className="text-sky-300">Dry-Run Preview</strong> para ver
                  exatamente quais entidades sobem ou caem de nível antes de salvar.
                </div>
              ) : (
                <div className="space-y-4">
                  <div className="grid grid-cols-2 gap-2.5">
                    <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-3">
                      <div className="text-[10px] uppercase text-slate-400">
                        Checks Passando
                      </div>
                      <div className="text-xl font-bold font-mono text-white">
                        {preview.rules_passed}/{preview.rules_tested}
                      </div>
                    </div>
                    <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-3">
                      <div className="text-[10px] uppercase text-slate-400">
                        Entidades Impactadas
                      </div>
                      <div className="text-xl font-bold font-mono text-amber-300">
                        {preview.changed_count} / {preview.entity_count}
                      </div>
                    </div>
                  </div>

                  <div className="space-y-2">
                    <div className="font-semibold text-slate-200">
                      Impacto por Entidade
                    </div>
                    {preview.diffs.map((d) => (
                      <div
                        key={d.identifier}
                        className={`rounded-lg border px-3 py-2 flex items-center justify-between gap-2 ${
                          d.changed
                            ? "border-amber-500/40 bg-amber-950/20"
                            : "border-slate-800 bg-slate-900/50"
                        }`}
                      >
                        <div className="min-w-0">
                          <div className="font-semibold text-white truncate">
                            {d.title}
                          </div>
                          <div className="font-mono text-[10px] text-slate-400">
                            {d.identifier}
                          </div>
                        </div>
                        <div className="font-mono text-[11px] shrink-0">
                          {d.before_level ?? "—"} →{" "}
                          <strong className="text-emerald-300">{d.after_level}</strong>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </section>
          </div>
        </div>
      )}

      {/* CAMPAIGNS TAB */}
      {tab === "campaigns" && (
        <div className="space-y-5 text-xs">
          {showCampaignForm && (
            <form
              onSubmit={handleCreateCampaign}
              className="pvs-card p-5 space-y-3 border-indigo-500/40"
            >
              <div className="font-semibold text-white">
                Nova Campanha de Padronização (Initiative)
              </div>
              <div className="grid gap-3 md:grid-cols-3">
                <input
                  className="pvs-input px-3 py-2"
                  placeholder="Título da Campanha"
                  value={campForm.title}
                  onChange={(e) => setCampForm({ ...campForm, title: e.target.value })}
                  required
                />
                <select
                  className="pvs-input px-3 py-2"
                  value={campForm.scorecard_id}
                  onChange={(e) => {
                    const sc = scorecards.find(
                      (s) => s.scorecard.scorecard_id === e.target.value
                    );
                    setCampForm({
                      ...campForm,
                      scorecard_id: e.target.value,
                      blueprint_id: sc?.scorecard.blueprint_id ?? "service",
                    });
                  }}
                >
                  {scorecards.map((s) => (
                    <option
                      key={s.scorecard.scorecard_id}
                      value={s.scorecard.scorecard_id}
                    >
                      {s.scorecard.title} ({s.scorecard.blueprint_id})
                    </option>
                  ))}
                </select>
                <input
                  type="date"
                  className="pvs-input px-3 py-2"
                  value={campForm.due_date}
                  onChange={(e) => setCampForm({ ...campForm, due_date: e.target.value })}
                  required
                />
              </div>
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setShowCampaignForm(false)}
                  className="rounded-lg border border-slate-700 px-3 py-1.5 text-slate-300"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  className="rounded-lg bg-indigo-600 px-4 py-1.5 font-semibold text-white"
                >
                  Criar Campanha
                </button>
              </div>
            </form>
          )}

          {campaigns.map((c) => (
            <section key={c.campaign.campaign_id} className="pvs-card p-5 space-y-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h2 className="text-base font-bold text-white flex items-center gap-2">
                    <Flag className="h-4 w-4 text-indigo-400" aria-hidden="true" />
                    {c.campaign.title}
                  </h2>
                  <p className="text-slate-400">{c.campaign.description}</p>
                </div>
                <div className="flex items-center gap-2 font-mono text-[11px]">
                  <span className="inline-flex items-center gap-1 rounded-full border border-amber-500/40 bg-amber-500/15 px-2.5 py-0.5 text-amber-200">
                    <Calendar className="h-3 w-3" aria-hidden="true" />
                    {c.days_remaining}d left ({c.campaign.due_date})
                  </span>
                  <span className="rounded-full border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-0.5 text-emerald-200">
                    Target: {c.campaign.target_level}
                  </span>
                </div>
              </div>

              <div className="space-y-1">
                <div className="flex justify-between">
                  <span className="text-slate-300">
                    {c.compliant_entities} / {c.total_entities} compliant entities
                  </span>
                  <strong className="font-mono text-white">{c.compliance_pct}%</strong>
                </div>
                <div className="h-2.5 rounded-full bg-slate-800 overflow-hidden">
                  <div
                    className="h-full bg-emerald-500"
                    style={{ width: `${c.compliance_pct}%` }}
                  />
                </div>
              </div>

              <div className="grid gap-4 md:grid-cols-2">
                <div className="space-y-2">
                  <div className="font-semibold text-white flex items-center gap-1.5">
                    <Trophy className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
                    Squad Leaderboard
                  </div>
                  {c.leaderboard.map((row, idx) => (
                    <div
                      key={row.team}
                      className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-900/60 px-3 py-2"
                    >
                      <span className="font-mono text-slate-200">
                        #{idx + 1} {row.team}
                      </span>
                      <span className="font-mono font-bold text-emerald-300">
                        {row.compliance_pct}% ({row.compliant}/{row.total})
                      </span>
                    </div>
                  ))}
                </div>

                <div className="space-y-2">
                  <div className="font-semibold text-white">
                    Entities Needing Action ({c.failing_entities.length})
                  </div>
                  {c.failing_entities.map((f) => (
                    <Link
                      key={f.identifier}
                      href={`/software-catalog/${c.campaign.blueprint_id}/${f.identifier}`}
                      className="block rounded-lg border border-rose-500/30 bg-rose-950/15 px-3 py-2 hover:border-rose-400/60"
                    >
                      <div className="flex justify-between font-semibold text-white">
                        <span>{f.title}</span>
                        <span className="font-mono text-[10px] text-amber-300">
                          {f.current_level}
                        </span>
                      </div>
                      <div className="text-[11px] text-rose-200/80 truncate">
                        Missing: {f.missing_rules.join(", ")}
                      </div>
                    </Link>
                  ))}
                  {c.failing_entities.length === 0 && (
                    <p className="text-emerald-300">100% em conformidade!</p>
                  )}
                </div>
              </div>
            </section>
          ))}
        </div>
      )}
    </div>
  );
}
