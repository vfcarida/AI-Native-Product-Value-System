"""Unit & Hypothesis tests for Wave 26B: Asymmetric Risk, SoD 4-Roles, Trust & Tricorder."""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from product_value_system.fabric.green_lane import GreenLaneEngine
from product_value_system.fabric.review_harness import ReadOnlyReviewHarness
from product_value_system.fabric.risk_tier_engine import (
    AsymmetricRiskClassifier,
    DeterministicPRFacts,
    IncidentCalibratedRiskModel,
    ProbabilisticAISignals,
    PRRiskTier,
)
from product_value_system.fabric.sod_enforcer import (
    ApproverAttestation,
    FourRoleIdentitySet,
    SegregationOfDutiesEnforcer,
)
from product_value_system.fabric.trust_ladder import (
    TrustCalibrationMetrics,
    TrustLadderController,
    TrustMaturityMode,
)


@settings(max_examples=80, deadline=None)
@given(
    llm_risk=st.floats(min_value=-2.0, max_value=2.0, allow_nan=False, allow_infinity=False),
    blocking=st.integers(min_value=0, max_value=5),
    high=st.integers(min_value=0, max_value=5),
    entropy=st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False),
    over_eng=st.integers(min_value=0, max_value=3),
    inc_sim=st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False),
    path_choice=st.sampled_from(
        [
            "tools/internal_formatter.py",
            "src/payments/pix_transfer.py",
            "alembic/versions/099_schema.py",
            "src/catalog/search.py",
        ]
    ),
    cwe_choice=st.sampled_from(["", "CWE-89", "CWE-20", "CWE-400"]),
)
def test_asymmetric_directionality_invariant_ai_never_downgrades(
    llm_risk: float,
    blocking: int,
    high: int,
    entropy: float,
    over_eng: int,
    inc_sim: float,
    path_choice: str,
    cwe_choice: str,
) -> None:
    """Property invariant: probabilistic AI signals can NEVER reduce final_tier below floor."""
    classifier = AsymmetricRiskClassifier()
    facts = DeterministicPRFacts(
        repo="bank/core",
        pr_number=42,
        commit_sha="abcd1234",
        changed_files=(path_choice,),
        changed_lines=45,
        cwe_ids=(cwe_choice,) if cwe_choice else (),
        is_internal_tooling_only=path_choice.startswith("tools/"),
    )
    signals = ProbabilisticAISignals(
        llm_risk_score=llm_risk,
        multi_model_blocking_findings=blocking,
        multi_model_high_findings=high,
        diff_dispersion_entropy=entropy,
        over_engineering_flags=over_eng,
        historical_incident_similarity=inc_sim,
    )
    decision = classifier.classify(facts, ai_signals=signals)
    assert decision.ai_escalation_delta >= 0
    assert decision.final_tier >= decision.deterministic_floor_tier
    is_reg = (
        "payments/" in path_choice
        or "alembic/" in path_choice
        or cwe_choice in {"CWE-89", "CWE-20"}
    )
    if is_reg:
        assert decision.deterministic_floor_tier == PRRiskTier.TIER_3_CORE_REGULATED
        assert decision.final_tier == PRRiskTier.TIER_3_CORE_REGULATED
        assert decision.requires_four_eyes is True


def test_incident_calibrated_risk_model_and_tier1_to_tier3_escalation() -> None:
    """Logistic model fits historical incidents and AI signals escalate Tier 1 -> Tier 3."""
    model = IncidentCalibratedRiskModel()
    history = [
        {
            "changed_lines_norm": 0.9,
            "file_count_norm": 0.8,
            "fanout_norm": 0.9,
            "revert_rate_norm": 0.7,
            "llm_risk_score": 0.9,
            "diff_dispersion": 0.8,
            "incident_similarity": 0.9,
            "incident_or_revert": True,
        }
        for _ in range(10)
    ] + [
        {
            "changed_lines_norm": 0.05,
            "file_count_norm": 0.04,
            "fanout_norm": 0.0,
            "revert_rate_norm": 0.05,
            "llm_risk_score": 0.05,
            "diff_dispersion": 0.05,
            "incident_similarity": 0.05,
            "incident_or_revert": False,
        }
        for _ in range(10)
    ]
    fit_res = model.fit_from_history(history, epochs=120)
    assert fit_res["samples"] == 20
    assert fit_res["brier_score"] < 0.15

    classifier = AsymmetricRiskClassifier(risk_model=model)
    t1_facts = DeterministicPRFacts(
        repo="bank/internal-cli",
        pr_number=10,
        commit_sha="1111aaaa",
        changed_files=("tools/lint_helper.py",),
        changed_lines=20,
        is_internal_tooling_only=True,
    )
    clean_dec = classifier.classify(t1_facts)
    assert clean_dec.deterministic_floor_tier == PRRiskTier.TIER_1_LOW_DETERMINISTIC
    assert clean_dec.final_tier == PRRiskTier.TIER_1_LOW_DETERMINISTIC

    escalated = classifier.classify(
        t1_facts,
        ai_signals=ProbabilisticAISignals(multi_model_blocking_findings=1, llm_risk_score=0.9),
    )
    assert escalated.deterministic_floor_tier == PRRiskTier.TIER_1_LOW_DETERMINISTIC
    assert escalated.final_tier == PRRiskTier.TIER_3_CORE_REGULATED


