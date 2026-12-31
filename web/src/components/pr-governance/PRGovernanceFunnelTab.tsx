"use client";

import React, { useState } from "react";
import { Shield, ShieldAlert, Filter, CheckCircle2, Clock, FileCode2 } from "lucide-react";
import type {
  PRGovernanceFindingRecord,
  RenderedShieldManifestRecord,
  RuntimeShieldRecord,
} from "@/lib/api/types";

interface Props {
  findings: PRGovernanceFindingRecord[];
  shields: RuntimeShieldRecord[];
  noiseReductionPct: number;
  onRunSampleTriage: () => Promise<void>;
  onPromoteShield: (shieldId: string) => Promise<void>;
  onExportShieldManifest?: (
    shieldId: string,
    format: "tetragon" | "falco" | "envoy" | "wafv2"
  ) => Promise<RenderedShieldManifestRecord>;
}

const DISPOSITION_STYLE: Record<string, string> = {
  tier0_deferred: "bg-slate-800 text-slate-300 border-slate-700",
  dedicated_unanalyzed_queue: "bg-amber-500/15 text-amber-300 border-amber-500/40",
  throttled_queued: "bg-indigo-500/15 text-indigo-300 border-indigo-500/40",
  admitted_for_pov: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
};

export function PRGovernanceFunnelTab({
  findings,
  shields,
  noiseReductionPct,
  onRunSampleTriage,
  onPromoteShield,
  onExportShieldManifest,
}: Props) {
  const [busy, setBusy] = useState(false);
  const [manifestFmt, setManifestFmt] = useState<"tetragon" | "falco" | "envoy" | "wafv2">(
    "tetragon"
  );
  const [manifestPreview, setManifestPreview] =
    useState<RenderedShieldManifestRecord | null>(null);

  async function handleExportManifest(shieldId: string) {
    if (!onExportShieldManifest) return;
    const rendered = await onExportShieldManifest(shieldId, manifestFmt);
    setManifestPreview(rendered);
  }

  const tier0Count = findings.filter((f) => f.disposition === "tier0_deferred").length;
  const unanalyzedCount = findings.filter(
    (f) => f.disposition === "dedicated_unanalyzed_queue"
  ).length;
  const admittedCount = findings.filter((f) => f.disposition === "admitted_for_pov").length;

  async function handleTriageClick() {
    setBusy(true);
    try {
      await onRunSampleTriage();
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="pvs-card p-4">
          <div className="text-xs text-slate-400">Gate 1 Noise Cut (Tier 0)</div>
          <div className="mt-1 text-2xl font-bold text-emerald-400">
            {noiseReductionPct.toFixed(1)}%
          </div>
          <div className="mt-1 text-xs text-slate-400">
            {tier0Count} deferred without opening a PR
          </div>
        </div>
        <div className="pvs-card p-4">
          <div className="text-xs text-slate-400">Unanalyzed Safeguard (COBOL/Dyn)</div>
          <div className="mt-1 text-2xl font-bold text-amber-300">{unanalyzedCount}</div>
          <div className="mt-1 text-xs text-slate-400">
            Never auto-deferred; dedicated queue
          </div>
        </div>
        <div className="pvs-card p-4">
          <div className="text-xs text-slate-400">Admitted to Gate 2 PoV</div>
          <div className="mt-1 text-2xl font-bold text-sky-300">{admittedCount}</div>
          <div className="mt-1 text-xs text-slate-400">
            Throttled to team review capacity
          </div>
        </div>
        <div className="pvs-card p-4">
          <div className="text-xs text-slate-400">Active Runtime Shields</div>
          <div className="mt-1 text-2xl font-bold text-violet-300">
            {shields.filter((s) => s.stage === "enforce").length} / {shields.length}
          </div>
          <div className="mt-1 text-xs text-slate-400">
            eBPF / WAF buying safe patch window
          </div>
        </div>
      </div>

      <section className="pvs-card p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-white flex items-center gap-2">
              <Shield className="h-4 w-4 text-violet-400" aria-hidden="true" />
              Parallel Runtime Containment Shields (eBPF Tetragon / Falco / WAF)
            </h2>
            <p className="text-xs text-slate-400">
              Decouples MTTD + Time-to-Contain (minutes) from safe code verification. Signed
              with HMAC-SHA256.
            </p>
          </div>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {shields.map((sh) => (
            <div
              key={sh.shield_id}
              className="rounded-lg border border-slate-800 bg-slate-900/60 p-4 space-y-2"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-sm font-semibold text-white">{sh.service_name}</span>
                <span
                  className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                    sh.stage === "enforce"
                      ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                      : "border-amber-500/40 bg-amber-500/15 text-amber-300"
                  }`}
                >
                  {sh.stage}
                </span>
              </div>
              <div className="text-xs text-slate-400">
                Tech: <code className="text-slate-200">{sh.technology}</code> · Finding:{" "}
                <code className="text-slate-200">{sh.finding_id}</code>
              </div>
              <div className="flex items-center justify-between text-xs text-slate-400">
                <span className="inline-flex items-center gap-1">
                  <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                  TTC:{" "}
                  {sh.time_to_contain_minutes !== null
                    ? `${sh.time_to_contain_minutes} min`
                    : "staging"}
                </span>
                <span className="font-mono text-[10px] text-slate-500">
                  sig:{sh.key_fingerprint}
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-2 pt-1">
                {sh.stage === "log_and_pass" && (
                  <button
                    type="button"
                    onClick={() => void onPromoteShield(sh.shield_id)}
                    className="inline-flex items-center gap-1.5 rounded-md bg-violet-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-violet-500"
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                    Promote to Enforce
                  </button>
                )}
                {onExportShieldManifest && (
                  <>
                    <select
                      aria-label={`Manifest format for ${sh.service_name}`}
                      value={manifestFmt}
                      onChange={(e) =>
                        setManifestFmt(
                          e.target.value as "tetragon" | "falco" | "envoy" | "wafv2"
                        )
                      }
                      className="rounded-md border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-200"
                    >
                      <option value="tetragon">Tetragon CRD</option>
                      <option value="falco">Falco YAML</option>
                      <option value="envoy">Envoy/Istio</option>
                      <option value="wafv2">AWS WAFv2</option>
                    </select>
                    <button
                      type="button"
                      data-testid="export-shield-manifest-btn"
                      onClick={() => void handleExportManifest(sh.shield_id)}
                      className="inline-flex items-center gap-1 rounded-md border border-sky-500/40 bg-sky-500/15 px-2.5 py-1.5 text-xs font-medium text-sky-200 hover:bg-sky-500/25"
                    >
                      <FileCode2 className="h-3.5 w-3.5" aria-hidden="true" />
                      Export GitOps Manifest
                    </button>
                  </>
                )}
              </div>
            </div>
          ))}
        </div>
        {manifestPreview && (
          <div
            data-testid="shield-manifest-preview"
            className="rounded-lg border border-sky-500/40 bg-slate-950 p-4 space-y-2"
          >
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <span className="font-mono font-semibold text-sky-300">
                {manifestPreview.filename} ({manifestPreview.format})
              </span>
              <span className="font-mono text-[11px] text-slate-400">
                sha256:{manifestPreview.sha256.slice(0, 16)} · stage:{manifestPreview.stage}
              </span>
            </div>
            <pre className="max-h-60 overflow-auto rounded bg-slate-900 p-3 text-[11px] text-emerald-200">
              {manifestPreview.content}
            </pre>
          </div>
        )}
      </section>

      <section className="pvs-card p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-white flex items-center gap-2">
              <Filter className="h-4 w-4 text-sky-400" aria-hidden="true" />
              Gate 1 Pre-PR Reachability Triage Funnel
            </h2>
            <p className="text-xs text-slate-400">
              SBOM + static call graph + runtime eBPF + EPSS/KEV filter before creating any Git PR.
            </p>
          </div>
          <button
            type="button"
            disabled={busy}
            onClick={() => void handleTriageClick()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3 py-2 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-50"
          >
            <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" />
            {busy ? "Triaging..." : "Simulate Mythos Batch Triage"}
          </button>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-slate-800 text-slate-400">
                <th className="py-2 pr-3">Finding / CVE</th>
                <th className="py-2 pr-3">Repository</th>
                <th className="py-2 pr-3">Reachability</th>
                <th className="py-2 pr-3">EPSS / KEV</th>
                <th className="py-2 pr-3">Disposition</th>
                <th className="py-2">Rationale</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {findings.map((f) => (
                <tr key={f.finding_id} className="text-slate-200">
                  <td className="py-2.5 pr-3 font-mono text-[11px]">
                    {f.finding_id}
                    {f.cve_id ? <div className="text-slate-400">{f.cve_id}</div> : null}
                  </td>
                  <td className="py-2.5 pr-3">{f.repo}</td>
                  <td className="py-2.5 pr-3 font-mono">{f.reachability_state}</td>
                  <td className="py-2.5 pr-3">
                    {(f.epss_score * 100).toFixed(1)}%{" "}
                    {f.in_cisa_kev && (
                      <span className="ml-1 rounded bg-rose-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-rose-300">
                        KEV
                      </span>
                    )}
                  </td>
                  <td className="py-2.5 pr-3">
                    <span
                      className={`inline-block rounded-full border px-2 py-0.5 text-[11px] ${
                        DISPOSITION_STYLE[f.disposition] ??
                        "bg-slate-800 text-slate-300 border-slate-700"
                      }`}
                    >
                      {f.disposition}
                    </span>
                  </td>
                  <td className="py-2.5 text-slate-400 max-w-md">{f.reasons[0] ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
