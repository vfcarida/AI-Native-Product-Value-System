"use client";

import { useLocale } from "@/components/LocaleProvider";
import React, { useEffect, useState } from "react";
import Link from "next/link";
import {
  ArrowRight,
  Brain,
  Compass,
  FlaskConical,
  Plus,
  Sparkles,
  Users,
} from "lucide-react";
import { usePortalSession } from "@/components/PortalShell";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type { InitiativeRecord } from "@/lib/api/types";

const LIFECYCLE_STAGES = [
  "discovery",
  "simulation",
  "specification",
  "build",
  "ship",
  "measuring",
] as const;

const STARTER_PROMPTS = [
  {
    title: "Explorar novo produto do zero",
    prompt:
      "Quero explorar um novo produto de gestão de fluxo de caixa e cobrança automática para pequenas clínicas. Como estruturamos o Discovery e quais gêmeos digitais devemos entrevistar?",
    badge: "PM Discovery",
  },
  {
    title: "Testar proposta com Gêmeos Digitais",
    prompt:
      "Monte um Focus Group com gêmeos digitais céticos e early adopters para testar nossa nova proposta de valor e identificar objeções de preço.",
    badge: "Digital Twins",
  },
  {
    title: "Dimensionar experimento A/B",
    prompt:
      "Preciso desenhar um experimento A/B para validar aumento de 15% na ativação do onboarding com guardrails de latência.",
    badge: "Experiments",
  },
  {
    title: "Consultar Memória & Context Graph",
    prompt:
      "Mostre as memórias aprovadas do produto e os módulos impactados no Context Graph antes de propor novas mudanças.",
    badge: "Memory Hub",
  },
];

