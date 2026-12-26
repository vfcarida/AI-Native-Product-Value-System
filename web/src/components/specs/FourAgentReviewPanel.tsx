"use client";

import React from "react";
import { ShieldCheck } from "lucide-react";
import type { FourAgentSpecReview } from "@/lib/api/types";
import { verdictStyle } from "./SpecHelpers";

interface FourAgentReviewPanelProps {
  review: FourAgentSpecReview;
}

export function FourAgentReviewPanel({ review }: FourAgentReviewPanelProps) {
  return (
    <section data-testid="four-agent-review-panel" className="pvs-card p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-white flex items-center gap-2">
          <ShieldCheck className="h-4 w-4 text-purple-400" aria-hidden="true" />
          Revisão Independente dos 4 Agentes
        </h2>
        <span
          className={`rounded-full border px-2.5 py-0.5 text-[11px] font-mono uppercase ${verdictStyle(
            review.overall_recommendation
          )}`}
        >
          {review.overall_recommendation}
        </span>
      </div>
      <div className="grid gap-3 md:grid-cols-2">
        {review.perspectives.map((p) => (
          <div
            key={p.agent}
            className="rounded-lg border border-slate-800 bg-slate-900/70 p-3.5 space-y-2 text-xs"
          >
            <div className="flex items-center justify-between gap-2">
              <div>
                <div className="font-semibold text-white">{p.perspective}</div>
                <div className="font-mono text-[10px] text-slate-500">{p.agent}</div>
              </div>
              <span
                className={`rounded border px-2 py-0.5 text-[10px] font-mono ${verdictStyle(
                  p.verdict
                )}`}
              >
                {p.verdict}
              </span>
            </div>
            <ul className="list-disc pl-4 space-y-1 text-slate-300">
              {p.findings.map((f, idx) => (
                <li key={idx}>{f}</li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </section>
  );
}
