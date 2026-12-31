---
status: accepted
date: 2026-12-31
decision-makers:
  - "@platform-architecture"
  - "@evaluation-science"
  - "@model-risk-management"
---

# ADR-0011: Three-Route Open-Outcome Evaluation, Anti-Overclaim Grounding, and Server-Side Blind Calibration

**Status**: Accepted  
**Date**: 2026-12-31  
**Authors**: @platform-architecture, @evaluation-science, @model-risk-management  
**Related Requirements**: REQ-EVAL-025, REQ-MRM-003, EU-AI-ACT-ART-14  
**Related Code**: `src/product_value_system/evaluation/open_outcome_evaluator.py`, `src/product_value_system/evaluation/failure_mode_auditor.py`, `src/product_value_system/evaluation/judge_calibration.py`, `src/product_value_system/security/misinformation/fact_checker.py`, `src/product_value_system/persistence/calibration_store.py`  

## Context

Evaluating AI agents on realistic product-engineering and regulated-finance tasks cannot rely on
single-turn string matching or uncalibrated LLM-as-a-Judge scores. Research from Stanford STAIR
Lab's *EverydayBench* (`arXiv:2611.25146`) demonstrates four recurring measurement failures in
production agent evaluation:
1. High rubric averages hide fatal single-dimension failures (such as a format violation or an
   unnoticed compliance trap).
2. Citations frequently *overclaim* beyond what the underlying source supports, while paywalled or
   unreachable sources get misclassified as hallucinations.
3. Showing AI judge scores to human reviewers before annotation introduces severe anchoring bias,
   artificially inflating reported human-AI agreement.
4. Increasing model reasoning effort is not always monotonic: higher token spend can degrade
   completion rates when agents over-think or violate packaging constraints.

## Decision

1. **Three-Route Open-Outcome Evaluator (`open_outcome_evaluator.py`)**: Evaluate deliverables
   across deterministic format/schema gates (hard zero on violation), `explicit`/`implicit`/`trap`
   criteria, and `1 / 3 / 5` anchor rubrics with `CrossArtifactConsistencyChecker`. Require a
   conjunctive completion gate (`overall_score >= 0.85` AND `min_component_score >= 3`) and pure-
   stdlib Spearman rank sensitivity sweeps.
2. **Anti-Overclaim Grounding (`fact_checker.py`)**: Introduce `SourceGroundingVerifier`
   distinguishing `matched`, `partial_match` (`overclaim`), and `not_matched`, treating
   `source_access_blocked` explicitly as non-veto, and measuring temporal link decay via
   `compare_grounding_freshness()`.
3. **11-Class Failure-Mode Trace Auditor & Judge Calibration (`failure_mode_auditor.py`,
   `judge_calibration.py`)**: Standardize 11 canonical failure modes with `IN_FILES` /
   `CONSIDERED` / `SEEN_ONLY` / `ABSENT` provenance auditing, linearly weighted Cohen's κ
   (Cohen 1968), 4-class seeded-fault CI gates plus unmodified control, and repetition stability
   (within-trace SD).
4. **Server-Side Anti-Anchoring Blind Calibration Workbench (`calibration_store.py`,
   `api/routes/calibration.py`, `/calibration`)**: Persist calibration sessions across 4
   PostgreSQL 16 `FORCE ROW LEVEL SECURITY` tables (Alembic `018`), strip `ai_score` and
   `ai_rationale` **server-side** until the reviewer submits an independent score, and reveal live
   Weighted κ only post-submission.
5. **Cost × Completion Pareto Frontier & Two-Step Packaging (`pareto_frontier.py`)**: Track
   `(model, harness, reasoning_effort)` efficiency frontiers, surface non-monotonic effort
   anomalies, and isolate final schema formatting into targeted two-step packaging repair turns.

## Alternatives Considered

### 1. Client-Side CSS/UI Hiding of AI Judge Verdicts

**Pros**:
- Faster frontend implementation with a single unchanged GET payload

