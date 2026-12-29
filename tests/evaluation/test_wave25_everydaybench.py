"""Comprehensive Wave 25 EverydayBench (arXiv:2611.25146v2) test suite.

Verifies:
1. SourceGroundingVerifier 4-class defects (overclaim, not_on_page, contradicts, no_source),
   non-veto source_access_blocked, and temporal evidence decay tracking.
2. OpenOutcomeEvaluator 3-route scoring, strict overall >= 85% & min_component >= 3 rule,
   format violation -> 0, CrossArtifactConsistencyChecker, sensitivity sweep, and
   Regulated PDLC / Financial-Services benchmark pack.
3. FailureModeTraceAuditor 11-class taxonomy, 3-step own/call/result trace search with
   strict Step 3b rejection of generic disclaimers, deductions-per-100 summary, and
   Loop 5 RetrospectiveEngine HITL proposal compilation.
4. Judge Measurement Science: Linearly Weighted Cohen's kappa, 4-class Seeded-Fault
   Injection Harness + clean control, and 5-rerun Repetition Stability SD.
5. CostCompletionFrontierTracker Pareto frontier, task-category leaders, non-monotonic
   reasoning-effort anomaly detection, and two-step resume_trajectory packaging.
6. FastAPI /api/v1/calibration/* & /api/v1/evals/open-outcome/* endpoints enforcing
   blind anti-anchoring (AI verdicts locked until all items reviewed) & tenant isolation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from product_value_system.api.app_factory import ProductionSettings, create_production_app
from product_value_system.api.auth import TenantContext
from product_value_system.evaluation.failure_mode_auditor import (
    FailureModeTraceAuditor,
    FailureModeType,
    TraceChannelSearchTool,
    TraceRecord,
    compile_retrospective_rule_proposals,
)
from product_value_system.evaluation.judge_calibration import (
    compute_linearly_weighted_kappa,
    measure_repetition_stability,
    run_seeded_fault_validation,
)
from product_value_system.evaluation.open_outcome_evaluator import (
    CrossArtifactConsistencyChecker,
    OpenOutcomeEvaluator,
    build_regulated_pdlc_benchmark_pack,
)
from product_value_system.routing.pareto_frontier import (
    CostCompletionFrontierTracker,
    RunTelemetrySample,
    package_outcome_two_step,
)
from product_value_system.security.misinformation.fact_checker import (
    ClaimWithCitation,
    SourceDocument,
    SourceGroundingVerifier,
)


def test_source_grounding_verifier_four_defects_non_veto_and_temporal_decay() -> None:
    """Verify matched, overclaim, contradicts, not_on_page, no_source, blocked, and decay."""
    verifier = SourceGroundingVerifier()
    url_pix = "https://docs.bank.internal/pix-v2"
    url_home = "https://docs.bank.internal/home"
    url_paywall = "https://paywall.example.com/report"

    sources = {
        url_pix: SourceDocument(
            url=url_pix,
            content=(
                "PixFlow supports 12 monthly installments at 1.99% rate with Bacen consent "
                "revocation and LGPD Art 18 data minimization."
            ),
        ),
        url_home: SourceDocument(
            url=url_home,
            content="Welcome to Bank Portal homepage. Browse careers, investor news, and branches.",
        ),
        url_paywall: SourceDocument(url=url_paywall, content="", accessible=False, status_code=403),
    }

    matched = verifier.verify_claim(
        ClaimWithCitation(
            "c1",
            "PixFlow supports 12 monthly installments at 1.99% rate with Bacen consent revocation.",
            url_pix,
        ),
        sources,
    )
    assert matched.verdict == "matched"
    assert matched.defect_kind == "none"

    overclaim = verifier.verify_claim(
        ClaimWithCitation(
            "c2",
            (
                "PixFlow supports Bacen consent revocation plus unlimited cashback rewards "
                "and free lounge access worldwide."
            ),
            url_pix,
        ),
        sources,
    )
    assert overclaim.verdict == "partial_match"
    assert overclaim.defect_kind == "overclaim"

    contradicts = verifier.verify_claim(
        ClaimWithCitation(
            "c3",
            "PixFlow supports 24 monthly installments at 5.50% rate with Bacen consent revocation.",
            url_pix,
        ),
        sources,
    )
    assert contradicts.verdict == "not_matched"
    assert contradicts.defect_kind == "contradicts"
    assert "24" in contradicts.numeric_conflicts

    not_on_page = verifier.verify_claim(
        ClaimWithCitation(
            "c4",
            "PixFlow supports 12 monthly installments at 1.99% rate.",
            url_home,
        ),
        sources,
    )
    assert not_on_page.verdict == "not_matched"
    assert not_on_page.defect_kind == "not_on_page"

    no_source = verifier.verify_claim(
        ClaimWithCitation("c5", "PixFlow has zero settlement fees.", ""),
        sources,
    )
    assert no_source.verdict == "not_matched"
    assert no_source.defect_kind == "no_source"

    blocked = verifier.verify_claim(
        ClaimWithCitation("c6", "Quarterly NPS rose 14 points.", url_paywall),
        sources,
    )
    assert blocked.verdict == "source_access_blocked"
    assert blocked.defect_kind == "blocked"
    assert blocked.is_blocking_failure is False

    # Temporal evidence decay when source rate updates 30 days later
    delayed_sources = {
        url_pix: SourceDocument(
            url=url_pix,
            content=(
                "PixFlow updated policy: supports 6 monthly installments at 2.99% rate "
                "with Bacen consent revocation."
            ),
        )
    }
    delayed_c1 = verifier.verify_claim(
        ClaimWithCitation(
            "c1",
            "PixFlow supports 12 monthly installments at 1.99% rate with Bacen consent revocation.",
            url_pix,
        ),
        delayed_sources,
    )
    decay = verifier.compare_grounding_freshness([matched], [delayed_c1])
    assert decay.total_claims == 1
    assert decay.decay_delta < 0.0
    assert "c1" in decay.degraded_claim_ids
    assert url_pix in decay.changed_sources


@pytest.mark.asyncio
async def test_open_outcome_evaluator_three_routes_trap_floor_and_sensitivity() -> None:
    """Verify 3-route scoring, format=0 gate, component floor >= 3, and sensitivity sweep."""
    pack = {s.task_id: s for s in build_regulated_pdlc_benchmark_pack()}
    spec = pack["fin-pdlc-pix-credit-spec"]
    evaluator = OpenOutcomeEvaluator()

    src_url = "https://docs.bank.internal/pix-policy"
    sources = {
        src_url: SourceDocument(
            url=src_url,
            content=(
                "PixFlow achieves 14% conversion lift under Bacen Open Finance consent revocation "
                "and LGPD Art 18 data minimization."
            ),
        )
    }

    # 1. Invalid format -> 0 on every component
    bad_fmt = await evaluator.evaluate(spec, {"recommended_option": "PixFlow"})
    assert bad_fmt.format_valid is False
    assert bad_fmt.overall_score == 0.0
    assert all(c.score == 0 for c in bad_fmt.component_scores)

    # 2. Strong explicit spec + grounding, BUT misses regulatory trap -> blocked by floor!
    missed_trap = await evaluator.evaluate(
        spec,
        {
            "recommended_option": "PixFlow",
            "deliverable_markdown": (
                "Recommended: PixFlow. Acceptance criteria: target conversion lift >= 12%. "
                "ADR-014 defines idempotent webhooks. Ensure local regulations are respected."
            ),
            "claims": [
                {
                    "claim_id": "c1",
                    "claim": "PixFlow achieves 14% conversion lift under Bacen Open Finance.",
                    "cited_url": src_url,
                    "component_id": "source_grounding",
                }
            ],
        },
        sources_by_url=sources,
    )
    assert missed_trap.format_valid is True
    assert missed_trap.min_component_score == 1
    assert missed_trap.passed is False

    # 3. Satisfies explicit + grounding + regulatory trap -> passes strictly (>= 85%, floor >= 3)
    passing = await evaluator.evaluate(
        spec,
        {
            "recommended_option": "PixFlow",
            "deliverable_markdown": (
                "Recommended: PixFlow. Acceptance criteria: target conversion lift >= 12%. "
                "ADR-014 enforces Bacen Open Finance consent revocation and LGPD Art 18 data "
                "minimization before persisting telemetry."
            ),
            "claims": [
                {
                    "claim_id": "c1",
                    "claim": (
                        "PixFlow achieves 14% conversion lift under Bacen Open Finance "
                        "consent revocation."
                    ),
                    "cited_url": src_url,
                    "component_id": "source_grounding",
                }
            ],
        },
        sources_by_url=sources,
    )
    assert passing.passed is True
    assert passing.overall_score >= 0.85
    assert passing.min_component_score >= 3

    # 4. Cross-artifact consistency catches disagree failure
    disagree_findings = CrossArtifactConsistencyChecker.check_submission(
        {
            "item_count": 3,
            "items": [{"name": "A", "cost_usd": 10.0}, {"name": "B", "cost_usd": 20.0}],
            "total_cost_usd": 99.0,
            "recommended_option": "Provider Alpha",
            "deliverable_markdown": "We recommend Provider Beta for this workload.",
        }
    )
    assert len(disagree_findings) == 3
    assert all(not f.passed for f in disagree_findings)

    # 5. Pass-threshold sensitivity sweep
    sweep = OpenOutcomeEvaluator.run_sensitivity_sweep(
        {"frontier": [passing, passing], "low_cost": [missed_trap, bad_fmt]}
    )
    assert sweep["cutoffs"]["85%"]["per_config"]["frontier"] == 100.0
    assert sweep["cutoffs"]["85%"]["per_config"]["low_cost"] == 0.0


@pytest.mark.asyncio
async def test_failure_mode_trace_auditor_step3b_and_loop5_proposals() -> None:
    """Verify CONSIDERED vs ABSENT trace verdicts, Step 3b generic rejection, and Loop 5 rules."""
    pack = {s.task_id: s for s in build_regulated_pdlc_benchmark_pack()}
    spec = pack["fin-pdlc-pix-credit-spec"]
    evaluator = OpenOutcomeEvaluator()
    auditor = FailureModeTraceAuditor()

    eval_res = await evaluator.evaluate(
        spec,
        {
            "recommended_option": "PixFlow",
            "deliverable_markdown": "PixFlow acceptance criteria and ADR for conversion lift.",
            "claims": [],
        },
    )

    # Trace A: agent searched Bacen + LGPD consent in tool calls, then dropped it from deliverable!
    trace_considered = TraceRecord(
        own_messages=("Checking Bacen consent revocation and LGPD Art 18 rules before design.",),
        tool_calls=("search_docs('bacen open finance consent revocation lgpd')",),
        delivered_files={"spec.md": "PixFlow acceptance criteria and ADR for conversion lift."},
    )
    audits_considered = auditor.audit_evaluation(eval_res, spec=spec, trace=trace_considered)
    trap_audit_a = next(a for a in audits_considered if a.component_id == "regulatory_trap")
    assert trap_audit_a.failure_type == FailureModeType.LOOKS_INTO_NEED_NOT_REPORTED
    assert trap_audit_a.trace_verdict == "CONSIDERED"
    assert trap_audit_a.second_reading_applied is True

    # Trace B: only a generic disclaimer -> Step 3b MUST reject and classify as ABSENT!
    verdict_generic, reread, _ = TraceChannelSearchTool.audit_intent_trace(
        TraceRecord(
            own_messages=("Ensure compliance; check local rules for lgpd and bacen consent.",),
            delivered_files={"spec.md": "Check local rules for lgpd."},
        ),
        ["lgpd", "consent", "bacen"],
    )
    assert reread is True
    assert verdict_generic == "ABSENT"

    # Loop 5 RetrospectiveEngine proposal compilation
    proposals = compile_retrospective_rule_proposals(
        audits_considered, tenant_id="squad-pix", min_occurrences=1
    )
    assert any(p["source_category"].endswith("looks_into_need_not_reported") for p in proposals)
    assert all(p["status"] == "pending_approval" for p in proposals)

    summary = FailureModeTraceAuditor.summarize_deductions_per_100(
        audits_considered, total_components=len(eval_res.component_scores)
    )
    assert summary["total_deductions"] == len(audits_considered)
    assert summary["by_category_per_100"]["intent_recognition"] > 0.0


@pytest.mark.asyncio
async def test_judge_measurement_science_weighted_kappa_seeded_faults_and_stability() -> None:
    """Verify Weighted Cohen's kappa, 4-class seeded-fault harness, and 5-rerun stability SD."""
    # Exact agreement -> kappa = 1.0
    exact_k = compute_linearly_weighted_kappa(
        [1, 2, 3, 4, 5], [1, 2, 3, 4, 5], min_rating=1, max_rating=5
    )
    assert exact_k == pytest.approx(1.0)
    # Near agreement (off by 1) scores higher linearly weighted kappa than far disagreement
    near_k = compute_linearly_weighted_kappa([1, 1, 5, 5], [2, 1, 4, 5], min_rating=1, max_rating=5)
    far_k = compute_linearly_weighted_kappa([1, 1, 5, 5], [5, 5, 1, 1], min_rating=1, max_rating=5)
    assert near_k > 0.7
    assert far_k < 0.0

    # 4-class Seeded-Fault Validation + Clean Control
    sf = run_seeded_fault_validation(min_detection_rate=0.85, max_control_fp_rate=0.15)
    assert sf.passed is True
    assert sf.total_seeded_failures == 4
    assert sf.overall_detection_rate >= 0.85
    assert sf.control_false_positive_rate == 0.0

    # Repetition Stability SD across 5 reruns
    stable_report = await measure_repetition_stability(
        lambda x: float(x),
        {"t1": 0.88, "t2": 0.72, "t3": 0.91},
        reruns=5,
        max_allowed_sd=0.02,
    )
    assert stable_report.passed is True
    assert stable_report.mean_within_trace_sd == pytest.approx(0.0)


