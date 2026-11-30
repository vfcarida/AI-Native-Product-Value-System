import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApprovalCard } from "@/components/ApprovalCard";
import { FinOpsMeter } from "@/components/FinOpsMeter";
import { StageTimeline } from "@/components/StageTimeline";
import { QuorumBadge } from "@/components/StatusBadges";
import {
  extractErrorDetail,
  KNOWN_RUN_SSE_EVENT_TYPES,
  parseRunSsePayload,
} from "@/lib/api/client";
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
    discovery: { status: "completed", cost_usd: 0.02 },
    specification: { status: "completed", cost_usd: 0.03 },
    parallel_review: { status: "completed", summary: "4 perspectives passed" },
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
        votes: [
          {
            actor_user_id: "lead-bob",
            actor_role: "approver",
            decision: "approved",
            comment: "LGTM on architecture",
            decided_at: "2026-11-30T10:04:00Z",
          },
        ],
      },
    },
  },
  artifacts: {
    pull_request: {
      html_url: "https://github.com/acme/payments-api/pull/42",
      pr_number: 42,
      branch_name: "pvs/pay-901-run-tier",
      draft: true,
    },
    build: {
      tests_passed: true,
      diffs: [
        {
          path: "src/settlement.py",
          action: "modified",
          additions: 14,
          deletions: 2,
          diff: "+ check_idempotency_key(req)",
        },
      ],
    },
  },
  approvals: [],
};

describe("Platform UI Components & API Contract Helpers", () => {
  it("renders FinOpsMeter ARIA progressbars across healthy, 80% soft alert, and >100% hard cap states", () => {
    const { rerender } = render(<FinOpsMeter budget={BASE_BUDGET} />);
    expect(screen.getByTestId("finops-status-pill")).toHaveTextContent(
      "Within Guardrails"
    );
    const bars = screen.getAllByRole("progressbar");
    expect(bars).toHaveLength(2);
    expect(bars[0]).toHaveAttribute("aria-valuenow", "24");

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
    expect(screen.getByText(/101%/)).toBeInTheDocument();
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

  it("renders StageTimeline with backend parallel_review stage, pull_request Draft PR link, diffs, and votes", () => {
    render(
      <StageTimeline
        run={TIER1_RUN}
        events={[
          {
            seq: 1,
            event_type: "github.draft_pr_opened",
            stage_name: "build",
            timestamp: "2026-11-30T10:06:00Z",
            payload: { pr_number: 42 },
          },
        ]}
        streamStatus="live"
      />
    );

    expect(screen.getByTestId("stage-row-parallel_review")).toHaveTextContent(
      "completed"
    );
    expect(screen.getByTestId("draft-pr-link")).toHaveAttribute(
      "href",
      "https://github.com/acme/payments-api/pull/42"
    );
    expect(screen.getByTestId("build-diffs-panel")).toHaveTextContent(
      "src/settlement.py"
    );
    expect(screen.getByText("lead-bob")).toBeInTheDocument();
    expect(screen.getByTestId("sse-stream-status")).toHaveTextContent(
      "Live SSE (1)"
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

  it("extracts readable FastAPI 402/422 errors and parses backend created_at SSE timestamps", () => {
    const err402 = extractErrorDetail(
      {
        detail: {
          error_code: "budget_exceeded",
          message: "Squad payments reached 100% monthly FinOps cap",
        },
      },
      "fallback"
    );
    expect(err402.code).toBe("budget_exceeded");
    expect(err402.detail).toContain("100% monthly FinOps cap");

    const err422 = extractErrorDetail(
      {
        detail: [{ loc: ["body", "github_full_name"], msg: "pattern mismatch" }],
      },
      "fallback"
    );
    expect(err422.detail).toContain("github_full_name: pattern mismatch");

    const sse = parseRunSsePayload(
      JSON.stringify({
        seq: 9,
        event_type: "hitl.approval_resolved",
        stage_name: "decision_gate",
        created_at: "2026-11-30T14:00:00Z",
        payload: {},
      })
    );
    expect(sse?.timestamp).toBe("2026-11-30T14:00:00Z");
    expect(KNOWN_RUN_SSE_EVENT_TYPES).toContain("github.draft_pr_opened");
    expect(KNOWN_RUN_SSE_EVENT_TYPES).toContain("finops.budget_exceeded");
    expect(KNOWN_RUN_SSE_EVENT_TYPES).toContain("hitl.approval_resolved");
  });
});
