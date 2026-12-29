"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Play, RefreshCw, Scale } from "lucide-react";
import { BlindReviewWorkbench } from "@/components/calibration/BlindReviewWorkbench";
import { MeasurementScienceDashboard } from "@/components/calibration/MeasurementScienceDashboard";
import { useLocale } from "@/components/LocaleProvider";
import { usePortalSession } from "@/components/PortalShell";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type {
  CalibrationSessionRecord,
  MeasurementScienceMetricsResponse,
  OpenOutcomeRunResponse,
  OpenOutcomeTaskSpecRecord,
} from "@/lib/api/types";

type ActiveTab = "grounding" | "rubric" | "metrics" | "open_eval";

export default function CalibrationPage() {
  const { t } = useLocale();
  const { sessionVersion } = usePortalSession();
  const { pushToast } = useToast();

  const [tab, setTab] = useState<ActiveTab>("grounding");
  const [sessions, setSessions] = useState<CalibrationSessionRecord[]>([]);
  const [metrics, setMetrics] = useState<MeasurementScienceMetricsResponse | null>(null);
  const [tasks, setTasks] = useState<OpenOutcomeTaskSpecRecord[]>([]);
  const [selectedTaskId, setSelectedTaskId] = useState("fin-pdlc-pix-credit-spec");
  const [submissionMarkdown, setSubmissionMarkdown] = useState(
    "Recommended: PixFlow. Acceptance criteria: conversion lift >= 12% under ADR-014. " +
      "Enforces Bacen Open Finance consent revocation and LGPD Art. 18 data minimization."
  );
  const [lastEval, setLastEval] = useState<OpenOutcomeRunResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [sessRes, metricsRes, tasksRes] = await Promise.all([
        pvsApi.listCalibrationSessions(),
        pvsApi.getMeasurementScienceMetrics(),
        pvsApi.listOpenOutcomeTasks(),
      ]);
      setSessions(sessRes.sessions);
      setMetrics(metricsRes);
      setTasks(tasksRes.tasks);
    } catch (err) {
      pushToast(
        "error",
        err instanceof Error ? err.message : "Failed to load calibration workbench"
      );
    } finally {
      setLoading(false);
    }
  }, [pushToast]);

  useEffect(() => {
    void loadAll();
  }, [loadAll, sessionVersion]);

  const handleSubmitAnnotation = async (payload: {
    session_id: string;
    item_id: string;
    human_rating: number;
    confidence: "low" | "medium" | "high";
    rationale: string;
  }) => {
    setSubmitting(true);
    try {
      const updated = await pvsApi.submitCalibrationAnnotation(payload.session_id, {
        item_id: payload.item_id,
        human_rating: payload.human_rating,
        confidence: payload.confidence,
        rationale: payload.rationale,
      });
      setSessions((prev) =>
        prev.map((s) => (s.session_id === updated.session_id ? updated : s))
      );
      if (updated.judge_unlocked) {
        pushToast("success", "Blind session completed — AI Judge verdicts & Weighted κ unlocked.");
        const freshMetrics = await pvsApi.getMeasurementScienceMetrics();
        setMetrics(freshMetrics);
      } else {
        pushToast("success", "Blind annotation saved.");
      }
    } catch (err) {
      pushToast("error", err instanceof Error ? err.message : "Failed to save annotation");
    } finally {
      setSubmitting(false);
    }
  };

  const handleRunOpenOutcome = async () => {
    setSubmitting(true);
    try {
      const res = await pvsApi.runOpenOutcomeEval({
        task_id: selectedTaskId,
        submission: {
          recommended_option: "PixFlow",
          deliverable_markdown: submissionMarkdown,
          items: [{ name: "PixFlow", cost_usd: 1200 }],
          total_cost_usd: 1200,
          budget_cap_usd: 5000,
          claims: [
            {
              claim_id: "c1",
              claim:
                "PixFlow supports 12 monthly installments with Bacen consent revocation and LGPD Art 18.",
              cited_url: "https://docs.bank.internal/pix/installments-v2",
            },
          ],
        },
        sources: [
          {
            url: "https://docs.bank.internal/pix/installments-v2",
            title: "PixFlow Policy v2",
            content:
              "PixFlow supports 12 monthly installments at 1.99% with Bacen consent revocation and LGPD Art 18 data minimization.",
            accessible: true,
          },
        ],
      });
      setLastEval(res);
      const freshMetrics = await pvsApi.getMeasurementScienceMetrics();
      setMetrics(freshMetrics);
      pushToast(
        res.evaluation.passed ? "success" : "info",
        `Open-Outcome Eval finished: ${res.evaluation.overall_pct}% (${res.evaluation.passed ? "PASSED" : "BLOCKED"})`
      );
    } catch (err) {
      pushToast("error", err instanceof Error ? err.message : "Evaluation failed");
    } finally {
      setSubmitting(false);
    }
  };

  const handleExportJson = () => {
    if (!metrics) return;
    const blob = new Blob([JSON.stringify(metrics, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "pvs-everydaybench-measurement-science.json";
    a.click();
    URL.revokeObjectURL(url);
  };

  const groundingSession = sessions.find((s) => s.mode === "grounding") ?? null;
  const rubricSession = sessions.find((s) => s.mode === "rubric") ?? null;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <Scale className="h-5 w-5 text-indigo-400" />
            <h1 className="text-xl font-bold text-slate-100">
              {t("nav.item.calibration", "EverydayBench Calibration & Measurement Science")}
            </h1>
          </div>
          <p className="mt-1 text-xs text-slate-400">
            Blind anti-anchoring human validation (Weighted κ), 3-route Open-Outcome Evals,
            11-class failure auditing & Cost-Completion Pareto frontier.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadAll()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-indigo-400"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      {/* Navigation Tabs */}
      <div className="flex flex-wrap gap-2 border-b border-slate-800 pb-2">
        {(
          [
            ["grounding", "1. Blind Grounding Review"],
            ["rubric", "2. Blind Rubric Review"],
            ["metrics", "3. Measurement Science & Pareto"],
            ["open_eval", "4. Open-Outcome Eval Lab"],
          ] as const
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            onClick={() => setTab(id)}
            className={`rounded-lg px-3.5 py-2 text-xs font-semibold transition ${
              tab === id
                ? "bg-indigo-600 text-white"
                : "bg-slate-900 text-slate-300 hover:bg-slate-800"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {loading && !metrics ? (
        <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-8 text-center text-sm text-slate-400">
          Loading blind calibration queues and measurement science metrics...
        </div>
      ) : (
        <>
          {tab === "grounding" && groundingSession && (
            <BlindReviewWorkbench
              session={groundingSession}
              submitting={submitting}
              onSubmitAnnotation={handleSubmitAnnotation}
            />
          )}

          {tab === "rubric" && rubricSession && (
            <BlindReviewWorkbench
              session={rubricSession}
              submitting={submitting}
              onSubmitAnnotation={handleSubmitAnnotation}
            />
          )}

          {tab === "metrics" && metrics && (
            <MeasurementScienceDashboard metrics={metrics} onExportJson={handleExportJson} />
          )}

          {tab === "open_eval" && (
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              <div className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/70 p-4">
                <h2 className="text-sm font-semibold text-slate-100">
                  Regulated PDLC & Financial-Services Open-Outcome Eval
                </h2>
                <div>
                  <label className="block text-xs font-medium text-slate-400">
                    Pre-Execution Success Specification
                  </label>
                  <select
                    value={selectedTaskId}
                    onChange={(e) => setSelectedTaskId(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-200"
                  >
                    {tasks.map((t) => (
                      <option key={t.task_id} value={t.task_id}>
                        [{t.task_category}] {t.title}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-400">
                    Submitted Agent Deliverable (Markdown)
                  </label>
                  <textarea
                    rows={6}
                    value={submissionMarkdown}
                    onChange={(e) => setSubmissionMarkdown(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 p-3 text-xs text-slate-200"
                  />
                </div>
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => void handleRunOpenOutcome()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-40"
                >
                  <Play className="h-3.5 w-3.5" />
                  Run 3-Route Eval + 11-Class Trace Audit
                </button>
              </div>

              <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/70 p-4">
                <h2 className="text-sm font-semibold text-slate-100">3-Route Verdict & Audit</h2>
                {!lastEval ? (
                  <p className="text-xs text-slate-400">
                    Execute an evaluation to inspect component scores (floor ≥ 3, overall ≥ 85%),
                    11-class failure deductions, and Loop 5 rule proposals.
                  </p>
                ) : (
                  <div className="space-y-3 text-xs">
                    <div className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950 p-3">
                      <span className="font-semibold text-slate-200">
                        Score: {lastEval.evaluation.overall_pct}% · Min Component:{" "}
                        {lastEval.evaluation.min_component_score}/5
                      </span>
                      <span
                        className={`rounded-full px-2.5 py-0.5 font-semibold ${
                          lastEval.evaluation.passed
                            ? "bg-emerald-500/20 text-emerald-300"
                            : "bg-rose-500/20 text-rose-300"
                        }`}
                      >
                        {lastEval.evaluation.passed ? "SATISFACTORY PASS" : "FAILED GATE"}
                      </span>
                    </div>
                    {lastEval.evaluation.component_scores.map((cs) => (
                      <div
                        key={cs.component_id}
                        className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5"
                      >
                        <div className="flex items-center justify-between font-semibold text-slate-200">
                          <span>
                            {cs.title} {cs.is_trap ? "(TRAP)" : ""}
                          </span>
                          <span>{cs.score}/5</span>
                        </div>
                        <p className="mt-1 text-slate-400">{cs.rationale}</p>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