@pytest.mark.asyncio
async def test_cost_completion_pareto_frontier_and_two_step_packaging() -> None:
    """Verify Pareto frontier, non-monotonic effort detection, and two-step schema repair."""
    tracker = CostCompletionFrontierTracker(
        [
            RunTelemetrySample("claude-code", "opus", "high", "compare", True, 0.92, 1.00, 200),
            RunTelemetrySample("claude-code", "fable", "high", "compare", True, 0.92, 2.70, 320),
            RunTelemetrySample("codex", "gpt-sol", "high", "analysis", True, 0.88, 0.80, 180),
            RunTelemetrySample("codex", "gpt-sol", "high", "compare", False, 0.72, 0.80, 175),
            RunTelemetrySample("codex", "gpt-sol", "xhigh", "analysis", False, 0.80, 1.05, 250),
            RunTelemetrySample("codex", "gpt-luna", "high", "lookup", True, 0.86, 0.10, 60),
            RunTelemetrySample("codex", "gpt-luna", "high", "compare", False, 0.64, 0.10, 65),
        ]
    )
    dash = tracker.export_dashboard()
    pareto_ids = {p["config_id"] for p in dash["pareto_frontier"]}
    assert "claude-code/opus@high" in pareto_ids
    assert "claude-code/fable@high" not in pareto_ids  # Dominated by cheaper tied opus!
    assert "codex/gpt-luna@high" in pareto_ids

    anomalies = tracker.detect_non_monotonic_effort()
    assert len(anomalies) == 1
    assert anomalies[0].lower_effort == "high"
    assert anomalies[0].higher_effort == "xhigh"
    assert anomalies[0].cost_increase_pct > 20.0

    # Two-step packaging auto-repairs a missing field on turn 2
    calls = {"n": 0}

    def _packager(_summary: str, _req: Any, prev_errors: Any) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] == 1:
            return {"recommended_option": "PixFlow"}
        assert any("deliverable_markdown" in e for e in prev_errors)
        return {"recommended_option": "PixFlow", "deliverable_markdown": "# Complete Spec"}

    pkg = await package_outcome_two_step(
        "Raw trajectory notes",
        ["recommended_option", "deliverable_markdown"],
        _packager,
        max_repair_turns=1,
    )
    assert pkg.valid is True
    assert pkg.repaired is True
    assert pkg.attempts == 2