def test_four_role_sod_enforcement_blocks_self_approval_and_requires_four_eyes() -> None:
    """Four-role SoD blocks requester/agent approval and enforces dual-human Tier 3."""
    sha = "cafebabe0011"
    bad_self = FourRoleIdentitySet(
        requester_id="alice@bank.com",
        implementer_agent_id="spiffe://pvs/agent/mythos-fixer",
        commit_sha=sha,
        verified_commit_sha=sha,
        approvers=(
            ApproverAttestation(approver_id="alice@bank.com", role="code_owner", commit_sha=sha),
            ApproverAttestation(
                approver_id="spiffe://pvs/agent/mythos-fixer",
                role="appsec",
                commit_sha=sha,
            ),
        ),
        deployer_workload_id="spiffe://ci/github-deployer",
    )
    res_bad = SegregationOfDutiesEnforcer.evaluate(
        bad_self, risk_tier=PRRiskTier.TIER_3_CORE_REGULATED
    )
    assert res_bad.compliant is False
    assert res_bad.can_deploy is False
    assert len(res_bad.violations) >= 3

    good_t3 = FourRoleIdentitySet(
        requester_id="alice@bank.com",
        implementer_agent_id="spiffe://pvs/agent/mythos-fixer",
        commit_sha=sha,
        verified_commit_sha=sha,
        approvers=(
            ApproverAttestation(approver_id="bob@bank.com", role="code_owner", commit_sha=sha),
            ApproverAttestation(approver_id="carol@bank.com", role="appsec", commit_sha=sha),
        ),
        deployer_workload_id="spiffe://ci/github-deployer",
    )
    res_good = SegregationOfDutiesEnforcer.evaluate(
        good_t3, risk_tier=PRRiskTier.TIER_3_CORE_REGULATED
    )
    assert res_good.compliant is True
    assert res_good.four_eyes_satisfied is True
    assert res_good.can_deploy is True


def test_trust_ladder_promotion_observe_only_and_circuit_breaker_demotion() -> None:
    """New repos default to Mode 0 Observe-Only, earn Mode 2/3, and demote on Sev1/silent fail."""
    t1_facts = DeterministicPRFacts(
        repo="bank/internal-tools",
        pr_number=7,
        commit_sha="aaa11122",
        changed_files=("scripts/helper.py",),
        changed_lines=18,
        is_internal_tooling_only=True,
    )
    gl_obs = GreenLaneEngine().evaluate_with_trust_ladder(
        t1_facts, trust_mode=TrustMaturityMode.MODE_0_OBSERVE_ONLY
    )
    assert gl_obs["approval_action"] == "observe_only_logged"
    assert gl_obs["auto_merge_eligible"] is False

    gl_m2 = GreenLaneEngine().evaluate_with_trust_ladder(
        t1_facts, trust_mode=TrustMaturityMode.MODE_2_GUARDED_TIER1_AUTOMERGE
    )
    assert gl_m2["approval_action"] == "auto_merge_tier1_policy"
    assert gl_m2["auto_merge_eligible"] is True

    # Promote Mode 0 -> Mode 1
    p1 = TrustLadderController.evaluate_transition(
        "bank/internal-tools",
        TrustMaturityMode.MODE_0_OBSERVE_ONLY,
        TrustCalibrationMetrics(
            days_in_current_mode=35,
            counterfactual_decisions_observed=40,
            human_agreement_rate=0.91,
            tricorder_effective_fp_rate=0.06,
            flaky_test_rate=0.002,
        ),
    )
    assert p1.action == "promote"
    assert p1.new_mode == TrustMaturityMode.MODE_1_ADVISORY

    # Circuit breaker demotes Mode 3 -> Mode 1 on blind-audit silent failure spike
    demote = TrustLadderController.evaluate_transition(
        "bank/internal-tools",
        TrustMaturityMode.MODE_3_FLEET_AUTONOMY,
        TrustCalibrationMetrics(
            days_in_current_mode=90,
            silent_failure_audit_rate=0.04,
            revert_rate_per_1k=1.2,
        ),
    )
    assert demote.action == "demote_circuit_breaker"
    assert demote.new_mode == TrustMaturityMode.MODE_1_ADVISORY


@pytest.mark.asyncio
async def test_tricorder_effective_fp_auto_disable_and_cross_family_check() -> None:
    """Rules exceeding 10% effective FP (down+ignored) auto-disable; cross-family verified."""
    harness = ReadOnlyReviewHarness(tricorder_fp_threshold=0.10, tricorder_min_samples=10)
    ok_cross, _ = harness.verify_cross_family_independence("anthropic", "openai")
    assert ok_cross is True
    bad_same, _ = harness.verify_cross_family_independence("anthropic", "anthropic")
    assert bad_same is False

    # 8 up + 1 down + 1 ignored = 20% effective FP (> 10%)
    for i in range(8):
        harness.record_feedback(
            finding_id=f"f-{i}", rule_id="general.bare-except", vote="up", reviewer_id="eng"
        )
    harness.record_feedback(
        finding_id="f-8", rule_id="general.bare-except", vote="down", reviewer_id="eng"
    )
    harness.record_feedback(
        finding_id="f-9", rule_id="general.bare-except", vote="ignored", reviewer_id="eng"
    )
    summary = harness.feedback_summary()
    assert "general.bare-except" in summary["tricorder_auto_disabled_rules"]

    # Auto-disabled rule should not emit comments on subsequent review
    report = await harness.review_pr(
        repo="bank/svc",
        pr_number=5,
        commit_sha="1234abcd",
        file_patches={"src/app.py": "@@ -1,1 +1,2 @@\n+try:\n+    pass\n+except:\n+    pass\n"},
    )
    assert all(f.rule_id != "general.bare-except" for f in report.findings)
