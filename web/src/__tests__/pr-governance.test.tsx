import React from "react";
import { describe, expect, it, vi } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { PRDecisionDossierTab } from "@/components/pr-governance/PRDecisionDossierTab";
import { PRGovernanceFunnelTab } from "@/components/pr-governance/PRGovernanceFunnelTab";
import { OutcomeKPIsTab } from "@/components/pr-governance/OutcomeKPIsTab";
import type { PRGovernanceDecisionRecord } from "@/lib/api/types";

const SAMPLE_DECISION: PRGovernanceDecisionRecord = {
  decision_id: "prdec_t3_pix",
  repo: "bank/pix-gateway",
  pr_number: 908,
  commit_sha: "f00dbabe9081",
  title: "fix(pix): parameterize settlement query (CWE-89)",
  requester_id: "appsec-lead@bank.com",
  implementer_agent_id: "spiffe://pvs/agent/mythos-02",
  deployer_workload_id: "spiffe://ci/argocd-prod-deployer",
  trust_mode: 1,
  trust_mode_label: "MODE_1_ADVISORY",
  approval_action: "human_four_eyes_mandatory",
  approval_status: "awaiting_four_eyes",
  classification: {
    deterministic_floor_tier: 3,
    deterministic_floor_label: "TIER_3_CORE_REGULATED",
    ai_escalation_delta: 0,
    final_tier: 3,
    final_tier_label: "TIER_3_CORE_REGULATED",
    incident_probability: 0.61,
    requires_four_eyes: true,
    deterministic_reasons: ["Mandatory Tier-3 regulated path touched: src/pix/query.py"],
    probabilistic_escalations: [],
    top_risk_drivers: [],
  },
  pov: { passed: true, gates_passed: { pov_reproduced_pre_patch: true } },
  readiness: { ready: true, passed_checks: ["build", "unit_tests"], missing_checks: [], blocking_reasons: [] },
  non_shadow: { passed: true, blocking_layers: [] },
  approvers: [],
  sod: { compliant: false, four_eyes_satisfied: false, violations: ["Four-Eyes required"] },
  attestation_id: null,
};

describe("Wave 26E PR Governance Console Components", () => {
  it("renders asymmetric tier-3 dossier and triggers independent 4-role SoD sign-off", async () => {
    const onApprove = vi.fn(async () => {});
    const onInspect = vi.fn();
    render(
      <PRDecisionDossierTab
        decisions={[SAMPLE_DECISION]}
        onApprove={onApprove}
        onInspectAttestation={onInspect}
      />
    );

    expect(screen.getByText(/TIER 3 · TIER_3_CORE_REGULATED/)).toBeInTheDocument();
    expect(screen.getByText(/4-Role Cryptographic SoD/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Record Independent Approval/i }));
    await waitFor(() => {
      expect(onApprove).toHaveBeenCalledTimes(1);
    });
    expect(onApprove).toHaveBeenCalledWith(
      "prdec_t3_pix",
      expect.objectContaining({ commit_sha: "f00dbabe9081", role: "appsec" })
    );
  });

  it("renders all 6 executive outcome KPIs replacing vanity PR metrics", () => {
    render(
      <OutcomeKPIsTab
        kpis={{
          noise_reduction_pct: 82.5,
          active_runtime_shields: 2,
          median_time_to_contain_minutes: 9,
          pov_validated_rate_tier23_pct: 100,
          mean_revert_rate_per_1k_prs: 1.4,
          mean_flaky_test_rate: 0.0018,
          tricorder_effective_fp_rate: 0.055,
          blind_audit_accuracy_pct: 99.1,
          total_prs_evaluated: 12,
          awaiting_human_review: 2,
        }}
      />
    );

    expect(screen.getByText("82.5% cut")).toBeInTheDocument();
    expect(screen.getByText("1.40 / 1k")).toBeInTheDocument();
    expect(screen.getByText("99.1%")).toBeInTheDocument();
  });

  it("exports GitOps runtime shield manifest in PRGovernanceFunnelTab (Wave 27B)", async () => {
    const onExport = vi.fn(async () => ({
      shield_id: "shld_pix01",
      format: "tetragon" as const,
      content_type: "application/yaml",
      filename: "pvs-pix-gateway-shld-pix01.tetragon.yaml",
      stage: "enforce",
      enforce_active: true,
      content: "apiVersion: cilium.io/v1alpha1\nkind: TracingPolicy\n",
      sha256: "a".repeat(64),
    }));
    render(
      <PRGovernanceFunnelTab
        findings={[]}
        shields={[
          {
            shield_id: "shld_pix01",
            finding_id: "mythos-pix-01",
            repo: "bank/pix-gateway",
            service_name: "pix-gateway",
            technology: "ebpf_tetragon",
            stage: "enforce",
            rule_spec: { block_syscall: "execve" },
            detected_at: "2026-12-30T10:00:00Z",
            contained_at: "2026-12-30T10:09:00Z",
            time_to_contain_minutes: 9,
            signature_hmac: "sig",
            key_fingerprint: "fp01",
          },
        ]}
        noiseReductionPct={85.0}
        onRunSampleTriage={vi.fn(async () => {})}
        onPromoteShield={vi.fn(async () => {})}
        onExportShieldManifest={onExport}
      />
    );

    fireEvent.click(screen.getByTestId("export-shield-manifest-btn"));
    await waitFor(() => {
      expect(onExport).toHaveBeenCalledWith("shld_pix01", "tetragon");
    });
    expect(screen.getByTestId("shield-manifest-preview")).toHaveTextContent("TracingPolicy");
  });
});