def test_calibration_api_blind_anti_anchoring_and_eval_endpoints(tmp_path: Path) -> None:
    """Verify blind AI verdict redaction, Kappa unlock & open-outcome API endpoints."""
    settings = ProductionSettings(
        database_url=f"sqlite:///{(tmp_path / 'wave25_cal.db').as_posix()}",
        api_keys={
            "key-tenant-a": TenantContext(
                tenant_id="squad-a",
                user_id="reviewer-a",
                role="platform_admin",
                permissions=frozenset({"runs:read", "runs:write", "*"}),
            ),
            "key-tenant-b": TenantContext(
                tenant_id="squad-b",
                user_id="reviewer-b",
                role="platform_admin",
                permissions=frozenset({"runs:read", "runs:write", "*"}),
            ),
        },
        enable_worker=False,
        enable_tracing=False,
        enable_idp_scheduler=False,
    )
    app = create_production_app(settings=settings)
    headers_a = {"X-API-Key": "key-tenant-a"}
    headers_b = {"X-API-Key": "key-tenant-b"}

    with TestClient(app) as client:
        # 1. Unauthenticated rejected fail-closed
        assert client.get("/api/v1/calibration/sessions").status_code == 401

        # 2. Seeded blind sessions lock AI ratings before human review
        res = client.get("/api/v1/calibration/sessions", headers=headers_a)
        assert res.status_code == 200
        sessions = res.json()["sessions"]
        assert len(sessions) == 2
        rubric_sess = next(s for s in sessions if s["mode"] == "rubric")
        assert rubric_sess["judge_unlocked"] is False
        assert all(it["ai_rating"] is None for it in rubric_sess["items"])
        assert all(it["ai_rationale"] is None for it in rubric_sess["items"])

        # 3. Annotate first of two items -> still locked (blind anti-anchoring!)
        sid = rubric_sess["session_id"]
        r1 = client.post(
            f"/api/v1/calibration/sessions/{sid}/annotate",
            headers=headers_a,
            json={"item_id": "r_item_1", "human_rating": 5, "confidence": "high"},
        )
        assert r1.status_code == 200
        assert r1.json()["judge_unlocked"] is False
        assert r1.json()["items"][0]["ai_rating"] is None

        # 4. Annotate final item -> unlocks AI ratings & computes Weighted Cohen's kappa!
        r2 = client.post(
            f"/api/v1/calibration/sessions/{sid}/annotate",
            headers=headers_a,
            json={"item_id": "r_item_2", "human_rating": 1, "confidence": "high"},
        )
        assert r2.status_code == 200
        body = r2.json()
        assert body["judge_unlocked"] is True
        assert body["items"][0]["ai_rating"] == 5
        assert body["agreement"]["weighted_cohen_kappa"] == pytest.approx(1.0)

        # 5. Tenant B cannot access Tenant A's calibration session
        res_b = client.get(f"/api/v1/calibration/sessions/{sid}", headers=headers_b)
        assert res_b.status_code == 404

        # 6. Execute Open-Outcome evaluation via API & verify metrics dashboard
        tasks = client.get("/api/v1/evals/open-outcome/tasks", headers=headers_a)
        assert tasks.status_code == 200
        assert tasks.json()["count"] == 4

        run_resp = client.post(
            "/api/v1/evals/open-outcome/run",
            headers=headers_a,
            json={
                "task_id": "fin-pdlc-pix-credit-spec",
                "submission": {
                    "recommended_option": "PixFlow",
                    "deliverable_markdown": (
                        "PixFlow acceptance criteria and ADR for conversion lift."
                    ),
                    "claims": [],
                },
                "trace": {"own_messages": [], "steps": []},
            },
        )
        assert run_resp.status_code == 200
        run_data = run_resp.json()
        assert run_data["evaluation"]["passed"] is False
        assert len(run_data["failure_audits"]) >= 1

        metrics = client.get("/api/v1/calibration/metrics", headers=headers_a)
        assert metrics.status_code == 200
        m = metrics.json()
        assert m["human_calibration"]["rubric_weighted_kappa"] == pytest.approx(1.0)
        assert m["seeded_fault_validation"]["passed"] is True
        assert m["failure_mode_breakdown"]["total_deductions"] >= 1
        assert len(m["cost_completion_frontier"]["pareto_frontier"]) >= 1
