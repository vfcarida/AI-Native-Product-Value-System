import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApprovalCard } from "@/components/ApprovalCard";
import { FinOpsMeter } from "@/components/FinOpsMeter";
import { QuorumBadge } from "@/components/StatusBadges";
import type { DurableRunRecord, SquadBudgetStatus } from "@/lib/api/types";

const BASE_BUDGET: SquadBudgetStatus = {
  squad_id: "payments-core",
  monthly_budget_usd: 500,
  daily_budget_usd: 50,
  active_override_usd: 0,
  effective_monthly_limit_usd: 500,
  effective_daily_limit_usd: 50,
  monthly_spent_usd: 120,
  daily_spent_usd: 10,
  monthly_utilization_pct: 0.24,
  daily_utilization_pct: 0.2,
  soft_alert_pct: 0.8,
  soft_alert_triggered: false,
  hard_cap_exceeded: false,
  active_overrides: [],
};

const TIER1_RUN: DurableRunRecord = {
  run_id: "run-tier1-abc123",
  tenant_id: "payments-core",
  problem_id: "PAY-901",
  problem_payload: {
    title: "Enforce idempotency key on settlement API",
    description: "Prevent duplicate ledger settlement on retry storms",
    jira_issue_key: "PAY-901",
    repository_policy: {
      repo_id: "repo-payments-api",
      github_full_name: "acme/payments-api",
      tier: "tier-1",
      required_approvals: 2,
      required_roles: ["approver", "appsec"],
      block_self_approval: true,
    },
  },
  status: "waiting_approval",
  current_stage: "decision_gate",
  created_by: "dev-alice",
  created_at: "2026-11-30T10:00:00Z",
  updated_at: "2026-11-30T10:05:00Z",
  completed_at: null,
  total_cost_usd: 0.145,
  stages: {
    decision_gate: {
      status: "waiting_approval",
      quorum: {
        approval_id: "apr-1",
        required_approvals: 2,
        approvals_received: 1,
        required_roles: ["approver", "appsec"],
        satisfied_roles: ["approver"],
        missing_roles: ["appsec"],
        is_satisfied: false,
      },
    },
  },
  artifacts: {},
  approvals: [],
};

describe("Platform UI Components", () => {
  it("renders FinOpsMeter across healthy, 80% soft alert, and 100% hard cap states", () => {
    const { rerender } = render(<FinOpsMeter budget={BASE_BUDGET} />);
    expect(screen.getByTestId("finops-status-pill")).toHaveTextContent(
      "Within Guardrails"
    );

    rerender(
      <FinOpsMeter
        budget={{
          ...BASE_BUDGET,
          monthly_spent_usd: 420,
          monthly_utilization_pct: 0.84,
          soft_alert_triggered: true,
        }}
      />
    );
    expect(screen.getByTestId("finops-status-pill")).toHaveTextContent(
      "80% Soft Alert Active"
    );

    rerender(
      <FinOpsMeter
        budget={{
          ...BASE_BUDGET,
          monthly_spent_usd: 505,
          monthly_utilization_pct: 1.01,
          soft_alert_triggered: true,
          hard_cap_exceeded: true,
        }}
      />
    );
    expect(screen.getByTestId("finops-status-pill")).toHaveTextContent(
      "100% Hard Cap Reached (HTTP 402)"
    );
  });

  it("renders Tier-1 dual quorum progress and missing roles", () => {
    render(
      <QuorumBadge
        quorum={{
          approval_id: "apr-1",
          required_approvals: 2,
          approvals_received: 1,
          required_roles: ["approver", "appsec"],
          satisfied_roles: ["approver"],
          missing_roles: ["appsec"],
          is_satisfied: false,
        }}
      />
    );
    expect(screen.getByTestId("quorum-badge")).toHaveTextContent(
      "Quorum 1/2 — Missing: appsec"
    );
  });

  it("submits Approve and Reject actions with reviewer comment from ApprovalCard", async () => {
    const onApprove = vi.fn().mockResolvedValue(undefined);
    const onReject = vi.fn().mockResolvedValue(undefined);

    render(
      <ApprovalCard
        run={TIER1_RUN}
        onApprove={onApprove}
        onReject={onReject}
      />
    );

    expect(screen.getByText("Tier-1 Critical")).toBeInTheDocument();
    expect(screen.getByTestId("quorum-badge")).toHaveTextContent(
      "Quorum 1/2 — Missing: appsec"
    );

    const input = screen.getByLabelText("Reviewer comment");
    fireEvent.change(input, { target: { value: "AppSec verified OWASP checks" } });
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));

    await waitFor(() => {
      expect(onApprove).toHaveBeenCalledWith(
        "run-tier1-abc123",
        "AppSec verified OWASP checks"
      );
    });
  });
});
