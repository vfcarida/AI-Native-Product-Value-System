"use client";

import { useLocale } from "@/components/LocaleProvider";
import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  ArrowRight,
  Brain,
  CheckCircle2,
  DollarSign,
  Plus,
  RefreshCw,
  Sparkles,
  Target,
  TrendingUp,
} from "lucide-react";
import { usePortalSession } from "@/components/PortalShell";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type {
  OutcomesListResponse,
  ProductMemoryRecord,
  ProductOutcomeRecord,
} from "@/lib/api/types";

export default function OutcomesAndRoiPage() {
  const { t } = useLocale();
  const { activeInitiativeId, initiatives, openCopilot, sessionVersion } =
    usePortalSession();
  const { pushToast } = useToast();

  const [data, setData] = useState<OutcomesListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [lastOutcome, setLastOutcome] = useState<ProductOutcomeRecord | null>(
    null
  );
  const [lastMemoryProposal, setLastMemoryProposal] =
    useState<ProductMemoryRecord | null>(null);

  const [form, setForm] = useState({
    metric_name: "Ativação Pix D7 (%)",
    baseline_value: 22.0,
    actual_value: 27.5,
    control_delta_pct: 3.0,
    twin_predicted_delta_pct: 20.0,
    attribution_method: "did" as "did" | "psm" | "rdd" | "its",
    ai_cost_usd: 185.0,
    estimated_value_usd: 14500.0,
    propose_memory: true,
  });

  const activeInitiative =
    initiatives.find((i) => i.initiative_id === activeInitiativeId) ?? null;

  const loadOutcomes = useCallback(async () => {
    setLoading(true);
    try {
      const res = await pvsApi.listOutcomes(activeInitiativeId ?? undefined);
      setData(res);
    } catch {
      // unauthenticated or offline
    } finally {
      setLoading(false);
    }
  }, [activeInitiativeId]);

  useEffect(() => {
    void loadOutcomes();
  }, [loadOutcomes, sessionVersion]);

  async function handleRecordOutcome(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    try {
      const res = await pvsApi.recordOutcome({
        ...form,
        initiative_id: activeInitiativeId,
      });
      setLastOutcome(res.outcome);
      setLastMemoryProposal(res.memory_proposal);
      await loadOutcomes();
      pushToast(
        "success",
        "Outcome pós-lançamento registrado",
        `Causal Lift: ${res.outcome.causal_lift_pct >= 0 ? "+" : ""}${
          res.outcome.causal_lift_pct
        }% · ROI: ${res.outcome.roi_multiple}x${
          res.memory_proposal ? " · Aprendizado enviado ao Memory Inbox" : ""
        }.`
      );
    } catch (err) {
      pushToast(
        "error",
        "Falha ao registrar outcome",
        err instanceof Error ? err.message : "Erro ao salvar medição causal."
      );
    } finally {
      setSubmitting(false);
    }
  }

  const outcomes = data?.outcomes ?? [];
  const summary = data?.summary ?? {
    total_ai_cost_usd: 0,
    total_value_usd: 0,
    portfolio_roi_multiple: 0,
    avg_twin_error_pp: 0,
    twin_calibration_score: 100,
  };

  const chartData = outcomes.map((o) => ({
    name:
      o.metric_name.length > 22
        ? `${o.metric_name.slice(0, 20)}…`
        : o.metric_name,
    twin_predicted: o.twin_predicted_delta_pct,
    causal_actual: o.causal_lift_pct,
  }));

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white flex items-center gap-2.5" data-testid="page-heading">
          <TrendingUp
              className="h-6 w-6 text-emerald-400"
              aria-hidden="true"
            />
          {t("page.outcomes.title")}</h1>
          <p className="text-sm text-slate-400">
            Feche o ciclo de valor: meça o impacto causal real (DiD/PSM/RDD/ITS),
            calibre as previsões dos Gêmeos Digitais e retroalimente a Memória do
            Produto automaticamente.
            {activeInitiative ? ` · Iniciativa: ${activeInitiative.title}` : ""}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() =>
              openCopilot(
                "Analise a calibração entre Gêmeos Digitais e resultados reais pós-lançamento"
              )
            }
            className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-400/40 bg-indigo-500/15 px-3 py-2 text-xs font-semibold text-indigo-200 hover:bg-indigo-500/25"
          >
            <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
            Analisar com Co-Pilot
          </button>
          <button
            type="button"
            onClick={() => void loadOutcomes()}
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

      {/* Portfolio ROI & Calibration KPI Strip */}
      <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="pvs-card p-4 space-y-1">
          <div className="text-xs text-slate-400 flex items-center gap-1.5">
            <DollarSign className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
            Custo Total de IA
          </div>
          <div className="text-2xl font-bold font-mono text-white">
            ${summary.total_ai_cost_usd.toLocaleString("en-US", { minimumFractionDigits: 2 })}
          </div>
          <div className="text-[11px] text-slate-500">
            Tokens + simulações + runs atribuídos
          </div>
        </div>

        <div className="pvs-card p-4 space-y-1">
          <div className="text-xs text-slate-400 flex items-center gap-1.5">
            <TrendingUp className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
            Valor Estimado Criado
          </div>
          <div className="text-2xl font-bold font-mono text-emerald-300">
            ${summary.total_value_usd.toLocaleString("en-US", { minimumFractionDigits: 2 })}
          </div>
          <div className="text-[11px] text-slate-500">
            Impacto incremental verificado ({outcomes.length} medição(ões))
          </div>
        </div>

        <div className="pvs-card p-4 space-y-1">
          <div className="text-xs text-slate-400 flex items-center gap-1.5">
            <Target className="h-3.5 w-3.5 text-indigo-400" aria-hidden="true" />
            Portfolio ROI Multiple
          </div>
          <div
            data-testid="portfolio-roi-value"
            className="text-2xl font-bold font-mono text-indigo-300"
          >
            {summary.portfolio_roi_multiple.toFixed(1)}x
          </div>
          <div className="text-[11px] text-slate-500">
            Retorno sobre investimento em IA
          </div>
        </div>

        <div className="pvs-card p-4 space-y-1">
          <div className="text-xs text-slate-400 flex items-center gap-1.5">
            <Brain className="h-3.5 w-3.5 text-purple-400" aria-hidden="true" />
            Calibração Digital Twin
          </div>
          <div
            data-testid="twin-calibration-score"
            className="text-2xl font-bold font-mono text-purple-300"
          >
            {summary.twin_calibration_score.toFixed(1)} / 100
          </div>
          <div className="text-[11px] text-slate-500">
            Erro médio: {summary.avg_twin_error_pp.toFixed(1)}pp (Twin vs. Causal)
          </div>
        </div>
      </section>

      {/* Latest Calibration + Memory Learning Loop Banner */}
      {lastOutcome && (
        <div
          data-testid="twin-calibration-banner"
          className="rounded-xl border border-emerald-500/40 bg-emerald-950/25 p-4 flex flex-wrap items-center justify-between gap-4 text-xs"
        >
          <div className="space-y-1">
            <div className="font-semibold text-emerald-200 flex items-center gap-1.5">
              <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
              Calibração Gêmeo Digital vs. Realidade — {lastOutcome.metric_name}
            </div>
            <p className="text-slate-200">{lastOutcome.calibration_note}</p>
            {lastMemoryProposal && (
              <p className="text-[11px] text-emerald-300/90">
                Learning Loop ativo: proposta{" "}
                <code>{lastMemoryProposal.memory_id}</code> criada no Memory Inbox
                (<code>pending_review</code>).
              </p>
            )}
          </div>
          {lastMemoryProposal && (
            <Link
              href="/memory"
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-500"
            >
              Revisar no Memory Inbox
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          )}
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-12">
        {/* Record Outcome Form */}
        <form
          onSubmit={handleRecordOutcome}
          className="lg:col-span-5 pvs-card p-5 space-y-4 text-xs"
        >
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white flex items-center gap-2">
              <Plus className="h-4 w-4 text-emerald-400" aria-hidden="true" />
              Registrar Outcome Pós-Lançamento
            </h2>
            <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-[10px] text-slate-300">
              {form.attribution_method.toUpperCase()}
            </span>
          </div>

          <label className="block space-y-1">
            <span className="text-slate-300">Métrica de Negócio</span>
            <input
              className="pvs-input w-full px-3 py-2"
              value={form.metric_name}
              onChange={(e) =>
                setForm((f) => ({ ...f, metric_name: e.target.value }))
              }
              required
            />
          </label>

          <div className="grid grid-cols-2 gap-3">
            <label className="block space-y-1">
              <span className="text-slate-300">Baseline (pré-lançamento)</span>
              <input
                type="number"
                step="0.01"
                min="0.01"
                className="pvs-input w-full px-3 py-1.5 font-mono"
                value={form.baseline_value}
                onChange={(e) =>
                  setForm((f) => ({
                    ...f,
                    baseline_value: Number(e.target.value) || 0.01,
                  }))
                }
                required
              />
            </label>
            <label className="block space-y-1">
              <span className="text-slate-300">Valor Real (produção)</span>
              <input
                type="number"
                step="0.01"
                min="0"
                className="pvs-input w-full px-3 py-1.5 font-mono"
                value={form.actual_value}
                onChange={(e) =>
                  setForm((f) => ({
                    ...f,
                    actual_value: Number(e.target.value) || 0,
                  }))
                }
                required
              />
            </label>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <label className="block space-y-1">
              <span className="text-slate-300">Grupo Controle Delta (%)</span>
              <input
                type="number"
                step="0.1"
                className="pvs-input w-full px-3 py-1.5 font-mono"
                value={form.control_delta_pct}
                onChange={(e) =>
                  setForm((f) => ({
                    ...f,
                    control_delta_pct: Number(e.target.value) || 0,
                  }))
                }
              />
            </label>
            <label className="block space-y-1">
              <span className="text-slate-300">Previsão Gêmeo Digital (%)</span>
              <input
                type="number"
                step="0.1"
                className="pvs-input w-full px-3 py-1.5 font-mono"
                value={form.twin_predicted_delta_pct}
                onChange={(e) =>
                  setForm((f) => ({
                    ...f,
                    twin_predicted_delta_pct: Number(e.target.value) || 0,
                  }))
                }
              />
            </label>
          </div>

          <div className="grid grid-cols-3 gap-2">
            <label className="block space-y-1">
              <span className="text-slate-300">Método Causal</span>
              <select
                className="pvs-input w-full px-2 py-1.5"
                value={form.attribution_method}
                onChange={(e) =>
                  setForm((f) => ({
                    ...f,
                    attribution_method: e.target.value as
                      | "did"
                      | "psm"
                      | "rdd"
                      | "its",
                  }))
                }
              >
                <option value="did">DiD</option>
                <option value="psm">PSM</option>
                <option value="rdd">RDD</option>
                <option value="its">ITS</option>
              </select>
            </label>
            <label className="block space-y-1">
              <span className="text-slate-300">Custo IA (USD)</span>
              <input
                type="number"
                step="1"
                min="0"
                className="pvs-input w-full px-2.5 py-1.5 font-mono"
                value={form.ai_cost_usd}
                onChange={(e) =>
                  setForm((f) => ({
                    ...f,
                    ai_cost_usd: Number(e.target.value) || 0,
                  }))
                }
              />
            </label>
            <label className="block space-y-1">
              <span className="text-slate-300">Valor Gerado (USD)</span>
              <input
                type="number"
                step="10"
                min="0"
                className="pvs-input w-full px-2.5 py-1.5 font-mono"
                value={form.estimated_value_usd}
                onChange={(e) =>
                  setForm((f) => ({
                    ...f,
                    estimated_value_usd: Number(e.target.value) || 0,
                  }))
                }
              />
            </label>
          </div>

          <label className="inline-flex items-center gap-2 text-slate-300 cursor-pointer">
            <input
              type="checkbox"
              checked={form.propose_memory}
              onChange={(e) =>
                setForm((f) => ({ ...f, propose_memory: e.target.checked }))
              }
            />
            Retroalimentar automaticamente o Memory Inbox com a calibração
          </label>

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
          >
            {submitting
              ? "Calculando Lift Causal & Calibrando..."
              : "Registrar Outcome & Calibrar Memória"}
          </button>
        </form>

        {/* Digital Twin vs Reality BarChart */}
        <section className="lg:col-span-7 pvs-card p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-white">
                Painel Gêmeo Digital vs. Realidade (Lift %)
              </h2>
              <p className="text-xs text-slate-400">
                Comparação direta entre a previsão sintética (TinyTroupe) e o lift
                causal verificado em produção.
              </p>
            </div>
          </div>

          {chartData.length === 0 ? (
            <div className="h-64 rounded-lg border border-dashed border-slate-800 flex items-center justify-center text-xs text-slate-400 px-6 text-center">
              Registre um outcome pós-lançamento ao lado para visualizar a calibração
              entre a previsão dos Gêmeos Digitais e o impacto causal real.
            </div>
          ) : (
            <div className="h-72 w-full" data-testid="twin-vs-reality-chart">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart
                  data={chartData}
                  margin={{ top: 10, right: 16, left: 0, bottom: 12 }}
                >
                  <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                  <XAxis
                    dataKey="name"
                    stroke="#94a3b8"
                    tick={{ fontSize: 11 }}
                  />
                  <YAxis
                    stroke="#94a3b8"
                    tick={{ fontSize: 11 }}
                    unit="%"
                  />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#0f172a",
                      borderColor: "#334155",
                      fontSize: "12px",
                    }}
                  />
                  <Legend wrapperStyle={{ fontSize: "12px" }} />
                  <ReferenceLine y={0} stroke="#475569" />
                  <Bar
                    dataKey="twin_predicted"
                    name="Previsão Gêmeo Digital (%)"
                    fill="#a855f7"
                    radius={[4, 4, 0, 0]}
                  />
                  <Bar
                    dataKey="causal_actual"
                    name="Lift Causal Real (%)"
                    fill="#10b981"
                    radius={[4, 4, 0, 0]}
                  />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </section>
      </div>

      {/* Recorded Outcomes Table */}
      <section className="pvs-card overflow-hidden">
        <div className="px-5 py-4 border-b border-[var(--pvs-border)] flex items-center justify-between">
          <h2 className="text-sm font-semibold text-white">
            Histórico de Medições Causais ({outcomes.length})
          </h2>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-900/70 text-slate-400 uppercase tracking-wider text-[11px]">
              <tr>
                <th className="px-5 py-3">Métrica</th>
                <th className="px-4 py-3">Método</th>
                <th className="px-4 py-3">Baseline → Real</th>
                <th className="px-4 py-3">Twin Forecast</th>
                <th className="px-4 py-3">Causal Lift (95% CI)</th>
                <th className="px-4 py-3">ROI</th>
                <th className="px-4 py-3">Calibração</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/80">
              {outcomes.map((o) => (
                <tr key={o.outcome_id} className="hover:bg-slate-800/30">
                  <td className="px-5 py-3 font-semibold text-white">
                    {o.metric_name}
                  </td>
                  <td className="px-4 py-3 font-mono uppercase text-indigo-300">
                    {o.attribution_method}
                  </td>
                  <td className="px-4 py-3 font-mono text-slate-300">
                    {o.baseline_value} → {o.actual_value}
                  </td>
                  <td className="px-4 py-3 font-mono text-purple-300">
                    {o.twin_predicted_delta_pct >= 0 ? "+" : ""}
                    {o.twin_predicted_delta_pct.toFixed(1)}%
                  </td>
                  <td className="px-4 py-3 font-mono text-emerald-300">
                    {o.causal_lift_pct >= 0 ? "+" : ""}
                    {o.causal_lift_pct.toFixed(1)}%
                    {o.confidence_interval.length === 2 && (
                      <span className="block text-[10px] text-slate-400">
                        [{o.confidence_interval[0]}%, {o.confidence_interval[1]}%]
                      </span>
                    )}
                  </td>
                  <td className="px-4 py-3 font-mono font-bold text-white">
                    {o.roi_multiple.toFixed(1)}x
                  </td>
                  <td className="px-4 py-3 text-slate-300 max-w-sm">
                    {o.calibration_note}
                  </td>
                </tr>
              ))}
              {!loading && outcomes.length === 0 && (
                <tr>
                  <td
                    colSpan={7}
                    className="px-5 py-8 text-center text-slate-400"
                  >
                    Nenhum outcome pós-lançamento registrado ainda.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