export default function ProductStudioPage() {
  const { t } = useLocale();
  const {
    initiatives,
    activeInitiativeId,
    setActiveInitiativeId,
    refreshInitiatives,
    openCopilot,
    sessionVersion,
  } = usePortalSession();
  const { pushToast } = useToast();

  const [creating, setCreating] = useState(false);
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState({
    product_name: "",
    title: "",
    problem_statement: "",
    target_outcome: "",
  });

  useEffect(() => {
    void refreshInitiatives();
  }, [refreshInitiatives, sessionVersion]);

  async function handleCreateInitiative(e: React.FormEvent) {
    e.preventDefault();
    setCreating(true);
    try {
      const created: InitiativeRecord = await pvsApi.createInitiative({
        product_name: form.product_name,
        title: form.title,
        problem_statement: form.problem_statement,
        target_outcome: form.target_outcome,
        stage: "discovery",
      });
      await refreshInitiatives();
      setActiveInitiativeId(created.initiative_id);
      setForm({ product_name: "", title: "", problem_statement: "", target_outcome: "" });
      setShowForm(false);
      pushToast(
        "success",
        "Iniciativa criada",
        `${created.title} pronta no Product Studio e conectada ao Discovery & Memória.`
      );
    } catch (err) {
      pushToast(
        "error",
        "Não foi possível criar iniciativa",
        err instanceof Error ? err.message : "Erro ao salvar iniciativa"
      );
    } finally {
      setCreating(false);
    }
  }

  return (
    <div className="space-y-6">
      {/* Hero Conversacional */}
      <section className="pvs-card p-6 bg-gradient-to-br from-indigo-950/50 via-[var(--pvs-surface)] to-slate-950/40 space-y-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1.5 max-w-2xl">
            <div className="inline-flex items-center gap-1.5 rounded-full border border-indigo-400/30 bg-indigo-500/15 px-3 py-0.5 text-[11px] font-semibold text-indigo-200">
              <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
              AI-Native Product Value Platform · Studio
            </div>
            <h1 className="text-2xl font-bold text-white" data-testid="page-heading">{t("page.studio.title")}</h1>
            <p className="text-sm text-slate-300">
              Comece conversando com o Co-Pilot estilo Antigravity ou abra diretamente o
              Discovery Canvas (OST), o Laboratório de Gêmeos Digitais (50 personas TinyTroupe),
              o Hub de Memória e o Experiment Designer.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => openCopilot()}
              className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
            >
              <Sparkles className="h-4 w-4" aria-hidden="true" />
              Conversar com AI Co-Pilot (⌘K)
            </button>
            <button
              type="button"
              onClick={() => setShowForm((v) => !v)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3.5 py-2 text-xs font-semibold text-slate-200 hover:bg-slate-800"
            >
              <Plus className="h-4 w-4" aria-hidden="true" />
              Nova Iniciativa
            </button>
          </div>
        </div>

        {/* Starter Conversational Cards */}
        <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-4">
          {STARTER_PROMPTS.map((item) => (
            <button
              key={item.title}
              type="button"
              onClick={() => openCopilot(item.prompt)}
              className="text-left rounded-xl border border-slate-800 bg-slate-900/70 p-3.5 hover:border-indigo-500/50 hover:bg-slate-800/70 transition-colors space-y-2"
            >
              <span className="inline-block rounded bg-indigo-500/20 px-2 py-0.5 text-[10px] font-mono text-indigo-300">
                {item.badge}
              </span>
              <div className="text-xs font-semibold text-white">{item.title}</div>
              <p className="text-[11px] text-slate-400 line-clamp-2">{item.prompt}</p>
            </button>
          ))}
        </div>
      </section>

      {/* New Initiative Form */}
      {showForm && (
        <form onSubmit={handleCreateInitiative} className="pvs-card p-5 space-y-4">
          <div className="text-sm font-semibold text-white">
            Criar Workspace de Produto / Iniciativa
          </div>
          <div className="grid gap-3 md:grid-cols-2 text-xs">
            <label className="space-y-1">
              <span className="text-slate-300">Produto</span>
              <input
                required
                className="pvs-input w-full px-3 py-2"
                placeholder="Ex.: FinFlow Clínicas"
                value={form.product_name}
                onChange={(e) => setForm((f) => ({ ...f, product_name: e.target.value }))}
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-300">Título da Iniciativa</span>
              <input
                required
                className="pvs-input w-full px-3 py-2"
                placeholder="Ex.: Cobrança Recorrente Automática via Pix"
                value={form.title}
                onChange={(e) => setForm((f) => ({ ...f, title: e.target.value }))}
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-300">Problema / Hipótese Inicial</span>
              <textarea
                rows={2}
                className="pvs-input w-full px-3 py-2"
                placeholder="Qual dor do cliente queremos explorar?"
                value={form.problem_statement}
                onChange={(e) => setForm((f) => ({ ...f, problem_statement: e.target.value }))}
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-300">Outcome Mensurável (Norte da OST)</span>
              <textarea
                rows={2}
                className="pvs-input w-full px-3 py-2"
                placeholder="Ex.: Reduzir inadimplência de 18% para < 7% em 90 dias"
                value={form.target_outcome}
                onChange={(e) => setForm((f) => ({ ...f, target_outcome: e.target.value }))}
              />
            </label>
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowForm(false)}
              className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-300"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={creating}
              className="rounded-lg bg-indigo-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              {creating ? "Criando..." : "Criar Iniciativa"}
            </button>
          </div>
        </form>
      )}

      {/* 4 Core Product Trio Workbenches */}
      <section className="grid gap-4 md:grid-cols-2 lg:grid-cols-4">
        <Link
          href="/discovery"
          className="pvs-card p-4 hover:border-indigo-500/50 transition-colors space-y-2"
        >
          <Compass className="h-5 w-5 text-sky-400" aria-hidden="true" />
          <div className="text-sm font-semibold text-white">Discovery &amp; OST Canvas</div>
          <p className="text-xs text-slate-400">
            Sintetize entrevistas com redação de PII, detecte contradições e construa a
            Opportunity Solution Tree visualmente.
          </p>
        </Link>
        <Link
          href="/simulations"
          className="pvs-card p-4 hover:border-indigo-500/50 transition-colors space-y-2"
        >
          <Users className="h-5 w-5 text-violet-400" aria-hidden="true" />
          <div className="text-sm font-semibold text-white">Digital Twin Lab</div>
          <p className="text-xs text-slate-400">
            Execute Focus Groups com 50 personas e 50 cenários TinyTroupe + score de realismo
            e proposta automática na Memória.
          </p>
        </Link>
        <Link
          href="/memory"
          className="pvs-card p-4 hover:border-indigo-500/50 transition-colors space-y-2"
        >
          <Brain className="h-5 w-5 text-emerald-400" aria-hidden="true" />
          <div className="text-sm font-semibold text-white">Memory &amp; Context Graph</div>
          <p className="text-xs text-slate-400">
            Aprove fatos inferidos no Memory Inbox (SHA-256 ASI06) e navegue no grafo visual
            conectando produto, decisões e código.
          </p>
        </Link>
        <Link
          href="/experiments"
          className="pvs-card p-4 hover:border-indigo-500/50 transition-colors space-y-2"
        >
          <FlaskConical className="h-5 w-5 text-amber-400" aria-hidden="true" />
          <div className="text-sm font-semibold text-white">Experiment &amp; A/B Designer</div>
          <p className="text-xs text-slate-400">
            Calcule Power Analysis interativo, curva de MDE vs. amostra e salve experimentos
            vinculados à iniciativa.
          </p>
        </Link>
      </section>

      {/* Active Initiatives Portfolio */}
      <section className="pvs-card p-5 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-white">
            Portfólio de Iniciativas ({initiatives.length})
          </h2>
          <span className="text-xs text-slate-400">
            Selecione uma iniciativa para sincronizar todas as telas e o Co-Pilot
          </span>
        </div>

        {initiatives.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-700 p-6 text-center text-xs text-slate-400 space-y-2">
            <p>Nenhuma iniciativa criada ainda neste squad.</p>
            <button
              type="button"
              onClick={() => setShowForm(true)}
              className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-3 py-1.5 font-semibold text-white"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              Criar Primeira Iniciativa
            </button>
          </div>
        ) : (
          <div className="grid gap-3 md:grid-cols-2">
            {initiatives.map((init) => {
              const isSelected = init.initiative_id === activeInitiativeId;
              const stageIdx = LIFECYCLE_STAGES.indexOf(init.stage);
              return (
                <div
                  key={init.initiative_id}
                  className={`rounded-xl border p-4 space-y-3 transition-colors ${
                    isSelected
                      ? "border-indigo-400/60 bg-indigo-500/10"
                      : "border-slate-800 bg-slate-900/60"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="text-[11px] font-mono text-indigo-300">
                        {init.product_name}
                      </div>
                      <div className="text-sm font-semibold text-white">{init.title}</div>
                    </div>
                    <button
                      type="button"
                      onClick={() => setActiveInitiativeId(init.initiative_id)}
                      className={`rounded-md px-2.5 py-1 text-[11px] font-semibold ${
                        isSelected
                          ? "bg-indigo-600 text-white"
                          : "border border-slate-700 text-slate-300 hover:bg-slate-800"
                      }`}
                    >
                      {isSelected ? "Ativa" : "Selecionar"}
                    </button>
                  </div>
                  {init.target_outcome && (
                    <p className="text-xs text-slate-300">
                      <span className="text-slate-400">Outcome:</span> {init.target_outcome}
                    </p>
                  )}
                  <div className="flex items-center gap-1">
                    {LIFECYCLE_STAGES.map((st, idx) => (
                      <div
                        key={st}
                        title={st}
                        className={`h-1.5 flex-1 rounded-full ${
                          idx <= stageIdx ? "bg-indigo-400" : "bg-slate-800"
                        }`}
                      />
                    ))}
                    <span className="ml-2 text-[10px] font-mono uppercase text-slate-400">
                      {init.stage}
                    </span>
                  </div>
                  <div className="flex flex-wrap gap-2 pt-1 text-[11px]">
                    <Link
                      href="/discovery"
                      onClick={() => setActiveInitiativeId(init.initiative_id)}
                      className="inline-flex items-center gap-1 text-sky-300 hover:underline"
                    >
                      Discovery <ArrowRight className="h-3 w-3" aria-hidden="true" />
                    </Link>
                    <Link
                      href="/simulations"
                      onClick={() => setActiveInitiativeId(init.initiative_id)}
                      className="inline-flex items-center gap-1 text-violet-300 hover:underline"
                    >
                      Digital Twins <ArrowRight className="h-3 w-3" aria-hidden="true" />
                    </Link>
                    <Link
                      href="/experiments"
                      onClick={() => setActiveInitiativeId(init.initiative_id)}
                      className="inline-flex items-center gap-1 text-amber-300 hover:underline"
                    >
                      Experiments <ArrowRight className="h-3 w-3" aria-hidden="true" />
                    </Link>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
