"use client";

import React from "react";
import { AlertTriangle, CheckCircle2, Download, ShieldCheck, TrendingUp } from "lucide-react";
import type { MeasurementScienceMetricsResponse } from "@/lib/api/types";

interface MeasurementScienceDashboardProps {
  metrics: MeasurementScienceMetricsResponse;
  onExportJson: () => void;
}

const FAILURE_LABELS: Record<string, { label: string; category: string }> = {
  does_not_look_into_need: { label: "Does not look into need (ABSENT/SEEN_ONLY)", category: "Intent" },
  looks_into_need_not_reported: {
    label: "Looks into need, does not report (CONSIDERED/IN_FILES)",
    category: "Intent",
  },
  claim_says_more_than_page: { label: "Claim says more than cited page (Overclaim)", category: "Research" },
  value_not_found_on_page: { label: "Value not found on cited page / unsourced", category: "Research" },
  value_differs_from_page: { label: "Value differs from cited page (Contradicts)", category: "Research" },
  required_items_not_found: { label: "Required items or data not found in full", category: "Research" },
  items_do_not_meet_conditions: { label: "Items do not meet stated conditions", category: "Research" },
  data_selection_not_explained: { label: "Data selection / methodology not explained", category: "Research" },
  output_violates_format: { label: "Output violates required format (score=0)", category: "Delivery" },
  numbers_states_files_disagree: { label: "Numbers, states or files do not agree", category: "Delivery" },
  other: { label: "Generic / non-actionable deliverable", category: "Delivery" },
};

