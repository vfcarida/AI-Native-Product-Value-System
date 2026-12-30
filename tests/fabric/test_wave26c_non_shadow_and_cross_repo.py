"""Unit tests for Wave 26C: Cross-Repo Coordination Graph, Non-Shadow Stack & LST Blueprint."""

from __future__ import annotations

from pathlib import Path

import pytest

from product_value_system.context_graph.engine import EngineeringContextGraph
from product_value_system.context_graph.models import EdgeType
from product_value_system.fabric.blueprint import AutonomousBuildBlueprint, BlueprintNodeKind
from product_value_system.fabric.non_shadow_verifier import (
    FlakyTestQuarantineTracker,
    JiTTestCandidate,
    NonShadowVerificationStack,
    OfflineDiffSample,
)
from product_value_system.fabric.risk_tier_engine import PRRiskTier


@pytest.mark.asyncio
async def test_cross_repo_coordination_graph_proven_vs_inferred_and_fanout() -> None:
    """Cross-repo graph separates proven vs inferred links and detects high fan-out libs."""
    graph = EngineeringContextGraph()
    for i in range(5):
        await graph.record_cross_repo_link(
            tenant_id="bank",
            source_repo=f"bank/consumer-svc-{i}",
            target_entity="bank/shared-auth-sdk",
            edge_type=EdgeType.SHARED_LIB_DEPENDENCY,
            provenance_confidence="proven",
            codeowner=f"owner-{i}@bank.com",
        )
    await graph.record_cross_repo_link(
        tenant_id="bank",
        source_repo="bank/legacy-report",
        target_entity="bank/shared-auth-sdk",
        edge_type=EdgeType.CONSUMES_API,
        provenance_confidence="inferred",
    )

    blast = await graph.compute_cross_repo_blast_radius(
        "bank/shared-auth-sdk", tenant_id="bank", high_fanout_threshold=5
    )
    assert blast.shared_lib_fanout == 5
    assert blast.is_high_fanout_shared_lib is True
    assert len(blast.proven_dependents) == 5
    assert blast.inferred_dependents == ("bank/legacy-report",)
    assert len(blast.required_codeowners) == 5
    await graph.close()


def test_non_shadow_verification_stack_all_seven_layers() -> None:
    """Non-shadow stack catches diff drift, unmasked CPF, JiTTest regressions & flaky spikes."""
    flaky = FlakyTestQuarantineTracker(warn_threshold=0.005, block_autonomy_threshold=0.01)
    for i in range(98):
        flaky.record_execution(f"t-{i}", passed_first_try=True, passed_on_retry=True)
    flaky.record_execution("t-flaky-1", passed_first_try=False, passed_on_retry=True)
    flaky.record_execution("t-flaky-2", passed_first_try=False, passed_on_retry=True)
    assert flaky.status()["blocks_autonomy"] is True
    assert "t-flaky-1" in flaky.status()["quarantined_tests"]

    stack = NonShadowVerificationStack(flaky_tracker=flaky)
    bad = stack.evaluate_all(
        risk_tier=PRRiskTier.TIER_3_CORE_REGULATED,
        diff_samples=[
            OfflineDiffSample(
                fixture_id="fx-1",
                pre_patch_output={"status": 200, "amount": 100},
                post_patch_output={"status": 200, "amount": 99},
            )
        ],
        baseline_coverage_pct=15.0,
        characterization_tests_added=0,
        jittest_candidates=[
            JiTTestCandidate(
                test_id="jit-01",
                passes_on_parent=True,
                fails_on_diff=True,
                assessor_precision_score=0.92,
            )
        ],
        pbt_invariants_passed=["round_trip", "never_crash"],
        pbt_cases_executed=50,
        pact_can_i_deploy=False,
        pact_broken_consumers=["bank/pix-ledger"],
        replay_payloads=['{"cpf": "123.456.789-00", "amount": 50}'],
        replay_passed=True,
    )
    assert bad.passed is False
    assert set(bad.blocking_layers) == {
        "offline_differential_oracle",
        "legacy_characterization",
        "mutation_jittest",
        "security_property_based_testing",
        "consumer_driven_contracts_pact",
        "sanitized_record_and_replay",
        "flaky_test_hygiene",
    }

    clean_flaky = FlakyTestQuarantineTracker()
    for i in range(200):
        clean_flaky.record_execution(f"ok-{i}", passed_first_try=True, passed_on_retry=True)
    clean_stack = NonShadowVerificationStack(flaky_tracker=clean_flaky)
    good = clean_stack.evaluate_all(
        risk_tier=PRRiskTier.TIER_3_CORE_REGULATED,
        diff_samples=[
            OfflineDiffSample(
                fixture_id="fx-1",
                pre_patch_output={"status": 200, "amount": 100},
                post_patch_output={"status": 200, "amount": 100},
            )
        ],
        baseline_coverage_pct=25.0,
        characterization_tests_added=12,
        jittest_candidates=[
            JiTTestCandidate(
                test_id="jit-ok",
                passes_on_parent=True,
                fails_on_diff=False,
                assessor_precision_score=0.9,
            )
        ],
        pbt_invariants_passed=["round_trip", "never_crash", "idempotency", "output_safety"],
        pbt_cases_executed=128,
        pact_can_i_deploy=True,
        pact_verified_consumers=["bank/pix-ledger", "bank/fraud-api"],
        replay_payloads=['{"customer_token": "tok_a82f91", "amount": 50}'],
        replay_passed=True,
    )
    assert good.passed is True
    assert good.blocking_layers == ()


@pytest.mark.asyncio
async def test_blueprint_prefers_deterministic_lst_recipe_over_llm(tmp_path: Path) -> None:
    """Hybrid Blueprint applies deterministic LST transform first without invoking LLM edits."""
    llm_called = False

    async def _lst_recipe(task: str, paths: object) -> dict[str, str]:
        return {"src/service.py": "# upgraded deterministically via OpenRewrite/GritQL\n"}

    async def _llm_patch(plan: str, ctx: dict[str, object]) -> dict[str, str]:
        nonlocal llm_called
        llm_called = True
        return {"src/service.py": "# llm\n"}

    bp = AutonomousBuildBlueprint(
        lst_transform_executor=_lst_recipe,
        patch_executor=_llm_patch,
        max_ci_rounds=2,
    )
    res = await bp.execute(
        run_id="run-lst-1",
        repo_root=tmp_path,
        task_description="Upgrade deprecated crypto digest API",
        target_paths=["src/service.py"],
        auto_fix=False,
    )
    assert res.succeeded is True
    assert llm_called is False
    edit_step = next(s for s in res.steps if s.name == "apply_edits")
    assert edit_step.kind == BlueprintNodeKind.DETERMINISTIC
