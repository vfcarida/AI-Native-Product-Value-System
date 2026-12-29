"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  Lock,
  ShieldAlert,
  Unlock,
} from "lucide-react";
import type { CalibrationItemRecord, CalibrationSessionRecord } from "@/lib/api/types";

interface BlindReviewWorkbenchProps {
  session: CalibrationSessionRecord;
  submitting: boolean;
  onSubmitAnnotation: (payload: {
    session_id: string;
    item_id: string;
    human_rating: number;
    confidence: "low" | "medium" | "high";
    rationale: string;
  }) => Promise<void>;
}

const GROUNDING_OPTIONS = [
  { rating: 2, keyHint: "1", label: "Matched", desc: "Excerpt establishes the factual core." },
  {
    rating: 1,
    keyHint: "2",
    label: "Partial match (Overclaim)",
    desc: "Core supported, but stated details exceed the page.",
  },
  {
    rating: 0,
    keyHint: "3",
    label: "Not matched",
    desc: "Excerpt contradicts or does not show the claim.",
  },
] as const;

export function BlindReviewWorkbench({
  session,
  submitting,
  onSubmitAnnotation,
}: BlindReviewWorkbenchProps) {
  const [selectedIndex, setSelectedIndex] = useState(0);
  const [rating, setRating] = useState<number | null>(null);
  const [confidence, setConfidence] = useState<"low" | "medium" | "high">("high");
  const [rationale, setRationale] = useState("");

  const items = session.items ?? [];
  const activeItem: CalibrationItemRecord | undefined = items[selectedIndex] ?? items[0];

  useEffect(() => {
    setSelectedIndex(0);
  }, [session.session_id]);

  useEffect(() => {
    if (!activeItem) return;
    if (activeItem.human_annotation) {
      setRating(activeItem.human_annotation.human_rating);
      setRationale(activeItem.human_annotation.rationale || "");
      const conf = activeItem.human_annotation.confidence;
      setConfidence(conf === "low" || conf === "medium" || conf === "high" ? conf : "high");
    } else {
      setRating(null);
      setRationale("");
      setConfidence("high");
    }
  }, [activeItem]);

  const handleSave = useCallback(async () => {
    if (!activeItem || rating === null || submitting) return;
    await onSubmitAnnotation({
      session_id: session.session_id,
      item_id: activeItem.item_id,
      human_rating: rating,
      confidence,
      rationale,
    });
    if (selectedIndex + 1 < items.length) {
      setSelectedIndex((prev) => prev + 1);
    }
  }, [
    activeItem,
    confidence,
    items.length,
    onSubmitAnnotation,
    rating,
    rationale,
    selectedIndex,
    session.session_id,
    submitting,
  ]);

  // EverydayBench Figure 8 & 9 keyboard ergonomics: Keys 1-3 (grounding) or 1-5 (rubric)
  useEffect(() => {
    const onKeyDown = (ev: KeyboardEvent) => {
      const target = ev.target as HTMLElement | null;
      if (target && (target.tagName === "TEXTAREA" || target.tagName === "INPUT")) return;
      if (session.mode === "grounding") {
        if (ev.key === "1") setRating(2);
        else if (ev.key === "2") setRating(1);
        else if (ev.key === "3") setRating(0);
      } else if (["1", "2", "3", "4", "5"].includes(ev.key)) {
        setRating(Number(ev.key));
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [session.mode]);

  if (!activeItem) {
    return (
      <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-6 text-sm text-slate-400">
        No items in this calibration session.
      </div>
    );
  }

  const pct =
    session.total_items > 0
      ? Math.round((session.reviewed_items / session.total_items) * 100)
      : 0;

  return (
    <div className="space-y-4" data-testid="blind-review-workbench">
      {/* Progress & Anti-Anchoring Lock Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/80 p-4">
        <div>
          <div className="flex items-center gap-2">
            <h2 className="text-base font-semibold text-slate-100">{session.title}</h2>
            <span className="rounded-full border border-indigo-500/30 bg-indigo-500/10 px-2.5 py-0.5 text-xs font-medium text-indigo-300">
              {session.mode === "grounding" ? "Grounding Claims" : "Component Rubrics"}
            </span>
          </div>
          <p className="mt-1 text-xs text-slate-400">
            Reviewed {session.reviewed_items} / {session.total_items} items ({pct}%) —{" "}
            {session.mode === "grounding"
              ? "Keyboard shortcuts: 1 Matched · 2 Partial · 3 Not matched"
              : "Keyboard shortcuts: Keys 1–5 select anchor score"}
          </p>
        </div>
        {session.judge_unlocked ? (
          <div
            data-testid="ai-verdict-unlocked"
            className="flex items-center gap-2 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-1.5 text-xs font-medium text-emerald-200"
          >
            <Unlock className="h-4 w-4" />
            <span>
              AI Judge Unlocked · Weighted κ ={" "}
              {session.agreement ? session.agreement.weighted_cohen_kappa.toFixed(3) : "—"} (
              {session.agreement
                ? `${Math.round(session.agreement.exact_agreement * 100)}% exact`
                : ""}
              )
            </span>
          </div>
        ) : (
          <div
            data-testid="ai-verdict-locked"
            className="flex items-center gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-xs font-medium text-amber-200"
          >
            <Lock className="h-4 w-4" />
            <span>Blind Mode: AI Judge verdicts stay locked until all items are reviewed</span>
          </div>
        )}
      </div>

      {/* Item Queue Strip */}
      <div className="flex flex-wrap gap-2">
        {items.map((it, idx) => {
          const done = Boolean(it.human_annotation);
          const active = idx === selectedIndex;
          return (
            <button
              key={it.item_id}
              type="button"
              onClick={() => setSelectedIndex(idx)}
              className={`flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                active
                  ? "border-indigo-400 bg-indigo-500/20 text-indigo-100"
                  : done
                    ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-200"
                    : "border-slate-700 bg-slate-900 text-slate-300 hover:border-slate-600"
              }`}
            >
              {done && <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />}
              <span>
                #{idx + 1} {it.component_title || it.task_id}
              </span>
              {it.is_trap && (
                <span className="rounded bg-rose-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-rose-300">
                  TRAP
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* Two-Column Blind Annotation Layout (EverydayBench Figs. 8 & 9) */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          {session.mode === "grounding" ? (
            <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <div className="text-xs font-semibold uppercase tracking-wide text-slate-400">
                Original Atomic Claim — {activeItem.task_id}
              </div>
              <p className="rounded-lg border border-slate-700/80 bg-slate-950 p-3 text-sm font-medium text-slate-100">
                {activeItem.claim}
              </p>
              <div className="flex items-center justify-between text-xs text-slate-400">
                <span>Cited Source Excerpt (retrieved at evaluation time)</span>
                {activeItem.cited_url && (
                  <span className="inline-flex items-center gap-1 font-mono text-indigo-300">
                    <ExternalLink className="h-3 w-3" />
                    {activeItem.cited_url}
                  </span>
                )}
              </div>
              <p className="rounded-lg border border-slate-800 bg-slate-950/70 p-3 text-xs leading-relaxed text-slate-300">
                {activeItem.source_excerpt}
              </p>
            </div>
          ) : (
            <div className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-sm font-semibold text-slate-100">
                      {activeItem.component_title}
                    </h3>
                    {activeItem.is_trap && (
                      <span className="inline-flex items-center gap-1 rounded-full border border-rose-500/40 bg-rose-500/15 px-2 py-0.5 text-[11px] font-semibold text-rose-200">
                        <AlertTriangle className="h-3 w-3" />
                        Implicit / Regulatory Trap
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-slate-400">
                    Task: {activeItem.task_id} · Rubric weight:{" "}
                    {Math.round((activeItem.weight ?? 0) * 100)}%
                  </p>
                </div>
              </div>

              {/* 1 / 3 / 5 Anchors */}
              <div className="grid grid-cols-1 gap-2 md:grid-cols-3">
                <div className="rounded-lg border border-rose-500/20 bg-rose-950/20 p-3">
                  <div className="text-[11px] font-bold text-rose-300">1 — WEAK</div>
                  <p className="mt-1 text-xs text-slate-300">{activeItem.anchor_1}</p>
                </div>
                <div className="rounded-lg border border-amber-500/20 bg-amber-950/20 p-3">
                  <div className="text-[11px] font-bold text-amber-300">3 — ADEQUATE</div>
                  <p className="mt-1 text-xs text-slate-300">{activeItem.anchor_3}</p>
                </div>
                <div className="rounded-lg border border-emerald-500/20 bg-emerald-950/20 p-3">
                  <div className="text-[11px] font-bold text-emerald-300">5 — STRONG</div>
                  <p className="mt-1 text-xs text-slate-300">{activeItem.anchor_5}</p>
                </div>
              </div>

              {/* Route 1 & 2 Evidence Findings */}
              {((activeItem.direct_findings?.length ?? 0) > 0 ||
                (activeItem.grounding_findings?.length ?? 0) > 0) && (
                <div className="space-y-1.5 rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                  <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                    Route 1 & 2 Evidence Findings Assigned to Component
                  </div>
                  {activeItem.direct_findings?.map((df) => (
                    <div key={df.criterion_id} className="text-xs text-slate-300">
                      <span
                        className={`mr-2 rounded px-1.5 py-0.5 font-mono text-[10px] ${
                          df.passed
                            ? "bg-emerald-500/20 text-emerald-300"
                            : "bg-rose-500/20 text-rose-300"
                        }`}
                      >
                        direct:{df.passed ? "pass" : "fail"}
                      </span>
                      {df.detail}
                    </div>
                  ))}
                  {activeItem.grounding_findings?.map((gf) => (
                    <div key={gf.claim_id} className="text-xs text-slate-300">
                      <span className="mr-2 rounded bg-indigo-500/20 px-1.5 py-0.5 font-mono text-[10px] text-indigo-300">
                        grounding:{gf.verdict}
                      </span>
                      defect={gf.defect_kind}
                    </div>
                  ))}
                </div>
              )}

              <div>
                <div className="text-xs font-semibold text-slate-400">
                  Agent Submitted Deliverable Excerpt
                </div>
                <p className="mt-1 rounded-lg border border-slate-800 bg-slate-950 p-3 text-xs leading-relaxed text-slate-200">
                  {activeItem.submitted_excerpt}
                </p>
              </div>
            </div>
          )}

          {/* Post-Completion AI Judge Reveal Panel */}
          {session.judge_unlocked && activeItem.ai_rating !== null && (
            <div
              data-testid="ai-verdict-reveal-card"
              className="rounded-xl border border-indigo-500/30 bg-indigo-950/20 p-4"
            >
              <div className="flex items-center justify-between text-xs font-semibold text-indigo-200">
                <span>Unlocked AI Judge Comparison</span>
                <span>
                  Human: {activeItem.human_annotation?.human_rating} vs. AI: {activeItem.ai_rating} (
                  {activeItem.ai_label})
                </span>
              </div>
              <p className="mt-1.5 text-xs text-slate-300">{activeItem.ai_rationale}</p>
            </div>
          )}
        </div>

        {/* Right Column: Blind Rating Controls */}
        <div className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/80 p-4">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-slate-100">Your Blind Annotation</h3>
            <span className="text-[11px] text-slate-400">
              {selectedIndex + 1} / {items.length}
            </span>
          </div>

          {session.mode === "grounding" ? (
            <div className="space-y-2">
              {GROUNDING_OPTIONS.map((opt) => (
                <button
                  key={opt.rating}
                  type="button"
                  data-testid={`grounding-opt-${opt.rating}`}
                  onClick={() => setRating(opt.rating)}
                  className={`w-full rounded-lg border p-3 text-left transition ${
                    rating === opt.rating
                      ? "border-indigo-400 bg-indigo-500/20 text-indigo-100"
                      : "border-slate-700 bg-slate-950/70 text-slate-300 hover:border-slate-600"
                  }`}
                >
                  <div className="flex items-center justify-between text-xs font-semibold">
                    <span>{opt.label}</span>
                    <kbd className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
                      {opt.keyHint}
                    </kbd>
                  </div>
                  <p className="mt-1 text-[11px] text-slate-400">{opt.desc}</p>
                </button>
              ))}
            </div>
          ) : (
            <div className="grid grid-cols-5 gap-1.5">
              {[1, 2, 3, 4, 5].map((scoreVal) => (
                <button
                  key={scoreVal}
                  type="button"
                  data-testid={`rubric-score-${scoreVal}`}
                  onClick={() => setRating(scoreVal)}
                  className={`rounded-lg border py-2.5 text-sm font-bold transition ${
                    rating === scoreVal
                      ? "border-indigo-400 bg-indigo-500/25 text-indigo-100"
                      : "border-slate-700 bg-slate-950 text-slate-300 hover:border-slate-500"
                  }`}
                >
                  {scoreVal}
                </button>
              ))}
            </div>
          )}

          <div>
            <label className="block text-xs font-medium text-slate-400">Reviewer Confidence</label>
            <select
              value={confidence}
              onChange={(e) => setConfidence(e.target.value as "low" | "medium" | "high")}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-200"
            >
              <option value="high">High confidence</option>
              <option value="medium">Medium confidence</option>
              <option value="low">Low confidence</option>
            </select>
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-400">
              Optional Rationale (Audit Trail)
            </label>
            <textarea
              rows={3}
              value={rationale}
              onChange={(e) => setRationale(e.target.value)}
              placeholder="Note evidence gaps, trap handling, or overclaiming details..."
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 p-2.5 text-xs text-slate-200 placeholder:text-slate-500"
            />
          </div>

          <button
            type="button"
            data-testid="save-blind-annotation-btn"
            disabled={rating === null || submitting}
            onClick={handleSave}
            className="w-full rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-40"
          >
            {submitting ? "Saving..." : "Save & Next"}
          </button>

          {!session.judge_unlocked && (
            <div className="flex items-start gap-2 rounded-lg border border-slate-800 bg-slate-950/60 p-2.5 text-[11px] text-slate-400">
              <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />
              <span>
                Anti-anchoring safeguard: AI judge scores unlock only after all {items.length}{" "}
                records in this queue are reviewed.
              </span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
