"""Unit tests for Wave 26A: Pre-PR Reachability Funnel, Runtime Shields, PoV & Readiness."""

from __future__ import annotations

from product_value_system.fabric.pov_and_readiness import (
    DEFAULT_EXPECTED_CHECKS_BY_TIER,
    CheckRunSignal,
    PoVEvidence,
    PoVVerificationContract,
    PRReadinessGate,
)
from product_value_system.fabric.remediation_funnel import (
    CampaignThrottler,
    FindingIntakeRecord,
    PrePRReachabilityFunnel,
)
from product_value_system.fabric.runtime_shield import RuntimeShieldController
from product_value_system.fabric.verification_guards import (
    AntiOverEngineeringGuard,
    ReadOnlyTestLockGuard,
    VerificationGuardSuite,
)


def test_pre_pr_funnel_noise_cut_unanalyzed_safeguard_and_throttling() -> None:
    """Gate 1 defers unreachable noise, protects unanalyzed legacy, and enforces throttling."""
    throttler = CampaignThrottler(max_open_prs_per_team=1, max_weekly_campaign_prs=5)
    funnel = PrePRReachabilityFunnel(epss_defer_threshold=0.10, throttler=throttler)

    findings = [
        FindingIntakeRecord(
            finding_id="f-unreachable-1",
            scanner="mythos-preview",
            repo="bank/ledger-api",
            team="core-ledger",
            campaign_id="camp-q4",
            campaign_owner="secops-lead",
            severity="high",
            cve_id="CVE-2026-0001",
            epss_score=0.02,
            in_cisa_kev=False,
            internet_exposed=False,
            static_reachable=False,
            runtime_ebpf_loaded=False,
            reachability_state="unreachable",
        ),
        FindingIntakeRecord(
            finding_id="f-unanalyzed-cobol",
            scanner="fortify",
            repo="bank/core-cobol",
            team="mainframe",
            campaign_id="camp-q4",
            campaign_owner="secops-lead",
            severity="critical",
            epss_score=0.01,
            internet_exposed=True,
            reachability_state="unanalyzed",
            language="cobol",
        ),
        FindingIntakeRecord(
            finding_id="f-kev-exposed",
            scanner="mythos-preview",
            repo="bank/pix-gateway",
            team="payments",
            campaign_id="camp-q4",
            campaign_owner="secops-lead",
            severity="critical",
            cwe_id="CWE-89",
            cve_id="CVE-2026-9999",
            epss_score=0.94,
            in_cisa_kev=True,
            internet_exposed=True,
            static_reachable=True,
            runtime_ebpf_loaded=True,
            reachability_state="reachable",
        ),
        FindingIntakeRecord(
            finding_id="f-reachable-throttled",
            scanner="mythos-preview",
            repo="bank/pix-settlement",
            team="payments",
            campaign_id="camp-q4",
            campaign_owner="secops-lead",
            severity="high",
            epss_score=0.65,
            static_reachable=True,
            reachability_state="reachable",
        ),
    ]

    summary = funnel.triage_batch(findings)
    by_id = {d.finding_id: d for d in summary.decisions}

    assert summary.total_findings == 4
    assert by_id["f-unreachable-1"].disposition == "tier0_deferred"
    assert not by_id["f-unreachable-1"].opens_pr_candidate
    assert "cve_enters_cisa_kev" in by_id["f-unreachable-1"].re_evaluate_triggers

    # Unanalyzed must never be silently deferred to Tier 0
    assert by_id["f-unanalyzed-cobol"].disposition == "dedicated_unanalyzed_queue"
    assert by_id["f-unanalyzed-cobol"].requires_runtime_shield is True

    # Highest-priority KEV admitted first; second payments PR throttled by team cap=1
    assert by_id["f-kev-exposed"].disposition == "admitted_for_pov"
    assert by_id["f-kev-exposed"].opens_pr_candidate is True
    assert by_id["f-kev-exposed"].requires_runtime_shield is True
    assert by_id["f-kev-exposed"].sla_hours == 24
    assert by_id["f-reachable-throttled"].disposition == "throttled_queued"
    assert summary.noise_reduction_pct == 75.0