**Cons**:
- Exposes `ai_score` and `ai_rationale` directly in browser DevTools network payloads, allowing
  accidental leakage and failing strict Model Risk Management auditability for blind reviews

**Verdict**: Rejected — `CalibrationStore` redacts AI fields server-side prior to serialization
until the reviewer's annotation commits.

### 2. Unweighted Percent Agreement & Scalar Average Rubric Score

**Pros**:
- Minimal arithmetic with no ordinal weighting matrix

**Cons**:
- Treats a 1-vs-5 inversion identically to a 4-vs-5 near-miss, fails to correct for chance
  agreement, and allows a `5/5` prose score to mask a `1/5` regulatory trap violation

**Verdict**: Rejected — adopted linearly weighted Cohen's κ plus the conjunctive completion gate
(`overall_score >= 0.85` and `min_component_score >= 3`).

## Consequences

### Positive

- Produces statistically defensible, MRM-ready judge calibration metrics (Weighted κ, seeded-fault
  catch rates, and within-trace SD) with zero extra runtime ML dependencies (Slim ASGI Boot
  remains `HEAVY=[]`)
- Bridges directly to Wave 26/27 PR Governance via weekly stratified blind audit sampling
- Prevents silent over-spending on non-monotonic reasoning effort configurations

### Negative

- Human calibration workflows require submitting an independent score before inspecting the AI
  judge rationale, adding deliberate friction to preserve statistical independence

### Neutral

- All calibration data is tenant-isolated under PostgreSQL 16 `FORCE RLS` with full SQLite
  development parity

## Implementation Plan

1. Implement `SourceGroundingVerifier`, `OpenOutcomeEvaluator`, `FailureModeTraceAuditor`,
   `judge_calibration`, and `CostCompletionFrontierTracker`.
2. Ship Alembic migration `018` (4 `FORCE RLS` tables), `CalibrationStore`, `/api/v1/calibration/*`
   routes, and the `/calibration` blind review workbench.
3. Verify server-side anti-anchoring, live Weighted κ reveal, and least-privilege `viewer` `403`
   RBAC via pytest and real Chromium Playwright E2E (local + Dex OIDC).

## Validation

- [x] `tests/evaluation/test_wave25_everydaybench.py` validates three-route evaluation,
  anti-overclaim grounding, 11-class trace auditing, Weighted κ, seeded faults, and Pareto tracking
- [x] Playwright E2E Test `18` and `OIDC-02` confirm server-side anti-anchoring redaction,
  post-annotation Weighted κ unlock, and fail-closed `HTTP 403` for read-only viewers
- [x] PostgreSQL 16 live RLS suite verifies all 4 Wave 25 calibration tables under `FORCE RLS`

## References

- [How-To: Run EverydayBench Measurement Science & Blind Judge Calibration](../how-to/everydaybench-measurement-science.md)
- [EverydayBench: Evaluating AI Agents on Open-Ended Everyday Work (Stanford STAIR Lab, arXiv:2611.25146)](https://arxiv.org/abs/2611.25146)
- [Cohen, J. (1968). Weighted Kappa: Nominal Scale Agreement with Provision for Scaled Disagreement](https://doi.org/10.1037/h0026256)

## Metadata

```yaml
id: ADR-0011
status: accepted
date: '2026-12-31'
authors:
- platform-architecture
- evaluation-science
- model-risk-management
supersedes: []
related_requirements:
- REQ-EVAL-025
- REQ-MRM-003
- EU-AI-ACT-ART-14
related_code:
- src/product_value_system/evaluation/open_outcome_evaluator.py
- src/product_value_system/evaluation/failure_mode_auditor.py
- src/product_value_system/evaluation/judge_calibration.py
- src/product_value_system/security/misinformation/fact_checker.py
- src/product_value_system/persistence/calibration_store.py
tags:
- evaluation
- measurement-science
- calibration
- grounding
- pareto
```
