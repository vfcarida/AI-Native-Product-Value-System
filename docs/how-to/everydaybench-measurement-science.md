# How-To: Run EverydayBench Measurement Science & Blind Judge Calibration

This task-oriented guide explains how to evaluate open-ended agent deliverables, audit execution
traces across 11 failure-mode classes, validate LLM judges with seeded faults and linearly
weighted Cohen's κ, track the Cost × Completion Pareto frontier, and operate the anti-anchoring
**Blind Human Calibration Workbench** (`/calibration`) introduced in Wave 25 (inspired by Stanford
STAIR Lab's *EverydayBench*, `arXiv:2611.25146`).

---

## 1. Evaluate Open-Ended Deliverables with Three-Route Rubrics

`OpenOutcomeEvaluator` (`src/product_value_system/evaluation/open_outcome_evaluator.py`) grades
multi-artifact outputs across three explicit evaluation routes:

1. **Deterministic Schema & Format Verification**: Any structural or format contract violation
   forces an immediate `0.0` score (preventing prose-rich but broken deliverables from passing).
2. **Explicit, Implicit, and `trap` Criteria**: Every `OpenOutcomeSpec` pairs explicit user
   requirements with implicit operational constraints and adversarial `trap` checks (for example,
   rejecting unmasked PII, non-ZDR regions, or unsafe production merges).
3. **1 / 3 / 5 Anchor Rubrics & Cross-Artifact Consistency**: `CrossArtifactConsistencyChecker`
   verifies numerical and claim consistency across produced artifacts. A submission passes the
   strict completion gate **only** when `overall_score >= 0.85` **and** `min_component_score >= 3`.

### Run the Regulated PDLC Benchmark Pack Programmatically

```python
import asyncio
from product_value_system.evaluation.open_outcome_evaluator import (
    OpenOutcomeEvaluator,
    build_regulated_pdlc_benchmark_pack,
)

async def main() -> None:
    pack = build_regulated_pdlc_benchmark_pack()
    evaluator = OpenOutcomeEvaluator()
    spec = pack[0]
    result = await evaluator.evaluate(
        spec,
        submission={"summary": "Compliant architecture proposal", "citations": []},
    )
    print(result.overall_score, result.completed, result.min_component_score)

asyncio.run(main())
```

Use `evaluator.run_sensitivity_sweep(...)` to test rubric weight stability via pure-stdlib
Spearman rank correlation before promoting a benchmark pack to CI.

---

## 2. Enforce Anti-Overclaim Source Grounding & Evidence Decay Checks

`SourceGroundingVerifier` (`src/product_value_system/security/misinformation/fact_checker.py`)
verifies every cited claim against retrieved `SourceDocument` snapshots and classifies each claim
into an explicit ordinal grounding state:

- `matched`: Cited source directly supports the claim scope and numbers.
- `partial_match` (`overclaim`): Claim exaggerates scope, certainty, or coverage beyond the cited
  passage.
- `not_matched`: `contradicts`, `not_on_page`, or `no_source`.
- `source_access_blocked`: Handled explicitly as **non-veto** (never silently counted as a
  hallucination when paywalls or network blocks prevent retrieval).

Measure temporal link/evidence drift across re-evaluations using `compare_grounding_freshness()`.

---

## 3. Audit Execution Traces Across 11 Failure-Mode Classes

`FailureModeTraceAuditor` (`src/product_value_system/evaluation/failure_mode_auditor.py`) inspects
agent trajectories (`TraceRecord`) using `TraceChannelSearchTool` (Step 3a channel lookup + strict
Step 3b re-reading that rejects generic disclaimers) and classifies root causes into four evidence
provenance states (`IN_FILES`, `CONSIDERED`, `SEEN_ONLY`, `ABSENT`) across 11 canonical failure
modes (`FailureModeType`).

Aggregate deductions per 100 runs with `summarize_deductions_per_100()` and compile human-reviewed
Loop 5 improvement proposals with `compile_retrospective_rule_proposals()`.

---

## 4. Validate Judges with Weighted κ, Seeded Faults & Repetition Stability

Before trusting any automated judge in CI or production governance (`src/product_value_system/evaluation/judge_calibration.py`):

1. **Ordinal Human-vs-AI Agreement**: Compute linearly weighted Cohen's κ (Cohen 1968) via
   `compute_linearly_weighted_kappa(human_scores, judge_scores)` so ordinal near-misses are
   distinguished from severe inversions.
2. **Seeded-Fault CI Gate**: Inject 4 deterministic fault classes plus an unmodified control via
   `run_seeded_fault_validation()` to confirm the judge reliably penalizes injected defects without
   false-failing clean baselines.
3. **Repetition Stability**: Run `measure_repetition_stability()` across repeated evaluations of
   the same trace to bound within-trace standard deviation (SD).

---

## 5. Track the Cost × Completion Pareto Frontier & Two-Step Packaging

Use `CostCompletionFrontierTracker` (`src/product_value_system/routing/pareto_frontier.py`) to
compare `(model, harness, reasoning_effort)` configurations:

- Identify Pareto-optimal operating points per task category (`recommend_for_category()`).
- Detect **non-monotonic reasoning effort anomalies** (`detect_non_monotonic_effort()`) where
  spending more reasoning tokens degrades completion quality or triggers over-thinking traps.
- Wrap final deliverable emission in `package_outcome_two_step()` so schema violations trigger a
  targeted repair turn without discarding earlier research steps.

---

## 6. Operate the Anti-Anchoring Blind Calibration Workbench (`/calibration`)

All 8 Measurement Science & Calibration endpoints are mounted under `/api/v1/calibration/*` and
`/api/v1/evals/open-outcome/*` and backed by 4 PostgreSQL 16 `FORCE ROW LEVEL SECURITY` tables
(Alembic migration `018`).

### Create a Blind Calibration Session via API

```bash
curl -X POST "https://pvs.corp.internal/api/v1/calibration/sessions" \
  -H "Authorization: Bearer ${PVS_API_TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{
    "title": "Weekly Regulated PDLC & PR Governance Calibration",
    "domain": "pr_governance",
    "scale_max": 5,
    "items": [
      {
        "item_id": "trace-001",
        "prompt": "Verify Tier-2 remediation patch and PoV evidence",
        "artifact_summary": "Patch closes CWE-89 with 3/3 PoV checks green",
        "ai_score": 5,
        "ai_rationale": "All deterministic invariants satisfied"
      }
    ]
  }'
```

### Anti-Anchoring Guarantee

- On `GET /api/v1/calibration/sessions/{session_id}`, `CalibrationStore` strips `ai_score` and
  `ai_rationale` **server-side** for every item that the current reviewer has not yet annotated.
- Reviewers grade each item in `/calibration` using keyboard shortcuts (`1–3` or `1–5`) against
  visible `1 / 3 / 5` rubric anchors and `TRAP` badges.
- Only **after** the human annotation is persisted does the API unlock the AI verdict and update
  the live **Weighted κ** agreement dashboard.
- Least-privilege RBAC ensures `viewer` identities can inspect aggregate Measurement Science
  metrics (`GET`) while receiving fail-closed `HTTP 403` on session creation or annotation writes.

See [ADR-0011](../adr/ADR-0011-three-route-open-outcome-eval-and-blind-calibration.md) for full
architectural rationale and trade-offs.
