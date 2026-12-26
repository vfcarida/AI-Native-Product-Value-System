"use client";

import React from "react";
import { FileCode2, FlaskConical, MessageSquareMore } from "lucide-react";
import type {
  SpecDrivenEvalResponse,
  SpecGitSyncResponse,
  SpecInterviewResponse,
} from "@/lib/api/types";

interface SpecInterviewAndEvalPanelsProps {
  interviewLoading: boolean;
  interviewRes: SpecInterviewResponse | null;
  interviewAnswers: Record<string, string>;
  setInterviewAnswers: React.Dispatch<React.SetStateAction<Record<string, string>>>;
  onStartInterview: () => Promise<void>;
  onApplyInterview: () => Promise<void>;
  syncingGit: boolean;
  onSyncSpecGit: () => Promise<void>;
  evalFiles: string;
  setEvalFiles: (value: string) => void;
  evalSummary: string;
  setEvalSummary: (value: string) => void;
  evalLoading: boolean;
  onRunSpecEval: (e: React.FormEvent) => Promise<void>;
  specEvalRes: SpecDrivenEvalResponse | null;
  gitSyncRes: SpecGitSyncResponse | null;
}

export function SpecInterviewAndEvalPanels({
  interviewLoading,
  interviewRes,
  interviewAnswers,
  setInterviewAnswers,
  onStartInterview,
  onApplyInterview,
  syncingGit,
  onSyncSpecGit,
  evalFiles,
  setEvalFiles,
  evalSummary,
  setEvalSummary,
  evalLoading,
  onRunSpecEval,
  specEvalRes,
  gitSyncRes,
}: SpecInterviewAndEvalPanelsProps) {
  return (
    <div className="grid gap-5 lg:grid-cols-2">
      {/* Clarifying Interview Gate */}
      <section data-testid="spec-interview-panel" className="pvs-card p-5 space-y-3 text-xs">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-white flex items-center gap-2">
            <MessageSquareMore className="h-4 w-4 text-sky-400" aria-hidden="true" />
            Spec Interview Gate
          </h2>
          <button
            type="button"
            data-testid="start-spec-interview-btn"
            disabled={interviewLoading}
            onClick={() => void onStartInterview()}
            className="rounded-lg bg-sky-600 px-3 py-1.5 font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
          >
            {interviewLoading ? "Analisando..." : "Entrevista Clarificadora"}
          </button>
        </div>
        <p className="text-slate-400">
          Fecha ambiguidades de falha, SLO, multi-tenancy e estados de UX antes da
          decomposição em tarefas autônomas.
        </p>
        {interviewRes && (
          <div className="space-y-3 pt-1">
            <div className="font-mono text-[11px] text-sky-300">
              Status: {interviewRes.readiness} · {interviewRes.question_count} lacuna(s)
              detectada(s)
            </div>
            {interviewRes.questions.map((q) => (
              <div
                key={q.question_id}
                className="rounded-lg border border-slate-800 bg-slate-900/70 p-3 space-y-1.5"
              >
                <div className="font-semibold text-slate-100">{q.question}</div>
                <div className="text-[11px] text-slate-400">{q.why_it_matters}</div>
                <textarea
                  rows={2}
                  className="pvs-input w-full px-2.5 py-1.5 text-[11px]"
                  value={interviewAnswers[q.question_id] ?? ""}
                  onChange={(e) =>
                    setInterviewAnswers((prev) => ({
                      ...prev,
                      [q.question_id]: e.target.value,
                    }))
                  }
                />
              </div>
            ))}
            {interviewRes.questions.length > 0 && (
              <button
                type="button"
                data-testid="apply-spec-interview-btn"
                disabled={interviewLoading}
                onClick={() => void onApplyInterview()}
                className="rounded-lg bg-emerald-600 px-3 py-1.5 font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
              >
                Aplicar Respostas na Spec
              </button>
            )}
          </div>
        )}
      </section>

      {/* spec-driven-eval + Spec-Anchored Git Sync */}
      <section data-testid="spec-driven-eval-panel" className="pvs-card p-5 space-y-3 text-xs">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-white flex items-center gap-2">
            <FlaskConical className="h-4 w-4 text-emerald-400" aria-hidden="true" />
            spec-driven-eval &amp; Git Sync
          </h2>
          <button
            type="button"
            data-testid="sync-spec-git-btn"
            disabled={syncingGit}
            onClick={() => void onSyncSpecGit()}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1.5 font-medium text-slate-200 hover:bg-slate-800 disabled:opacity-50"
          >
            <FileCode2 className="h-3.5 w-3.5" aria-hidden="true" />
            {syncingGit ? "Syncing..." : "Preview Git Spec"}
          </button>
        </div>
        <form onSubmit={(e) => void onRunSpecEval(e)} className="space-y-2">
          <input
            aria-label="Changed files for spec eval"
            className="pvs-input w-full px-2.5 py-1.5 font-mono text-[11px]"
            value={evalFiles}
            onChange={(e) => setEvalFiles(e.target.value)}
            placeholder="Arquivos alterados no PR (CSV)..."
          />
          <textarea
            rows={2}
            className="pvs-input w-full px-2.5 py-1.5 text-[11px]"
            value={evalSummary}
            onChange={(e) => setEvalSummary(e.target.value)}
            placeholder="Resumo da implementação ou trecho de diff (vazio usa auto-check dos critérios)..."
          />
          <button
            type="submit"
            data-testid="run-spec-driven-eval-btn"
            disabled={evalLoading}
            className="rounded-lg bg-emerald-600 px-3 py-1.5 font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
          >
            {evalLoading ? "Avaliando PR..." : "Avaliar PR contra Spec"}
          </button>
        </form>

        {specEvalRes && (
          <div
            data-testid="spec-driven-eval-results"
            className="rounded-lg border border-emerald-500/35 bg-slate-950/70 p-3 space-y-2"
          >
            <div className="flex items-center justify-between">
              <span className="font-mono font-bold text-emerald-300">
                Compliance: {specEvalRes.spec_compliance_score}/100
              </span>
              <span className="rounded bg-indigo-500/20 px-2 py-0.5 font-mono uppercase text-[10px] text-indigo-200">
                {specEvalRes.recommendation}
              </span>
            </div>
            <div className="space-y-1">
              {specEvalRes.criteria_results.map((cr) => (
                <div
                  key={cr.criterion_index}
                  className="flex items-center justify-between gap-2 text-[11px]"
                >
                  <span className="text-slate-300 truncate">
                    AC-{cr.criterion_index}: {cr.criterion}
                  </span>
                  <span
                    className={`font-mono uppercase shrink-0 ${
                      cr.status === "pass"
                        ? "text-emerald-300"
                        : cr.status === "partial"
                        ? "text-amber-300"
                        : "text-rose-300"
                    }`}
                  >
                    {cr.status}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}

        {gitSyncRes && (
          <div
            data-testid="spec-git-sync-preview"
            className="rounded-lg border border-slate-800 bg-slate-950 p-3 space-y-1.5"
          >
            <div className="font-mono text-[11px] text-sky-300">
              {gitSyncRes.file_path} · drift: {gitSyncRes.drift_status}
            </div>
            <pre className="max-h-36 overflow-auto font-mono text-[10px] text-slate-300 whitespace-pre-wrap">
              {gitSyncRes.markdown_preview}
            </pre>
          </div>
        )}
      </section>
    </div>
  );
}