export function MeasurementScienceDashboard({
  metrics,
  onExportJson,
}: MeasurementScienceDashboardProps) {
  const sf = metrics.seeded_fault_validation;
  const fm = metrics.failure_mode_breakdown;
  const cf = metrics.cost_completion_frontier;
  const hc = metrics.human_calibration;

  return (
    <div className="space-y-6" data-testid="measurement-science-dashboard">
      {/* Top KPI Row */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4">
          <div className="text-xs text-slate-400">Grounding Weighted κ (Human × AI)</div>
          <div className="mt-1 text-2xl font-bold text-indigo-300">
            {hc.grounding_weighted_kappa !== null ? hc.grounding_weighted_kappa.toFixed(3) : "Locked"}
          </div>
          <div className="mt-1 text-[11px] text-slate-400">
            {hc.grounding_samples} blind-reviewed claim(s)
          </div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4">
          <div className="text-xs text-slate-400">Rubric Weighted κ (Human × AI)</div>
          <div className="mt-1 text-2xl font-bold text-emerald-300">
            {hc.rubric_weighted_kappa !== null ? hc.rubric_weighted_kappa.toFixed(3) : "Locked"}
          </div>
          <div className="mt-1 text-[11px] text-slate-400">
            {hc.rubric_samples} blind-reviewed component(s)
          </div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Seeded-Fault Detection Gate</span>
            {sf.passed ? (
              <ShieldCheck className="h-4 w-4 text-emerald-400" />
            ) : (
              <AlertTriangle className="h-4 w-4 text-rose-400" />
            )}
          </div>
          <div className="mt-1 text-2xl font-bold text-slate-100">
            {Math.round(sf.overall_detection_rate * 100)}%
          </div>
          <div className="mt-1 text-[11px] text-slate-400">
            {sf.detected_seeded_failures}/{sf.total_seeded_failures} faults ·{" "}
            {Math.round(sf.control_false_positive_rate * 100)}% clean control FP
          </div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Deductions / 100 Components</span>
            <button
              type="button"
              onClick={onExportJson}
              className="inline-flex items-center gap-1 rounded border border-slate-700 px-2 py-0.5 text-[11px] text-slate-300 hover:border-indigo-400"
            >
              <Download className="h-3 w-3" />
              JSON
            </button>
          </div>
          <div className="mt-1 text-2xl font-bold text-amber-300">
            {fm.deductions_per_100_components.toFixed(1)}
          </div>
          <div className="mt-1 text-[11px] text-slate-400">
            {fm.total_deductions} deduction(s) across {fm.total_components} component(s)
          </div>
        </div>
      </div>

      {/* Non-Monotonic Effort Anomaly Alert */}
      {cf.effort_anomalies.length > 0 && (
        <div
          data-testid="effort-anomaly-banner"
          className="rounded-xl border border-amber-500/40 bg-amber-950/20 p-4"
        >
          <div className="flex items-center gap-2 text-xs font-semibold text-amber-200">
            <AlertTriangle className="h-4 w-4 text-amber-400" />
            <span>Non-Monotonic Reasoning Effort Detected (FinOps Warning)</span>
          </div>
          <div className="mt-2 space-y-1 text-xs text-amber-100/80">
            {cf.effort_anomalies.map((an) => (
              <div key={`${an.harness}-${an.model}-${an.higher_effort}`}>
                <code>
                  {an.harness}/{an.model}
                </code>{" "}
                raising effort <strong>{an.lower_effort}</strong> →{" "}
                <strong>{an.higher_effort}</strong> increased cost by{" "}
                <strong>+{an.cost_increase_pct.toFixed(1)}%</strong> while strict pass rate dropped{" "}
                {Math.round(an.lower_pass_rate * 100)}% → {Math.round(an.higher_pass_rate * 100)}%.
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 11-Class Failure Mode Breakdown + Seeded-Fault Table */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <h3 className="text-sm font-semibold text-slate-100">
            11-Class Failure Mode Breakdown (per 100 components)
          </h3>
          <p className="mt-0.5 text-xs text-slate-400">
            EverydayBench Table 8 taxonomy separating Intent Recognition, Research/Grounding &
            Delivery.
          </p>
          <div className="mt-4 space-y-2.5">
            {Object.entries(FAILURE_LABELS).map(([key, meta]) => {
              const rate = fm.by_failure_type_per_100[key] ?? 0;
              const widthPct = Math.min(100, rate * 2.5);
              return (
                <div key={key} className="space-y-1">
                  <div className="flex items-center justify-between text-xs">
                    <span className="text-slate-300">
                      <span className="mr-1.5 rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-400">
                        {meta.category}
                      </span>
                      {meta.label}
                    </span>
                    <span className="font-mono text-slate-200">{rate.toFixed(1)}</span>
                  </div>
                  <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                    <div
                      className="h-full rounded-full bg-indigo-500"
                      style={{ width: `${widthPct}%` }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        <div className="space-y-4">
          {/* Seeded-Fault Breakdown */}
          <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
            <h3 className="text-sm font-semibold text-slate-100">
              Controlled Seeded-Fault Grounding Audit
            </h3>
            <div className="mt-3 overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-800 text-slate-400">
                  <tr>
                    <th className="py-1.5">Fault Class</th>
                    <th className="py-1.5 text-right">Flagged / N</th>
                    <th className="py-1.5 text-right">Rate</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70 text-slate-200">
                  {Object.entries(sf.per_class).map(([cls, stat]) => (
                    <tr key={cls}>
                      <td className="py-1.5 font-mono text-[11px]">{cls}</td>
                      <td className="py-1.5 text-right">
                        {stat.flagged}/{stat.total}
                      </td>
                      <td className="py-1.5 text-right font-semibold">
                        {Math.round(stat.rate * 100)}%
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          {/* Loop 5 HITL Proposals */}
          <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
            <h3 className="text-sm font-semibold text-slate-100">
              Loop 5 Retrospective Rule Proposals (HITL Gated)
            </h3>
            {metrics.loop5_rule_proposals.length === 0 ? (
              <p className="mt-2 text-xs text-slate-400">
                Run an Open-Outcome evaluation to compile recurring failure-mode guardrails for
                AGENTS.md.
              </p>
            ) : (
              <div className="mt-3 space-y-2">
                {metrics.loop5_rule_proposals.map((prop) => (
                  <div
                    key={prop.source_category}
                    className="rounded-lg border border-indigo-500/30 bg-indigo-950/20 p-3 text-xs"
                  >
                    <div className="flex items-center justify-between font-semibold text-indigo-200">
                      <span>{prop.title}</span>
                      <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] text-amber-200">
                        {prop.occurrences}x · {prop.status}
                      </span>
                    </div>
                    <p className="mt-1 text-slate-300">{prop.rationale}</p>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Cost-Completion Pareto Frontier Table */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <div className="flex items-center gap-2">
          <TrendingUp className="h-4 w-4 text-emerald-400" />
          <h3 className="text-sm font-semibold text-slate-100">
            Cost-Completion Pareto Frontier (Model × Harness × Effort)
          </h3>
        </div>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-800 text-slate-400">
              <tr>
                <th className="py-2">Config (Harness / Model @ Effort)</th>
                <th className="py-2 text-right">Strict Pass %</th>
                <th className="py-2 text-right">Mean Cost (USD)</th>
                <th className="py-2 text-right">Mean Runtime</th>
                <th className="py-2 text-right">Pareto Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70 text-slate-200">
              {cf.points.map((pt) => (
                <tr key={pt.config_id}>
                  <td className="py-2 font-mono text-[11px]">{pt.config_id}</td>
                  <td className="py-2 text-right font-semibold">{pt.strict_pass_pct.toFixed(1)}%</td>
                  <td className="py-2 text-right font-mono">${pt.mean_cost_usd.toFixed(3)}</td>
                  <td className="py-2 text-right">{pt.mean_runtime_seconds.toFixed(0)}s</td>
                  <td className="py-2 text-right">
                    {pt.is_pareto_optimal ? (
                      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2 py-0.5 text-[10px] font-semibold text-emerald-300">
                        <CheckCircle2 className="h-3 w-3" />
                        Pareto Optimal
                      </span>
                    ) : (
                      <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[10px] text-slate-400">
                        Dominated
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
