"use client";

import { useLocale } from "@/components/LocaleProvider";
import React, { useCallback, useEffect, useState } from "react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { FlaskConical, Save, Sparkles } from "lucide-react";
import { usePortalSession } from "@/components/PortalShell";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type { PowerAnalysisResponse, ProductExperimentRecord } from "@/lib/api/types";

export default function ExperimentDesignerPage() {
  const { t } = useLocale();
  const { activeInitiativeId, openCopilot, sessionVersion } = usePortalSession();
  const { pushToast } = useToast();

  const [params, setParams] = useState({
    baseline_rate: 0.1,
    mde_relative: 0.15,
    alpha: 0.05,
    power: 0.8,
    daily_traffic: 2000,
  });
  const [powerRes, setPowerRes] = useState<PowerAnalysisResponse | null>(null);
  const [experiments, setExperiments] = useState<ProductExperimentRecord[]>([]);

  const [name, setName] = useState("Teste A/B — Onboarding Guiado com Pix");
  const [hypothesis, setHypothesis] = useState(
    "Reduzir o setup para 2 cliques aumentará a ativação em 15% sem degradar p95 latency."
  );
  const [saving, setSaving] = useState(false);

  const computePower = useCallback(async () => {
    try {
      const res = await pvsApi.computePowerAnalysis(params);
      setPowerRes(res);
    } catch {
      // unauthenticated or offline
    }
  }, [params]);

  const loadExperiments = useCallback(async () => {
    try {
      const res = await pvsApi.listExperiments(activeInitiativeId ?? undefined);
      setExperiments(res.experiments);
    } catch {
      // ignore
    }
  }, [activeInitiativeId]);

  useEffect(() => {
    void computePower();
  }, [computePower, sessionVersion]);

  useEffect(() => {
    void loadExperiments();
  }, [loadExperiments, sessionVersion]);

  async function handleSaveExperiment(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    try {
      const saved = await pvsApi.createExperiment({
        name,
        hypothesis,
        initiative_id: activeInitiativeId,
        ...params,
      });
      setExperiments((prev) => [saved, ...prev]);
      pushToast(
        "success",
        "Experimento salvo",
        `${saved.name} (${saved.power_result.total_sample_size} usuários / ~${saved.power_result.estimated_days} dias).`
      );
    } catch (err) {
      pushToast(
        "error",
        "Erro ao salvar experimento",
        err instanceof Error ? err.message : "Falha"
      );
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white flex items-center gap-2.5" data-testid="page-heading">
          <FlaskConical className="h-6 w-6 text-amber-400" aria-hidden="true" />
          {t("page.experiments.title")}</h1>
          <p className="text-sm text-slate-400 mt-1">
            Dimensione tamanho de amostra, MDE e guardrails estatísticos antes de implementar —
            evitando experimentos subdimensionados.
          </p>
        </div>
        <button
          type="button"
          onClick={() => openCopilot("Ajude a escolher MDE e guardrails para nosso teste A/B")}
          className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-3 py-2 text-xs font-semibold text-indigo-200"
        >
          <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
          Revisar com Co-Pilot
        </button>
      </div>

      {/* Interactive Sliders + Power KPIs */}
      <div className="grid gap-6 lg:grid-cols-3">
        <section className="pvs-card p-5 space-y-4 text-xs">
          <h2 className="text-sm font-semibold text-white">Parâmetros Estatísticos</h2>
          <label className="block space-y-1">
            <div className="flex justify-between text-slate-300">
              <span>Conversão Baseline</span>
              <span className="font-mono text-amber-300">
                {(params.baseline_rate * 100).toFixed(1)}%
              </span>
            </div>
            <input
              type="range"
              min={0.01}
              max={0.5}
              step={0.01}
              className="w-full"
              value={params.baseline_rate}
              onChange={(e) =>
                setParams((p) => ({ ...p, baseline_rate: Number(e.target.value) }))
              }
            />
          </label>
          <label className="block space-y-1">
            <div className="flex justify-between text-slate-300">
              <span>MDE (Lift Relativo Mínimo)</span>
              <span className="font-mono text-amber-300">
                +{(params.mde_relative * 100).toFixed(0)}%
              </span>
            </div>
            <input
              type="range"
              min={0.05}
              max={0.5}
              step={0.01}
              className="w-full"
              value={params.mde_relative}
              onChange={(e) =>
                setParams((p) => ({ ...p, mde_relative: Number(e.target.value) }))
              }
            />
          </label>
          <label className="block space-y-1">
            <div className="flex justify-between text-slate-300">
              <span>Statistical Power</span>
              <span className="font-mono text-amber-300">
                {(params.power * 100).toFixed(0)}%
              </span>
            </div>
            <input
              type="range"
              min={0.7}
              max={0.95}
              step={0.05}
              className="w-full"
              value={params.power}
              onChange={(e) => setParams((p) => ({ ...p, power: Number(e.target.value) }))}
            />
          </label>
          <label className="block space-y-1">
            <span className="text-slate-300">Tráfego Diário Elegível (usuários/dia)</span>
            <input
              type="number"
              min={10}
              className="pvs-input w-full px-3 py-1.5"
              value={params.daily_traffic}
              onChange={(e) =>
                setParams((p) => ({ ...p, daily_traffic: Math.max(10, Number(e.target.value)) }))
              }
            />
          </label>
        </section>

        <section className="lg:col-span-2 pvs-card p-5 space-y-4">
          {powerRes && (
            <>
              <div className="grid gap-3 sm:grid-cols-4 text-xs">
                <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-3">
                  <div className="text-slate-400">Amostra / Grupo</div>
                  <div className="text-lg font-bold text-white">
                    {powerRes.sample_size_per_group.toLocaleString()}
                  </div>
                </div>
                <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-3">
                  <div className="text-slate-400">Total (A + B)</div>
                  <div className="text-lg font-bold text-indigo-300">
                    {powerRes.total_sample_size.toLocaleString()}
                  </div>
                </div>
                <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-3">
                  <div className="text-slate-400">Duração Estimada</div>
                  <div className="text-lg font-bold text-amber-300">
                    ~{powerRes.estimated_days} dia(s)
                  </div>
                </div>
                <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-3">
                  <div className="text-slate-400">Cohen&apos;s h</div>
                  <div className="text-lg font-bold text-emerald-300">{powerRes.cohen_h}</div>
                </div>
              </div>

              <div className="space-y-1">
                <div className="text-xs font-semibold text-slate-300">
                  Curva de Sensibilidade: MDE (%) vs. Amostra Total Necessária
                </div>
                <div className="h-56 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart data={powerRes.sensitivity_curve}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                      <XAxis dataKey="mde_pct" unit="%" stroke="#94a3b8" fontSize={11} />
                      <YAxis stroke="#94a3b8" fontSize={11} />
                      <Tooltip
                        contentStyle={{
                          backgroundColor: "#0f172a",
                          borderColor: "#334155",
                          fontSize: 12,
                        }}
                      />
                      <Area
                        type="monotone"
                        dataKey="total_sample"
                        stroke="#f59e0b"
                        fill="#f59e0b"
                        fillOpacity={0.2}
                      />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>
              </div>
            </>
          )}
        </section>
      </div>

      {/* Save Experiment Form + Saved List */}
      <div className="grid gap-6 lg:grid-cols-2">
        <form onSubmit={handleSaveExperiment} className="pvs-card p-5 space-y-3 text-xs">
          <h2 className="text-sm font-semibold text-white flex items-center gap-2">
            <Save className="h-4 w-4 text-amber-400" aria-hidden="true" />
            Registrar Experimento na Iniciativa
          </h2>
          <input
            required
            aria-label="Nome do experimento"
            className="pvs-input w-full px-3 py-2"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <textarea
            required
            rows={3}
            aria-label="Hipótese"
            className="pvs-input w-full px-3 py-2"
            value={hypothesis}
            onChange={(e) => setHypothesis(e.target.value)}
          />
          <button
            type="submit"
            disabled={saving}
            className="rounded-lg bg-amber-600 px-4 py-2 font-semibold text-white hover:bg-amber-500 disabled:opacity-50"
          >
            {saving ? "Salvando..." : "Salvar Desenho de Experimento"}
          </button>
        </form>

        <section className="pvs-card p-5 space-y-3 text-xs">
          <h2 className="text-sm font-semibold text-white">
            Experimentos Registrados ({experiments.length})
          </h2>
          {experiments.length === 0 ? (
            <p className="text-slate-400">Nenhum experimento salvo ainda.</p>
          ) : (
            <div className="space-y-2">
              {experiments.map((exp) => (
                <div
                  key={exp.experiment_id}
                  className="rounded-lg border border-slate-800 bg-slate-900/60 p-3 space-y-1"
                >
                  <div className="flex justify-between">
                    <span className="font-semibold text-white">{exp.name}</span>
                    <span className="font-mono text-amber-300">
                      ~{exp.power_result.estimated_days}d
                    </span>
                  </div>
                  <p className="text-slate-400">{exp.hypothesis}</p>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
