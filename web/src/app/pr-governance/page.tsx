"use client";

import React, { useCallback, useEffect, useState } from "react";
import { GitPullRequest, RefreshCw } from "lucide-react";
import { useLocale } from "@/components/LocaleProvider";
import { usePortalSession } from "@/components/PortalShell";
import { TableSkeleton } from "@/components/Skeleton";
import { OutcomeKPIsTab } from "@/components/pr-governance/OutcomeKPIsTab";
import { PRDecisionDossierTab } from "@/components/pr-governance/PRDecisionDossierTab";
import { PRGovernanceFunnelTab } from "@/components/pr-governance/PRGovernanceFunnelTab";
import { TrustLadderAndWavesTab } from "@/components/pr-governance/TrustLadderAndWavesTab";
import { pvsApi } from "@/lib/api/client";
import type { PRGovernanceOverviewResponse, RepoTrustRecord } from "@/lib/api/types";

type TabId = "funnel" | "dossiers" | "trust" | "kpis";

export default function PRGovernancePage() {
  const { t } = useLocale();
  const { sessionVersion } = usePortalSession();
  const [tab, setTab] = useState<TabId>("dossiers");
  const [data, setData] = useState<PRGovernanceOverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadOverview = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await pvsApi.getPRGovernanceOverview();
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load PR governance data");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview, sessionVersion]);

  async function handleSampleTriage() {
    await pvsApi.triagePRIntake({
      findings: [
        {
          finding_id: `mythos-batch-${Date.now().toString().slice(-4)}`,
          scanner: "mythos-preview",
          repo: "bank/payments-api",
          team: "payments",
          campaign_id: "camp-q4-cve",
          campaign_owner: "appsec-lead@bank.com",
          severity: "critical",
          cwe_id: "CWE-89",
          epss_score: 0.91,
          in_cisa_kev: true,
          internet_exposed: true,
          static_reachable: true,
          runtime_ebpf_loaded: true,
          reachability_state: "reachable",
        },
        {
          finding_id: `mythos-noise-${Date.now().toString().slice(-4)}`,
          scanner: "mythos-preview",
          repo: "bank/batch-archive",
          team: "analytics",
          campaign_id: "camp-q4-cve",
          campaign_owner: "appsec-lead@bank.com",
          severity: "high",
          epss_score: 0.02,
          in_cisa_kev: false,
          internet_exposed: false,
          static_reachable: false,
          runtime_ebpf_loaded: false,
          reachability_state: "unreachable",
        },
      ],
      auto_stage_runtime_shields: true,
    });
    await loadOverview();
  }

  async function handlePromoteShield(shieldId: string) {
    await pvsApi.transitionRuntimeShield(shieldId, { target_stage: "enforce" });
    await loadOverview();
  }

  async function handleApprovePR(
    decisionId: string,
    payload: {
      approver_id: string;
      role: "code_owner" | "appsec" | "domain_specialist";
      commit_sha: string;
      comment: string;
    }
  ) {
    await pvsApi.approvePRGovernance(decisionId, {
      ...payload,
      review_findings_acknowledged: true,
    });
    await loadOverview();
  }

  async function handleTrustTransition(
    repo: string,
    metrics: RepoTrustRecord["metrics"],
    simulateIncident: boolean
  ) {
    await pvsApi.transitionRepoTrust(repo, {
      ...metrics,
      days_in_current_mode: simulateIncident ? metrics.days_in_current_mode : Math.max(65, metrics.days_in_current_mode),
      counterfactual_decisions_observed: Math.max(40, metrics.counterfactual_decisions_observed),
      sev1_sev2_escaped_incidents: simulateIncident ? 1 : 0,
      silent_failure_audit_rate: simulateIncident ? 0.05 : metrics.silent_failure_audit_rate,
    });
    await loadOverview();
  }

  async function handleRunWaveACA(waveId: string, degraded: boolean) {
    await pvsApi.runWaveCanaryACA(waveId, {
      baseline_latency_ms: [40, 42, 41, 43, 42, 40, 44, 41],
      canary_latency_ms: degraded
        ? [125, 130, 128, 135, 140, 129, 132, 138]
        : [41, 42, 40, 43, 41, 42, 41, 40],
      baseline_error_rates: [0.001, 0.001, 0.002, 0.001, 0.002, 0.001, 0.001, 0.002],
      canary_error_rates: degraded
        ? [0.05, 0.06, 0.055, 0.058, 0.062, 0.051, 0.059, 0.054]
        : [0.001, 0.001, 0.001, 0.002, 0.001, 0.001, 0.002, 0.001],
    });
    await loadOverview();
  }

  const tabs: Array<{ id: TabId; label: string }> = [
    { id: "dossiers", label: "Gates 2–5 · PR Dossiers & 4-Role SoD" },
    { id: "funnel", label: "Gates 0–1 · Funnel & Runtime Shields" },
    { id: "trust", label: "Gate 6 · Trust Ladder & Canary Waves" },
    { id: "kpis", label: "Executive 6 Outcome KPIs" },
  ];

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1
            className="text-2xl font-bold tracking-tight text-white flex items-center gap-2.5"
            data-testid="page-heading"
          >
            <GitPullRequest className="h-6 w-6 text-emerald-400" aria-hidden="true" />
            {t("page.pr_governance.title")}
          </h1>
          <p className="text-sm text-slate-400">
            6-Gate Fail-Closed PR Remediation & Delivery Control Plane: Pre-PR Reachability Cut,
            eBPF/WAF Shielding, Asymmetric Risk Tiers 0–3, 4-Role SoD, Non-Shadow Verification &
            BACEN CMN 4.893/5.274 Attestations.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadOverview()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800"
        >
          <RefreshCw
            className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`}
            aria-hidden="true"
          />
          {t("common.refresh")}
        </button>
      </header>

      <nav className="flex flex-wrap gap-2 border-b border-slate-800 pb-3" aria-label="PR Governance Tabs">
        {tabs.map((item) => (
          <button
            key={item.id}
            type="button"
            onClick={() => setTab(item.id)}
            className={`rounded-lg px-3.5 py-2 text-xs font-medium transition ${
              tab === item.id
                ? "bg-emerald-600 text-white"
                : "bg-slate-900 text-slate-300 hover:bg-slate-800"
            }`}
          >
            {item.label}
          </button>
        ))}
      </nav>

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-rose-500/40 bg-rose-500/15 p-4 text-xs text-rose-200"
        >
          {error}
        </div>
      )}

      {loading || !data ? (
        <TableSkeleton rows={4} />
      ) : (
        <>
          {tab === "funnel" && (
            <PRGovernanceFunnelTab
              findings={data.findings}
              shields={data.runtime_shields}
              noiseReductionPct={data.kpis.noise_reduction_pct}
              onRunSampleTriage={handleSampleTriage}
              onPromoteShield={handlePromoteShield}
              onExportShieldManifest={(shieldId, fmt) =>
                pvsApi.getRuntimeShieldManifest(shieldId, fmt)
              }
            />
          )}
          {tab === "dossiers" && (
            <PRDecisionDossierTab
              decisions={data.decisions}
              onApprove={handleApprovePR}
              onInspectAttestation={(attId) => pvsApi.getPRAttestation(attId)}
            />
          )}
          {tab === "trust" && (
            <TrustLadderAndWavesTab
              trustRepos={data.trust_ladder}
              waves={data.waves}
              onEvaluateTrustTransition={handleTrustTransition}
              onRunWaveACA={handleRunWaveACA}
              onSyncBlindAudit={() => pvsApi.syncPRBlindAuditToCalibration()}
            />
          )}
          {tab === "kpis" && <OutcomeKPIsTab kpis={data.kpis} />}
        </>
      )}
    </div>
  );
}
