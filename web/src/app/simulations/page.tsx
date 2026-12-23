"use client";

import { useLocale } from "@/components/LocaleProvider";
import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  ArrowRight,
  Brain,
  CheckCircle2,
  Play,
  Search,
  Sparkles,
  Users,
} from "lucide-react";
import { usePortalSession } from "@/components/PortalShell";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type {
  DigitalTwinPersona,
  DigitalTwinScenario,
  SimulationSessionRecord,
} from "@/lib/api/types";

export default function DigitalTwinLabPage() {
  const { t } = useLocale();
  const { activeInitiativeId, openCopilot, sessionVersion } = usePortalSession();
  const { pushToast } = useToast();

  const [personas, setPersonas] = useState<DigitalTwinPersona[]>([]);
  const [scenarios, setScenarios] = useState<DigitalTwinScenario[]>([]);
  const [history, setHistory] = useState<SimulationSessionRecord[]>([]);
  const [activeResult, setActiveResult] = useState<SimulationSessionRecord | null>(null);

  const [personaSearch, setPersonaSearch] = useState("");
  const [selectedPersonaIds, setSelectedPersonaIds] = useState<string[]>([]);
  const [customPersonaDesc, setCustomPersonaDesc] = useState("");
  const [selectedScenarioId, setSelectedScenarioId] = useState("");
  const [conceptPrompt, setConceptPrompt] = useState(
    "Novo produto de cobrança automática via Pix com régua inteligente no WhatsApp para pequenas clínicas (R$ 149/mês sem fidelidade)."
  );
  const [running, setRunning] = useState(false);

  const loadCatalog = useCallback(async () => {
    try {
      const [pRes, sRes, hRes] = await Promise.all([
        pvsApi.listSimulationPersonas(personaSearch || undefined),
        pvsApi.listSimulationScenarios(),
        pvsApi.listSimulations(activeInitiativeId ?? undefined),
      ]);
      setPersonas(pRes.personas);
      setScenarios(sRes.scenarios);
      setHistory(hRes.simulations);
      setSelectedPersonaIds((prev) =>
        prev.length > 0 ? prev : pRes.personas.slice(0, 3).map((p) => p.id)
      );
      setSelectedScenarioId((prev) => prev || sRes.scenarios[0]?.id || "");
    } catch {
      // unauthenticated or offline
    }
  }, [personaSearch, activeInitiativeId]);

  useEffect(() => {
    void loadCatalog();
  }, [loadCatalog, sessionVersion]);

  function togglePersona(id: string) {
    setSelectedPersonaIds((prev) =>
      prev.includes(id)
        ? prev.filter((p) => p !== id)
        : prev.length < 6
          ? [...prev, id]
          : prev
    );
  }

  async function handleRunSimulation(e: React.FormEvent) {
    e.preventDefault();
    setRunning(true);
    try {
      const res = await pvsApi.runSimulation({
        scenario_id: selectedScenarioId || null,
        custom_task: conceptPrompt,
        persona_ids: selectedPersonaIds,
        custom_persona_descriptions: customPersonaDesc.trim() ? [customPersonaDesc.trim()] : [],
        initiative_id: activeInitiativeId,
        max_turns: 6,
        propose_memories: true,
      });
      setActiveResult(res);
      setHistory((prev) => [res, ...prev]);
      pushToast(
        "success",
        "Focus Group com Gêmeos Digitais concluído",
        `Score de realismo: ${String(res.realism.overall_score ?? "-")}/100 · Aprendizado enviado ao Memory Inbox.`
      );
    } catch (err) {
      pushToast(
        "error",
        "Falha na simulação",
        err instanceof Error ? err.message : "Erro ao executar TinyTroupe"
      );
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white flex items-center gap-2.5" data-testid="page-heading">
          <Users className="h-6 w-6 text-violet-400" aria-hidden="true" />
          {t("page.simulations.title")}</h1>
          <p className="text-sm text-slate-400 mt-1">
            Valide propostas de valor, pricing e fluxos UX com 50 personas e 50 cenários
            TinyTroupe antes de escrever código — com score de realismo e proposta automática na
            Memória.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() =>
              openCopilot(
                "Ajude a escolher os melhores gêmeos digitais e perguntas para este Focus Group"
              )
            }
            className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-3 py-2 text-xs font-semibold text-indigo-200"
          >
            <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
            Moderar com Co-Pilot
          </button>
          <Link
            href="/experiments"
            className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3 py-2 text-xs font-semibold text-white hover:bg-amber-500"
          >
            Desenhar Experimento A/B
            <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
          </Link>
        </div>
      </div>

      {/* Simulation Builder */}
      <form onSubmit={handleRunSimulation} className="grid gap-6 lg:grid-cols-3">
        <section className="pvs-card p-4 space-y-3 text-xs">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white">
              1. Audiência ({selectedPersonaIds.length}/6 selecionadas)
            </h2>
            <span className="font-mono text-[10px] text-slate-400">
              {personas.length} templates
            </span>
          </div>
          <div className="flex items-center gap-1.5">
            <Search className="h-3.5 w-3.5 text-slate-500" aria-hidden="true" />
            <input
              aria-label="Filtrar personas"
              className="pvs-input flex-1 px-2.5 py-1.5"
              value={personaSearch}
              onChange={(e) => setPersonaSearch(e.target.value)}
              placeholder="Buscar por ocupação, perfil..."
            />
          </div>
          <div className="max-h-56 overflow-y-auto space-y-1.5">
            {personas.slice(0, 20).map((p) => {
              const chosen = selectedPersonaIds.includes(p.id);
              return (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => togglePersona(p.id)}
                  className={`w-full text-left rounded-lg border p-2 transition-colors ${
                    chosen
                      ? "border-violet-400 bg-violet-500/15 text-white"
                      : "border-slate-800 bg-slate-900/60 text-slate-300 hover:border-slate-700"
                  }`}
                >
                  <div className="font-semibold truncate">{p.name}</div>
                  <div className="text-[10px] text-slate-400 truncate">
                    {String(p.demographics.occupation ?? "")} · tech:{" "}
                    {String(p.psychographics.tech_savviness ?? "")}
                  </div>
                </button>
              );
            })}
          </div>
          <input
            aria-label="Persona customizada opcional"
            className="pvs-input w-full px-2.5 py-1.5"
            value={customPersonaDesc}
            onChange={(e) => setCustomPersonaDesc(e.target.value)}
            placeholder="+ Persona ad-hoc (ex.: CFO cético de 52 anos em São Paulo)"
          />
        </section>

        <section className="lg:col-span-2 pvs-card p-4 space-y-4 text-xs">
          <h2 className="text-sm font-semibold text-white">
            2. Cenário &amp; Conceito / Protótipo sob Avaliação
          </h2>
          <label className="block space-y-1">
            <span className="text-slate-300">
              Cenário Declarativo ({scenarios.length} disponíveis)
            </span>
            <select
              className="pvs-input w-full px-3 py-2"
              value={selectedScenarioId}
              onChange={(e) => setSelectedScenarioId(e.target.value)}
            >
              <option value="">Focus Group Livre (Custom)</option>
              {scenarios.map((sc) => (
                <option key={sc.id} value={sc.id}>
                  [{sc.category}] {sc.name} ({sc.complexity})
                </option>
              ))}
            </select>
          </label>
          <label className="block space-y-1">
            <span className="text-slate-300">
              Proposta de Valor, Pricing ou Fluxo UX para os Gêmeos Avaliarem
            </span>
            <textarea
              rows={4}
              className="pvs-input w-full px-3 py-2"
              value={conceptPrompt}
              onChange={(e) => setConceptPrompt(e.target.value)}
            />
          </label>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span className="text-[11px] text-slate-400">
              Os principais achados são enviados automaticamente ao Memory Inbox para revisão.
            </span>
            <button
              type="submit"
              disabled={running}
              className="inline-flex items-center gap-2 rounded-lg bg-violet-600 px-5 py-2.5 text-xs font-semibold text-white hover:bg-violet-500 disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" aria-hidden="true" />
              {running ? "Executando Focus Group..." : "Rodar Simulação com Gêmeos Digitais"}
            </button>
          </div>
        </section>
      </form>

      {/* Active Simulation Result */}
      {activeResult && (
        <section className="pvs-card p-5 space-y-4 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-base font-bold text-white">{activeResult.scenario_name}</h2>
              <div className="text-slate-400">
                {activeResult.persona_ids.length} gêmeos digitais · {activeResult.transcript.length}{" "}
                turnos registrados
              </div>
            </div>
            <div className="flex items-center gap-3">
              <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3 py-1.5 text-emerald-200 font-semibold">
                Realism Score: {activeResult.realism.overall_score ?? "-"}/100
              </div>
              <Link
                href="/memory"
                className="inline-flex items-center gap-1 rounded-lg border border-amber-500/40 bg-amber-500/15 px-3 py-1.5 text-amber-200 font-semibold"
              >
                <Brain className="h-3.5 w-3.5" aria-hidden="true" />
                Revisar no Memory Inbox
              </Link>
            </div>
          </div>

          {/* Calibration Disclaimer */}
          <div className="rounded-lg border border-amber-500/35 bg-amber-500/10 p-3 flex items-start gap-2 text-amber-200">
            <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
            <span>
              {activeResult.disclaimer ||
                "Saída sintética direcional — valide hipóteses críticas com usuários reais antes do lançamento."}
            </span>
          </div>

          {/* Realism Breakdown */}
          <div className="grid gap-2 sm:grid-cols-4">
            {[
              ["Diversidade", activeResult.realism.response_diversity],
              ["Consistência Demográfica", activeResult.realism.demographic_consistency],
              ["Plausibilidade", activeResult.realism.interaction_plausibility],
              ["Coerência", activeResult.realism.conversational_coherence],
            ].map(([label, val]) => (
              <div
                key={String(label)}
                className="rounded-lg border border-slate-800 bg-slate-900/60 p-2.5"
              >
                <div className="text-[10px] text-slate-400">{label}</div>
                <div className="text-sm font-bold text-white">{String(val ?? "-")}/100</div>
              </div>
            ))}
          </div>

          {/* Live Transcript */}
          <div className="space-y-2 max-h-80 overflow-y-auto pr-1">
            {activeResult.transcript.map((turn, idx) => (
              <div
                key={idx}
                className="rounded-lg border border-slate-800 bg-slate-900/70 p-3 space-y-1"
              >
                <div className="flex items-center justify-between text-[11px]">
                  <span className="font-semibold text-violet-300">
                    {String(turn.speaker ?? turn.persona_id ?? `Persona ${idx + 1}`)}
                  </span>
                  <span className="font-mono text-slate-500">Turno #{turn.turn ?? idx + 1}</span>
                </div>
                <p className="text-slate-200 leading-relaxed">
                  {String(turn.message ?? turn.content ?? "")}
                </p>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Recent Simulations History */}
      {history.length > 0 && (
        <section className="pvs-card p-4 space-y-2.5 text-xs">
          <h2 className="text-sm font-semibold text-white">
            Simulações Recentes ({history.length})
          </h2>
          <div className="grid gap-2 md:grid-cols-2">
            {history.slice(0, 6).map((sim) => (
              <button
                key={sim.session_id}
                type="button"
                onClick={() => setActiveResult(sim)}
                className="text-left rounded-lg border border-slate-800 bg-slate-900/60 p-3 hover:border-violet-500/40 flex items-center justify-between gap-2"
              >
                <div>
                  <div className="font-semibold text-white">{sim.scenario_name}</div>
                  <div className="text-[11px] text-slate-400">
                    {sim.persona_ids.length} personas · realism {sim.realism.overall_score ?? "-"}
                    /100
                  </div>
                </div>
                <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0" aria-hidden="true" />
              </button>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