def test_runtime_shield_lifecycle_cryptographic_signing_and_mttd() -> None:
    """Runtime shields stage log_and_pass -> enforce -> retired with valid HMAC signatures."""
    controller = RuntimeShieldController()
    shield = controller.create_shield(
        tenant_id="bank-prod",
        finding_id="f-kev-exposed",
        repo="bank/pix-gateway",
        service_name="pix-gateway",
        technology="ebpf_tetragon",
        rule_spec={"block_syscall": "execve", "egress_deny": ["0.0.0.0/0"]},
        detected_at="2026-12-30T10:00:00+00:00",
        initial_stage="log_and_pass",
    )
    assert controller.verify_signature(shield) is True
    assert shield.stage == "log_and_pass"

    enforced = controller.transition(
        shield.shield_id,
        "enforce",
        now_iso="2026-12-30T10:12:00+00:00",
    )
    assert enforced.stage == "enforce"
    assert enforced.time_to_contain_minutes == 12.0
    assert controller.verify_signature(enforced) is True

    # Tampering breaks signature verification
    enforced.rule_spec["block_syscall"] = "noop"
    assert controller.verify_signature(enforced) is False
    enforced.rule_spec["block_syscall"] = "execve"

    retired = controller.transition(
        shield.shield_id,
        "retired_after_patch",
        retired_by_commit_sha="abc123456789",
    )
    assert retired.stage == "retired_after_patch"
    assert retired.retired_by_commit_sha == "abc123456789"
    assert controller.metrics_summary("bank-prod")["median_time_to_contain_minutes"] == 12.0


def test_pov_three_gate_contract_and_fail_closed_pr_readiness() -> None:
    """PoV requires fail->pass+suite+fuzz+secretless sandbox; Readiness rejects missing/masked."""
    sha = "deadbeef1234"
    missing_pov = PoVVerificationContract.verify(None, expected_commit_sha=sha)
    assert missing_pov.passed is False

    good_pov = PoVEvidence(
        pov_id="pov-01",
        finding_id="f-kev-exposed",
        commit_sha=sha,
        pov_payload_sha256="a" * 64,
        fails_pre_patch=True,
        passes_post_patch=True,
        existing_suite_green=True,
        differential_fuzz_clean=True,
        differential_fuzz_cases=128,
        sandbox_isolated=True,
        no_deploy_secrets=True,
    )
    ok_pov = PoVVerificationContract.verify(good_pov, expected_commit_sha=sha)
    assert ok_pov.passed is True
    assert len(ok_pov.evidence_sha256) == 64

    # Fail-closed readiness rejects missing check, collected==0, || true, and stale SHA
    expected = DEFAULT_EXPECTED_CHECKS_BY_TIER[1]
    bad_signals = [
        CheckRunSignal(name="build", status="passed", commit_sha=sha),
        CheckRunSignal(name="unit_tests", status="passed", commit_sha=sha, tests_collected=0),
        CheckRunSignal(
            name="readonly_test_lock",
            status="passed",
            commit_sha=sha,
            command="pytest tests/ || true",
        ),
        CheckRunSignal(name="security_scan", status="passed", commit_sha="stale0000"),
    ]
    bad_report = PRReadinessGate.evaluate(
        commit_sha=sha,
        changed_lines=25,
        expected_checks=expected,
        reported_checks=bad_signals,
    )
    assert bad_report.ready is False
    assert "pact_contracts" in bad_report.missing_checks
    assert any("collected == 0" in r for r in bad_report.blocking_reasons)
    assert any("|| true" in r for r in bad_report.blocking_reasons)
    assert any("stale SHA" in r for r in bad_report.blocking_reasons)

    good_signals = [
        CheckRunSignal(name=c, status="passed", commit_sha=sha, tests_collected=42)
        for c in expected
    ]
    good_report = PRReadinessGate.evaluate(
        commit_sha=sha,
        changed_lines=25,
        expected_checks=expected,
        reported_checks=good_signals,
    )
    assert good_report.ready is True


def test_readonly_test_lock_multilang_and_anti_overengineering_guards() -> None:
    """Read-Only Test Lock blocks Java/Go/Rust/Python test muting; over-engineering flagged."""
    patches = {
        "src/test/java/PaymentServiceTest.java": (
            "@@ -10,3 +10,3 @@\n"
            "-    assertEquals(200, resp.status());\n"
            "+    @Disabled(\"temp\")\n"
        ),
        "pkg/auth/token_test.go": (
            "@@ -5,2 +5,2 @@\n"
            "+    t.Skip(\"flaky\")\n"
        ),
        "crates/api/tests/router_test.rs": (
            "@@ -1,2 +1,2 @@\n"
            "+    #[ignore]\n"
        ),
        "src/payments/validator.py": (
            "@@ -1,2 +1,3 @@\n"
            "+ENABLE_EXTRA_DEFENSE = True\n"
            "+feature_flag = 'extra_guard'\n"
        ),
    }

    lock_v = ReadOnlyTestLockGuard.inspect_patches(patches)
    assert len(lock_v) >= 4
    assert ReadOnlyTestLockGuard.inspect_patches(
        patches, human_exception_token="signed-exc-001"
    ) == []

    over_v = AntiOverEngineeringGuard.inspect_remediation_diff(patches, vulnerable_scope_lines=5)
    assert any(v.rule_id == "overengineer.unrequested-flag" for v in over_v)

    suite_rep = VerificationGuardSuite.evaluate_security_pr(patches)
    assert suite_rep.passed is False
    assert suite_rep.blocking_count >= 4
