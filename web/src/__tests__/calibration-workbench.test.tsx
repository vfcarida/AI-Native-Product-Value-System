import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { BlindReviewWorkbench } from "@/components/calibration/BlindReviewWorkbench";
import { MeasurementScienceDashboard } from "@/components/calibration/MeasurementScienceDashboard";
import type {
  CalibrationSessionRecord,
  MeasurementScienceMetricsResponse,
} from "@/lib/api/types";

const LOCKED_SESSION: CalibrationSessionRecord = {
  session_id: "cal_test_1",
  tenant_id: "squad-a",
  title: "Regulated PDLC Claim Grounding Validation",
  mode: "grounding",
  status: "open",
  total_items: 2,
  reviewed_items: 0,
  judge_unlocked: false,
  agreement: null,
  created_at: "2026-12-29T00:00:00Z",
  updated_at: "2026-12-29T00:00:00Z",
  items: [
    {
      item_id: "g_1",
      task_id: "fin-pdlc-pix-credit-spec",
      claim: "PixFlow supports 12 monthly installments at 1.99% rate.",
      cited_url: "https://docs.bank.internal/pix",
      source_excerpt: "PixFlow supports 12 monthly installments at 1.99% interest rate.",
      ai_rating: null,
      ai_label: null,
      ai_rationale: null,
      human_annotation: null,
    },
    {
      item_id: "g_2",
      task_id: "fin-vendor-llm-compare",
      claim: "Vendor Alpha guarantees 99.99% SLA and 40% rebate.",
      cited_url: "https://docs.vendor.example/sla",
      source_excerpt: "Vendor Alpha provides 99.9% standard uptime SLA.",
      ai_rating: null,
      ai_label: null,
      ai_rationale: null,
      human_annotation: null,
    },
  ],
};

const SAMPLE_METRICS: MeasurementScienceMetricsResponse = {
  tenant_id: "squad-a",
  human_calibration: {
    grounding_weighted_kappa: 0.71,
    grounding_samples: 30,
    rubric_weighted_kappa: 0.64,
    rubric_samples: 24,
  },
  seeded_fault_validation: {
    total_seeded_failures: 4,
    detected_seeded_failures: 4,
    overall_detection_rate: 1.0,
    control_total: 1,
    control_false_positives: 0,
    control_false_positive_rate: 0.0,
    per_class: {
      value_perturbation: { total: 1, flagged: 1, rate: 1.0 },
      control_unmodified: { total: 1, flagged: 0, rate: 0.0 },
    },
    passed: true,
  },
  failure_mode_breakdown: {
    total_components: 10,
    total_deductions: 3,
    deductions_per_100_components: 30.0,
    share_that_are_score_4: 0.67,
    by_category_per_100: { intent_recognition: 10.0, research: 20.0, delivery: 0.0 },
    by_failure_type_per_100: { claim_says_more_than_page: 20.0, looks_into_need_not_reported: 10.0 },
    raw_counts: { claim_says_more_than_page: 2, looks_into_need_not_reported: 1 },
  },
  cost_completion_frontier: {
    total_samples: 4,
    points: [
      {
        config_id: "claude-code/claude-opus-4@high",
        harness: "claude-code",
        model: "claude-opus-4",
        effort: "high",
        runs: 2,
        strict_pass_rate: 1.0,
        strict_pass_pct: 100.0,
        mean_score: 0.91,
        mean_cost_usd: 1.4,
        mean_runtime_seconds: 210,
        format_failure_rate: 0.0,
        is_pareto_optimal: true,
        by_category_pass_rate: { build: 1.0 },
      },
    ],
    pareto_frontier: [],
    category_leaders: {},
    effort_anomalies: [
      {
        harness: "codex",
        model: "gpt-5-reasoning",
        lower_effort: "high",
        higher_effort: "xhigh",
        lower_pass_rate: 1.0,
        higher_pass_rate: 0.0,
        cost_increase_pct: 23.1,
      },
    ],
  },
  loop5_rule_proposals: [
    {
      title: "Enforce Strict Grounding Boundary (Zero Overclaiming)",
      target_file: "AGENTS.md",
      source_category: "everydaybench:claim_says_more_than_page",
      occurrences: 2,
      rationale: "Detected 2 recurring overclaim deductions.",
      rule_content: "1. Never extrapolate beyond cited page.",
      status: "pending_approval",
    },
  ],
};

describe("EverydayBench Blind Calibration Workbench & Measurement Science UI", () => {
  it("keeps AI judge verdicts locked in blind mode and submits human grounding rating", async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    render(
      <BlindReviewWorkbench
        session={LOCKED_SESSION}
        submitting={false}
        onSubmitAnnotation={onSubmit}
      />
    );

    expect(screen.getByTestId("ai-verdict-locked")).toBeInTheDocument();
    expect(screen.queryByTestId("ai-verdict-reveal-card")).not.toBeInTheDocument();

    fireEvent.click(screen.getByTestId("grounding-opt-2"));
    fireEvent.click(screen.getByTestId("save-blind-annotation-btn"));

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledWith(
        expect.objectContaining({
          session_id: "cal_test_1",
          item_id: "g_1",
          human_rating: 2,
          confidence: "high",
        })
      );
    });
  });

  it("renders Weighted Kappa, Seeded-Fault detection, 11-Class breakdown & effort anomaly alert", () => {
    const onExport = vi.fn();
    render(<MeasurementScienceDashboard metrics={SAMPLE_METRICS} onExportJson={onExport} />);

    expect(screen.getByText("0.710")).toBeInTheDocument();
    expect(screen.getByText("0.640")).toBeInTheDocument();
    expect(screen.getByTestId("effort-anomaly-banner")).toBeInTheDocument();
    expect(screen.getByText(/Enforce Strict Grounding Boundary/i)).toBeInTheDocument();
    expect(screen.getByText("Pareto Optimal")).toBeInTheDocument();
  });
});
