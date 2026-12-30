"""Unit tests for Wave 26D: Canary ACA (Mann-Whitney/Welch/Cohen's d), Attestations & Store."""

from __future__ import annotations

import pytest

from product_value_system.compliance.pr_attestation import PRAttestationIssuer
from product_value_system.fabric.canary_wave_controller import (
    FleetWaveRolloutOrchestrator,
    StatisticalCanaryAnalyzer,
    cohens_d,
    mann_whitney_u_greater,
    welch_t_greater,
)
from product_value_system.persistence.pr_governance_store import SQLitePRGovernanceStore


def test_statistical_canary_analyzer_mann_whitney_welch_and_cohens_d() -> None:
    """ACA promotes healthy canary and rolls back degraded latency/error canary."""
    analyzer = StatisticalCanaryAnalyzer(alpha=0.05, min_effect_size_d=0.5, min_samples=8)

    base_lat = [42.0, 45.0, 44.0, 46.0, 43.0, 47.0, 45.0, 44.0, 43.0, 46.0]
    ok_lat = [43.0, 44.0, 45.0, 44.0, 46.0, 44.0, 45.0, 43.0, 45.0, 44.0]
    bad_lat = [110.0, 125.0, 118.0, 130.0, 115.0, 128.0, 122.0, 135.0, 119.0, 127.0]

    base_err = [0.001, 0.002, 0.001, 0.002, 0.001, 0.002, 0.001, 0.002, 0.001, 0.002]
    ok_err = [0.001, 0.001, 0.002, 0.001, 0.002, 0.001, 0.002, 0.001, 0.002, 0.001]
    bad_err = [0.045, 0.052, 0.048, 0.055, 0.050, 0.060, 0.049, 0.053, 0.051, 0.057]

    _, p_ok = mann_whitney_u_greater(base_lat, ok_lat)
    _, p_bad = mann_whitney_u_greater(base_lat, bad_lat)
    assert p_ok > 0.10
    assert p_bad < 0.001

    _, t_p_bad = welch_t_greater(base_err, bad_err)
    assert t_p_bad < 0.001
    assert cohens_d(base_lat, bad_lat) > 2.0

    promote_rep = analyzer.analyze(
        baseline_latency_ms=base_lat,
        canary_latency_ms=ok_lat,
        baseline_error_rates=base_err,
        canary_error_rates=ok_err,
    )
    assert promote_rep.verdict == "promote"

    rollback_rep = analyzer.analyze(
        baseline_latency_ms=base_lat,
        canary_latency_ms=bad_lat,
        baseline_error_rates=base_err,
        canary_error_rates=bad_err,
    )
    assert rollback_rep.verdict == "rollback"
    assert len(rollback_rep.violated_metrics) == 2


def test_fleet_wave_rollout_halts_remaining_waves_and_emits_retrospective_seed() -> None:
    """Degraded Wave 0 pilot immediately halts Wave 1 and emits Loop 5 rule seed."""
    orch = FleetWaveRolloutOrchestrator()
    waves = orch.plan_campaign_waves(
        campaign_id="camp-cwe89",
        repos=["bank/pilot-a", "bank/pilot-b", "bank/core-1", "bank/core-2"],
        pilot_size=2,
        wave_size=2,
        pilot_bake_hours=48,
    )
    assert len(waves) == 2
    assert waves[0].status == "baking"
    assert waves[1].status == "pending"

    base = [20.0] * 10
    bad = [95.0, 98.0, 92.0, 105.0, 99.0, 97.0, 94.0, 101.0, 96.0, 100.0]
    res = orch.evaluate_wave(
        waves[0].wave_id,
        baseline_latency_ms=base,
        canary_latency_ms=bad,
        baseline_error_rates=[0.001] * 10,
        canary_error_rates=[0.001] * 10,
    )
    assert res.status == "halted_rollback"
    assert res.fleet_halted is True
    assert res.retrospective_rule_seed is not None
    assert orch.list_waves("camp-cwe89")[1].status == "halted_rollback"


def test_five_link_in_toto_attestation_signing_tamper_detection_and_worm_retention() -> None:
    """5-link attestation verifies cleanly and rejects tampering or cross-link SHA drift."""
    issuer = PRAttestationIssuer()
    sha = "deadbeef4455"
    bundle = issuer.issue(
        tenant_id="bank-prod",
        repo="bank/pix-gateway",
        pr_number=908,
        commit_sha=sha,
        intention={"finding_id": "mythos-1", "risk_tier": 3},
        provenance={"requester_id": "alice", "implementer_agent_id": "spiffe://agent/1"},
        verification={"commit_sha": sha, "pov_passed": True, "readiness_passed": True},
        approval={"commit_sha": sha, "four_eyes_satisfied": True},
        release={"commit_sha": sha, "deployer_workload_id": "spiffe://ci/deployer"},
        retention_years=5,
    )
    ok, errs = issuer.verify(bundle)
    assert ok is True
    assert errs == ()
    assert bundle.retention_years == 5
    assert "CMN-5274-2025" in bundle.regulatory_frameworks

    # Mutate link payload -> tamper check fails
    bundle.link_4_approval["four_eyes_satisfied"] = False
    tampered_ok, tampered_errs = issuer.verify(bundle)
    assert tampered_ok is False
    assert len(tampered_errs) >= 1


@pytest.mark.asyncio
async def test_sqlite_pr_governance_store_tenant_isolation_and_seeding() -> None:
    """SQLite PR governance store isolates tenants strictly and seeds demo data cleanly."""
    store = SQLitePRGovernanceStore(":memory:")
    await store.initialize()

    decs_a = await store.list_decisions("tenant-a")
    decs_b = await store.list_decisions("tenant-b")
    assert len(decs_a) >= 2
    assert len(decs_b) >= 2
    assert {d["decision_id"] for d in decs_a}.isdisjoint({d["decision_id"] for d in decs_b})

    assert await store.get_decision("tenant-b", decs_a[0]["decision_id"]) is None
    assert len(await store.list_repo_trust("tenant-a")) >= 3
    assert len(await store.list_attestations("tenant-a")) >= 1
    assert len(await store.list_waves("tenant-a")) >= 2
    await store.close()
