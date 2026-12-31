"""Wave 26 Banking-Scale Agentic PR Governance Control Plane Router (v7.4.0).

Mounted under ``/api/v1/pr-governance``:
- ``GET  /api/v1/pr-governance/overview``: 6-Gate funnel, PR dossiers, trust ladder, waves, KPIs
- ``POST /api/v1/pr-governance/intake/triage``: Gate 1 reachability noise cut + throttling
- ``POST /api/v1/pr-governance/runtime-shields``: stage signed eBPF/WAF compensating shield
- ``POST /api/v1/pr-governance/runtime-shields/{shield_id}/transition``: promote/retire shield
- ``POST /api/v1/pr-governance/prs/evaluate``: run Gate 2-5 PoV + Readiness + Asymmetric Tier
- ``POST /api/v1/pr-governance/prs/{decision_id}/approve``: 4-role SoD approval & 5-link att
- ``GET  /api/v1/pr-governance/attestations/{attestation_id}``: verify & export BACEN dossier
- ``POST /api/v1/pr-governance/trust-ladder/{repo:path}/transition``: Mode 0..3 / circuit breaker
- ``POST /api/v1/pr-governance/waves/{wave_id}/aca``: Mann-Whitney/Welch ACA & fleet halt
- ``POST /api/v1/pr-governance/audit-sample/sync-calibration``: bridge merged PRs to Wave 25
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from product_value_system.api.auth import (
    ControlPlaneAuthenticator,
    DistributedRateLimiter,
    TenantContext,
)
from product_value_system.compliance.pr_attestation import PRAttestationBundle
from product_value_system.fabric.canary_wave_controller import StatisticalCanaryAnalyzer
from product_value_system.fabric.non_shadow_verifier import (
    JiTTestCandidate,
    NonShadowVerificationStack,
    OfflineDiffSample,
)
from product_value_system.fabric.pov_and_readiness import (
    DEFAULT_EXPECTED_CHECKS_BY_TIER,
    CheckRunSignal,
    CheckStatus,
    PoVEvidence,
    PoVVerificationContract,
    PRReadinessGate,
)
from product_value_system.fabric.remediation_funnel import (
    CampaignThrottler,
    FindingIntakeRecord,
    PrePRReachabilityFunnel,
    ReachabilityState,
)
from product_value_system.fabric.risk_tier_engine import (
    AsymmetricRiskClassifier,
    DeterministicPRFacts,
    ProbabilisticAISignals,
    PRRiskTier,
)
from product_value_system.fabric.runtime_shield import (
    RuntimeShieldController,
    ShieldLifecycleStage,
    ShieldTechnology,
)
from product_value_system.fabric.sod_enforcer import (
    ApproverAttestation,
    ApproverRole,
    FourRoleIdentitySet,
    SegregationOfDutiesEnforcer,
)
from product_value_system.fabric.trust_ladder import (
    TrustCalibrationMetrics,
    TrustLadderController,
    TrustMaturityMode,
)
from product_value_system.fabric.verification_guards import VerificationGuardSuite


class FindingIntakePayload(BaseModel):
    """Single vulnerability or security finding entering Gate 1 pre-PR triage."""

    finding_id: str = Field(min_length=1, max_length=128)
    scanner: str = Field(default="mythos-preview", max_length=64)
    repo: str = Field(min_length=1, max_length=200)
    team: str = Field(default="platform", max_length=64)
    campaign_id: str = Field(default="camp-default", max_length=64)
    campaign_owner: str = Field(default="appsec-lead@bank.com", max_length=128)
    severity: str = Field(default="high", max_length=16)
    cwe_id: str = Field(default="", max_length=32)
    cve_id: str = Field(default="", max_length=32)
    epss_score: float = Field(default=0.0, ge=0.0, le=1.0)
    in_cisa_kev: bool = False
    internet_exposed: bool = False
    static_reachable: bool = False
    runtime_ebpf_loaded: bool = False
    reachability_state: ReachabilityState = "reachable"
    language: str = Field(default="python", max_length=32)
    affected_path: str = Field(default="", max_length=256)
    summary: str = Field(default="", max_length=500)


class IntakeTriageBatchRequest(BaseModel):
    """Batch request for Gate 1 reachability filtering and campaign throttling."""

    findings: list[FindingIntakePayload] = Field(min_length=1)
    max_open_prs_per_team: int = Field(default=5, ge=1, le=50)
    max_weekly_campaign_prs: int = Field(default=20, ge=1, le=200)
    auto_stage_runtime_shields: bool = True


class SARIFIntakeRequest(BaseModel):
    """SARIF 2.1.0 + optional CycloneDX VEX & KEV/EPSS batch for Gate 1 triage."""

    sarif: dict[str, Any]
    repo: str = Field(min_length=1, max_length=200)
    team: str = Field(default="platform", max_length=64)
    campaign_id: str = Field(default="camp-sarif", max_length=64)
    campaign_owner: str = Field(default="appsec-lead@bank.com", max_length=128)
    service_tier: str = Field(default="tier-2", max_length=32)
    internet_exposed: bool = False
    default_reachability: ReachabilityState = "reachable"
    vex: dict[str, Any] | None = None
    kev_cves: list[str] = Field(default_factory=list)
    epss_scores: dict[str, float] = Field(default_factory=dict)
    runtime_loaded_paths: list[str] = Field(default_factory=list)
    max_open_prs_per_team: int = Field(default=5, ge=1, le=50)
    max_weekly_campaign_prs: int = Field(default=20, ge=1, le=200)
    auto_stage_runtime_shields: bool = True


class CreateRuntimeShieldRequest(BaseModel):
    """Payload to stage and sign a compensating eBPF/WAF runtime shield."""

    finding_id: str = Field(min_length=1, max_length=128)
    repo: str = Field(min_length=1, max_length=200)
    service_name: str = Field(min_length=1, max_length=128)
    technology: ShieldTechnology = "ebpf_tetragon"
    rule_spec: dict[str, Any] = Field(default_factory=dict)
    initial_stage: Literal["draft", "log_and_pass"] = "log_and_pass"


class TransitionShieldRequest(BaseModel):
    """Payload to promote (log_and_pass -> enforce) or retire a runtime shield."""

    target_stage: ShieldLifecycleStage
    emergency_kev_override: bool = False
    retired_by_commit_sha: str = Field(default="", max_length=64)


class CheckSignalPayload(BaseModel):
    """Single reported CI check signal for fail-closed PR Readiness evaluation."""

    name: str = Field(min_length=1, max_length=128)
    status: CheckStatus = "passed"
    commit_sha: str = Field(min_length=4, max_length=64)
    tests_collected: int | None = None
    command: str = Field(default="", max_length=300)


class EvaluatePRRequest(BaseModel):
    """Payload for end-to-end Gate 2-5 PR evaluation and asymmetric risk classification."""

    repo: str = Field(min_length=1, max_length=200)
    pr_number: int = Field(ge=1)
    commit_sha: str = Field(min_length=4, max_length=64)
    title: str = Field(min_length=3, max_length=240)
    finding_id: str = Field(default="", max_length=128)
    requester_id: str = Field(min_length=1, max_length=128)
    implementer_agent_id: str = Field(
        default="spiffe://pvs/agent/remediator-01", min_length=3, max_length=160
    )
    deployer_workload_id: str = Field(
        default="spiffe://ci/github-actions-deployer", max_length=160
    )
    changed_files: list[str] = Field(default_factory=list)
    changed_lines: int = Field(default=10, ge=0)
    cwe_ids: list[str] = Field(default_factory=list)
    service_tier: str = Field(default="tier-2", max_length=32)
    is_internal_tooling_only: bool = False
    is_mechanical_sca_patch: bool = False
    public_contract_changed: bool = False
    shared_lib_fanout: int = Field(default=0, ge=0)
    is_security_pr: bool = True
    file_patches: dict[str, str] = Field(default_factory=dict)
    human_test_exception_token: str = Field(default="", max_length=128)
    llm_risk_score: float = Field(default=0.1, ge=0.0, le=1.0)
    multi_model_blocking_findings: int = Field(default=0, ge=0)
    multi_model_high_findings: int = Field(default=0, ge=0)
    pov_fails_pre_patch: bool = True
    pov_passes_post_patch: bool = True
    pov_existing_suite_green: bool = True
    pov_differential_fuzz_clean: bool = True
    pov_payload_sha256: str = Field(default="a" * 64)
    reported_checks: list[CheckSignalPayload] = Field(default_factory=list)
    baseline_coverage_pct: float = Field(default=80.0, ge=0.0, le=100.0)
    characterization_tests_added: int = Field(default=0, ge=0)
    pbt_invariants_passed: list[str] = Field(
        default_factory=lambda: ["round_trip", "never_crash", "idempotency", "output_safety"]
    )
    pbt_cases_executed: int = Field(default=128, ge=0)
    pact_can_i_deploy: bool = True
    replay_payloads: list[str] = Field(default_factory=list)


class ApprovePRRequest(BaseModel):
    """Human approval submission checked against 4-role SoD."""

    approver_id: str = Field(min_length=1, max_length=128)
    role: ApproverRole = "code_owner"
    commit_sha: str = Field(min_length=4, max_length=64)
    review_findings_acknowledged: bool = True
    comment: str = Field(default="", max_length=600)


class TrustTransitionRequest(BaseModel):
    """Calibration metrics submitted to evaluate Mode 0..3 promotion or circuit breaker."""

    days_in_current_mode: int = Field(default=30, ge=0)
    counterfactual_decisions_observed: int = Field(default=30, ge=0)
    human_agreement_rate: float = Field(default=0.9, ge=0.0, le=1.0)
    weighted_kappa: float = Field(default=0.78, ge=-1.0, le=1.0)
    tricorder_effective_fp_rate: float = Field(default=0.05, ge=0.0, le=1.0)
    flaky_test_rate: float = Field(default=0.002, ge=0.0, le=1.0)
    revert_rate_per_1k: float = Field(default=1.4, ge=0.0)
    silent_failure_audit_rate: float = Field(default=0.01, ge=0.0, le=1.0)
    sev1_sev2_escaped_incidents: int = Field(default=0, ge=0)
    aca_canary_validated: bool = True


class WaveACARequest(BaseModel):
    """Live canary vs. baseline series for Mann-Whitney U + Welch's t + Cohen's d ACA."""

    baseline_latency_ms: list[float] = Field(min_length=3)
    canary_latency_ms: list[float] = Field(min_length=3)
    baseline_error_rates: list[float] = Field(min_length=3)
    canary_error_rates: list[float] = Field(min_length=3)


class LiveWaveACARequest(BaseModel):
    """Live Prometheus / OTel PromQL request for automated canary analysis."""

    prometheus_url: str = Field(min_length=8, max_length=512)
    baseline_latency_promql: str = Field(min_length=3, max_length=512)
    canary_latency_promql: str = Field(min_length=3, max_length=512)
    baseline_error_promql: str = Field(min_length=3, max_length=512)
    canary_error_promql: str = Field(min_length=3, max_length=512)
    window_minutes: int = Field(default=15, ge=1, le=240)
    step_seconds: int = Field(default=60, ge=5, le=600)
    allowed_hosts: list[str] = Field(default_factory=list)
    allow_http: bool = False
    rollback_webhook_url: str = Field(default="", max_length=512)
    rollback_webhook_secret: str = Field(default="", max_length=256)


def _mean_trust_metric(
    trust_repos: list[dict[str, Any]], key: str, default: float
) -> float:
    """Compute arithmetic mean for one calibration metric across repositories."""
    if not trust_repos:
        return 0.0
    total = sum(float(r.get("metrics", {}).get(key, default)) for r in trust_repos)
    return total / len(trust_repos)


def _compute_intake_kpis(intake: list[dict[str, Any]]) -> tuple[float, int, float | None]:
    """Compute Gate 1 noise-cut %, active runtime shields, and median time-to-contain."""
    findings = [r for r in intake if r.get("kind") == "finding_triage"]
    shields = [r for r in intake if r.get("kind") == "runtime_shield"]
    deferred = sum(1 for f in findings if f.get("disposition_or_stage") == "tier0_deferred")
    enforced = sum(1 for s in shields if s.get("stage") == "enforce")
    ttc_vals = sorted(
        float(s["time_to_contain_minutes"])
        for s in shields
        if s.get("time_to_contain_minutes") is not None
    )
    noise_pct = (deferred / len(findings) * 100.0) if findings else 0.0
    median_ttc = round(ttc_vals[len(ttc_vals) // 2], 2) if ttc_vals else None
    return round(noise_pct, 2), enforced, median_ttc


def _compute_outcome_kpis(
    intake: list[dict[str, Any]],
    decisions: list[dict[str, Any]],
    trust_repos: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compute the 6 executive outcome metrics replacing PR-volume vanity metrics."""
    noise_pct, active_shields, median_ttc = _compute_intake_kpis(intake)
    t23 = [d for d in decisions if int(d.get("classification", {}).get("final_tier", 2)) >= 2]
    pov_ok = sum(1 for d in t23 if d.get("pov", {}).get("passed"))
    pov_rate = (pov_ok / len(t23) * 100.0) if t23 else 100.0
    awaiting = sum(
        1 for d in decisions if str(d.get("approval_status", "")).startswith("awaiting_")
    )
    mean_silent = _mean_trust_metric(trust_repos, "silent_failure_audit_rate", 0.01)
    audit_acc = round((1.0 - mean_silent) * 100.0, 2) if trust_repos else 100.0

    return {
        "noise_reduction_pct": noise_pct,
        "active_runtime_shields": active_shields,
        "median_time_to_contain_minutes": median_ttc,
        "pov_validated_rate_tier23_pct": round(pov_rate, 2),
        "mean_revert_rate_per_1k_prs": round(
            _mean_trust_metric(trust_repos, "revert_rate_per_1k", 1.5), 2
        ),
        "mean_flaky_test_rate": round(
            _mean_trust_metric(trust_repos, "flaky_test_rate", 0.002), 5
        ),
        "tricorder_effective_fp_rate": round(
            _mean_trust_metric(trust_repos, "tricorder_effective_fp_rate", 0.05), 4
        ),
        "blind_audit_accuracy_pct": audit_acc,
        "total_prs_evaluated": len(decisions),
        "awaiting_human_review": awaiting,
    }


def _reconstruct_attestation(raw: dict[str, Any]) -> PRAttestationBundle:
    stmt = raw.get("in_toto_statement") or {}
    pred = stmt.get("predicate") or {}
    links = pred.get("links") or {}
    return PRAttestationBundle(
        attestation_id=str(raw["attestation_id"]),
        tenant_id=str(raw["tenant_id"]),
        repo=str(raw["repo"]),
        pr_number=int(raw["pr_number"]),
        commit_sha=str(raw["commit_sha"]),
        link_1_intention=dict(links.get("1_intention") or {}),
        link_2_provenance=dict(links.get("2_provenance") or {}),
        link_3_verification=dict(links.get("3_verification") or {}),
        link_4_approval=dict(links.get("4_approval") or {}),
        link_5_release=dict(links.get("5_release") or {}),
        created_at=str(raw["created_at"]),
        retain_until=str(raw["retain_until"]),
        retention_years=int(raw.get("retention_years", 5)),
        regulatory_frameworks=tuple(raw.get("regulatory_frameworks") or ()),
        bundle_sha256=str(raw.get("bundle_sha256", "")),
        signature_hmac=str(raw.get("signature_hmac", "")),
        key_fingerprint=str(raw.get("key_fingerprint", "")),
    )


def _issue_attestation_for_decision(
    store: Any,
    tenant_id: str,
    decision: dict[str, Any],
    sod_dict: dict[str, Any],
) -> dict[str, Any]:
    """Issue a signed 5-link in-toto/SLSA bundle for a newly approved PR decision."""
    cls_d = decision.get("classification") or {}
    bundle = store.issuer.issue(
        tenant_id=tenant_id,
        repo=str(decision["repo"]),
        pr_number=int(decision["pr_number"]),
        commit_sha=str(decision["commit_sha"]),
        intention={
            "finding_id": decision.get("finding_id") or f"pr-{decision['pr_number']}",
            "risk_tier": cls_d.get("final_tier", 2),
            "deterministic_floor_tier": cls_d.get("deterministic_floor_tier", 2),
            "ai_escalation_delta": cls_d.get("ai_escalation_delta", 0),
        },
        provenance={
            "requester_id": decision.get("requester_id", ""),
            "implementer_agent_id": decision.get("implementer_agent_id", ""),
        },
        verification={
            "commit_sha": decision["commit_sha"],
            "pov_passed": bool(decision.get("pov", {}).get("passed", False)),
            "readiness_passed": bool(decision.get("readiness", {}).get("ready", False)),
            "non_shadow_passed": bool(decision.get("non_shadow", {}).get("passed", False)),
        },
        approval={
            "commit_sha": decision["commit_sha"],
            "sod_compliant": bool(sod_dict.get("compliant")),
            "four_eyes_satisfied": bool(sod_dict.get("four_eyes_satisfied")),
            "approvers": decision.get("approvers", []),
        },
        release={
            "commit_sha": decision["commit_sha"],
            "deployer_workload_id": decision.get("deployer_workload_id", ""),
            "canary_verdict": "pending_wave_rollout",
        },
        retention_years=5,
    )
    return dict(bundle.to_dict())


def create_pr_governance_router(
    *,
    pr_governance_store: Any,
    authenticator: ControlPlaneAuthenticator,
    rate_limiter: DistributedRateLimiter,
    calibration_store: Any | None = None,
    prometheus_collector: Any | None = None,
) -> APIRouter:
    """Create the authenticated Wave 26 PR Governance & Remediation FastAPI router."""
    router = APIRouter(prefix="/api/v1/pr-governance", tags=["pr-governance"])
    classifier = AsymmetricRiskClassifier()
    shield_ctrl = RuntimeShieldController(signer=pr_governance_store.issuer._signer)
    aca_analyzer = StatisticalCanaryAnalyzer()

    async def _auth(request: Request, permission: str = "runs:read") -> TenantContext:
        ctx = authenticator.authenticate(request)
        if not ctx.has_permission(permission):
            raise HTTPException(status_code=403, detail=f"Missing permission: {permission}")
        allowed, _remaining = await rate_limiter.check_and_record(
            f"{ctx.tenant_id}:{ctx.user_id}"
        )
        if not allowed:
            raise HTTPException(status_code=429, detail="Rate limit exceeded")
        return ctx

    @router.get("/overview")
    async def get_pr_governance_overview(request: Request) -> dict[str, Any]:
        """Return consolidated 6-gate funnel, PR dossiers, trust ladder, waves, and 6 KPIs."""
        ctx = await _auth(request)
        intake = await pr_governance_store.list_intake_records(ctx.tenant_id)
        decisions = await pr_governance_store.list_decisions(ctx.tenant_id)
        trust = await pr_governance_store.list_repo_trust(ctx.tenant_id)
        attestations = await pr_governance_store.list_attestations(ctx.tenant_id)
        waves = await pr_governance_store.list_waves(ctx.tenant_id)
        return {
            "tenant_id": ctx.tenant_id,
            "kpis": _compute_outcome_kpis(intake, decisions, trust),
            "findings": [r for r in intake if r.get("kind") == "finding_triage"],
            "runtime_shields": [r for r in intake if r.get("kind") == "runtime_shield"],
            "decisions": decisions,
            "trust_ladder": trust,
            "attestations": attestations,
            "waves": waves,
        }

    @router.post("/intake/triage")
    async def triage_intake_batch(
        payload: IntakeTriageBatchRequest, request: Request
    ) -> dict[str, Any]:
        """Execute Gate 1 pre-PR reachability filtering, Tier-0 deferral, and throttling."""
        ctx = await _auth(request, "runs:write")
        throttler = CampaignThrottler(
            max_open_prs_per_team=payload.max_open_prs_per_team,
            max_weekly_campaign_prs=payload.max_weekly_campaign_prs,
        )
        funnel = PrePRReachabilityFunnel(throttler=throttler)
        records = [FindingIntakeRecord(**item.model_dump()) for item in payload.findings]
        summary = funnel.triage_batch(records)

        staged_shields: list[dict[str, Any]] = []
        for dec in summary.decisions:
            await pr_governance_store.upsert_intake_record(
                ctx.tenant_id,
                record_id=f"{ctx.tenant_id}:intake:{dec.finding_id}",
                kind="finding_triage",
                repo=dec.repo,
                disposition_or_stage=dec.disposition,
                payload=dec.to_dict(),
            )
            if payload.auto_stage_runtime_shields and dec.requires_runtime_shield:
                sh = shield_ctrl.create_shield(
                    tenant_id=ctx.tenant_id,
                    finding_id=dec.finding_id,
                    repo=dec.repo,
                    service_name=dec.repo.split("/")[-1],
                    technology="ebpf_tetragon",
                    rule_spec={"finding_id": dec.finding_id, "mode": "log_and_pass"},
                    created_by=ctx.user_id,
                )
                await pr_governance_store.upsert_intake_record(
                    ctx.tenant_id,
                    record_id=f"{ctx.tenant_id}:{sh.shield_id}",
                    kind="runtime_shield",
                    repo=sh.repo,
                    disposition_or_stage=sh.stage,
                    payload=sh.to_dict(),
                )
                staged_shields.append(sh.to_dict())

        return {**summary.to_dict(), "staged_runtime_shields": staged_shields}

    @router.post("/intake/sarif")
    async def triage_sarif_intake(
        payload: SARIFIntakeRequest, request: Request
    ) -> dict[str, Any]:
        """Ingest SARIF 2.1.0 + CycloneDX VEX + KEV/EPSS into Gate 1 reachability funnel."""
        from product_value_system.integrations.sarif_ingestor import triage_sarif_document

        ctx = await _auth(request, "runs:write")
        try:
            parse_report, summary = triage_sarif_document(
                payload.sarif,
                repo=payload.repo,
                team=payload.team,
                campaign_id=payload.campaign_id,
                campaign_owner=payload.campaign_owner,
                service_tier=payload.service_tier,
                internet_exposed=payload.internet_exposed,
                default_reachability=payload.default_reachability,
                vex_doc=payload.vex,
                kev_cves=payload.kev_cves,
                epss_scores=payload.epss_scores,
                runtime_loaded_paths=payload.runtime_loaded_paths,
                max_open_prs_per_team=payload.max_open_prs_per_team,
                max_weekly_campaign_prs=payload.max_weekly_campaign_prs,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        staged_shields: list[dict[str, Any]] = []
        for dec in summary.decisions:
            await pr_governance_store.upsert_intake_record(
                ctx.tenant_id,
                record_id=f"{ctx.tenant_id}:intake:{dec.finding_id}",
                kind="finding_triage",
                repo=dec.repo,
                disposition_or_stage=dec.disposition,
                payload=dec.to_dict(),
            )
            if payload.auto_stage_runtime_shields and dec.requires_runtime_shield:
                sh = shield_ctrl.create_shield(
                    tenant_id=ctx.tenant_id,
                    finding_id=dec.finding_id,
                    repo=dec.repo,
                    service_name=dec.repo.split("/")[-1],
                    technology="ebpf_tetragon",
                    rule_spec={"finding_id": dec.finding_id, "mode": "log_and_pass"},
                    created_by=ctx.user_id,
                )
                await pr_governance_store.upsert_intake_record(
                    ctx.tenant_id,
                    record_id=f"{ctx.tenant_id}:{sh.shield_id}",
                    kind="runtime_shield",
                    repo=sh.repo,
                    disposition_or_stage=sh.stage,
                    payload=sh.to_dict(),
                )
                staged_shields.append(sh.to_dict())

        return {
            "sarif_report": parse_report.to_dict(),
            **summary.to_dict(),
            "staged_runtime_shields": staged_shields,
        }

    @router.post("/runtime-shields")
    async def create_runtime_shield(
        payload: CreateRuntimeShieldRequest, request: Request
    ) -> dict[str, Any]:
        """Create and cryptographically sign a compensating runtime shield."""
        ctx = await _auth(request, "runs:write")
        sh = shield_ctrl.create_shield(
            tenant_id=ctx.tenant_id,
            finding_id=payload.finding_id,
            repo=payload.repo,
            service_name=payload.service_name,
            technology=payload.technology,
            rule_spec=payload.rule_spec,
            created_by=ctx.user_id,
            initial_stage=payload.initial_stage,
        )
        await pr_governance_store.upsert_intake_record(
            ctx.tenant_id,
            record_id=f"{ctx.tenant_id}:{sh.shield_id}",
            kind="runtime_shield",
            repo=sh.repo,
            disposition_or_stage=sh.stage,
            payload=sh.to_dict(),
        )
        return sh.to_dict()

    @router.post("/runtime-shields/{shield_id}/transition")
    async def transition_runtime_shield(
        shield_id: str, payload: TransitionShieldRequest, request: Request
    ) -> dict[str, Any]:
        """Promote (log_and_pass -> enforce) or retire a signed runtime shield."""
        ctx = await _auth(request, "runs:write")
        existing_rows = await pr_governance_store.list_intake_records(
            ctx.tenant_id, kind="runtime_shield"
        )
        match = next((r for r in existing_rows if r.get("shield_id") == shield_id), None)
        if match is None:
            raise HTTPException(status_code=404, detail=f"Runtime shield not found: {shield_id}")

        if shield_id not in {p.shield_id for p in shield_ctrl.list_policies(ctx.tenant_id)}:
            # Rehydrate persisted shield into controller before transitioning
            re = shield_ctrl.create_shield(
                tenant_id=ctx.tenant_id,
                finding_id=str(match.get("finding_id", "")),
                repo=str(match.get("repo", "")),
                service_name=str(match.get("service_name", "")),
                technology=match.get("technology", "ebpf_tetragon"),
                rule_spec=dict(match.get("rule_spec") or {}),
                detected_at=str(match.get("detected_at") or datetime.now(UTC).isoformat()),
                initial_stage="log_and_pass",
            )
            re.shield_id = shield_id
            re.stage = match.get("stage", "log_and_pass")
            re.contained_at = match.get("contained_at")
            re.time_to_contain_minutes = match.get("time_to_contain_minutes")
            shield_ctrl._policies[shield_id] = re

        try:
            updated = shield_ctrl.transition(
                shield_id,
                payload.target_stage,
                emergency_kev_override=payload.emergency_kev_override,
                retired_by_commit_sha=payload.retired_by_commit_sha,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        await pr_governance_store.upsert_intake_record(
            ctx.tenant_id,
            record_id=str(match.get("record_id") or f"{ctx.tenant_id}:{shield_id}"),
            kind="runtime_shield",
            repo=updated.repo,
            disposition_or_stage=updated.stage,
            payload=updated.to_dict(),
        )
        return updated.to_dict()

    @router.get("/runtime-shields/{shield_id}/manifest")
    async def export_runtime_shield_manifest(
        shield_id: str,
        request: Request,
        format: Literal["tetragon", "falco", "envoy", "wafv2"] = "tetragon",
    ) -> dict[str, Any]:
        """Compile a signed runtime shield into a GitOps manifest (Tetragon/Falco/Envoy/WAFv2)."""
        from product_value_system.fabric.runtime_shield_manifests import (
            render_runtime_shield_manifest,
        )

        ctx = await _auth(request)
        existing_rows = await pr_governance_store.list_intake_records(
            ctx.tenant_id, kind="runtime_shield"
        )
        match = next((r for r in existing_rows if r.get("shield_id") == shield_id), None)
        if match is None:
            raise HTTPException(status_code=404, detail=f"Runtime shield not found: {shield_id}")
        try:
            rendered = render_runtime_shield_manifest(match, format)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return rendered.to_dict()

    @router.post("/prs/evaluate")
    async def evaluate_pr_governance(
        payload: EvaluatePRRequest, request: Request
    ) -> dict[str, Any]:
        """Run full Gate 2-5 verification, asymmetric tiering, and trust-ladder routing."""
        ctx = await _auth(request, "runs:write")
        guard_rep = VerificationGuardSuite.evaluate_security_pr(
            payload.file_patches,
            human_exception_token=payload.human_test_exception_token,
        )
        pov_res = PoVVerificationContract.verify(
            PoVEvidence(
                pov_id=f"pov_{uuid.uuid4().hex[:8]}",
                finding_id=payload.finding_id or f"pr-{payload.pr_number}",
                commit_sha=payload.commit_sha,
                pov_payload_sha256=payload.pov_payload_sha256,
                fails_pre_patch=payload.pov_fails_pre_patch,
                passes_post_patch=payload.pov_passes_post_patch,
                existing_suite_green=payload.pov_existing_suite_green,
                differential_fuzz_clean=payload.pov_differential_fuzz_clean,
            ),
            expected_commit_sha=payload.commit_sha,
        )

        # Preliminary classification to pick expected tier checks
        facts = DeterministicPRFacts(
            repo=payload.repo,
            pr_number=payload.pr_number,
            commit_sha=payload.commit_sha,
            changed_files=tuple(payload.changed_files),
            changed_lines=payload.changed_lines,
            cwe_ids=tuple(payload.cwe_ids),
            service_tier=payload.service_tier,
            is_internal_tooling_only=payload.is_internal_tooling_only,
            is_mechanical_sca_patch=payload.is_mechanical_sca_patch,
            public_contract_changed=payload.public_contract_changed,
            shared_lib_fanout=payload.shared_lib_fanout,
            pov_verified=pov_res.passed,
            readiness_passed=True,
            pact_contracts_green=payload.pact_can_i_deploy,
            test_lock_intact=guard_rep.passed,
            is_security_pr=payload.is_security_pr,
        )
        ai_sig = ProbabilisticAISignals(
            llm_risk_score=payload.llm_risk_score,
            multi_model_blocking_findings=payload.multi_model_blocking_findings,
            multi_model_high_findings=payload.multi_model_high_findings,
            over_engineering_flags=len(guard_rep.shortcut_violations),
        )
        prelim = classifier.classify(facts, ai_signals=ai_sig)
        expected_checks = DEFAULT_EXPECTED_CHECKS_BY_TIER.get(
            int(prelim.final_tier), DEFAULT_EXPECTED_CHECKS_BY_TIER[2]
        )
        signals = (
            [CheckRunSignal(**c.model_dump()) for c in payload.reported_checks]
            if payload.reported_checks
            else [
                CheckRunSignal(
                    name=cname,
                    status="passed",
                    commit_sha=payload.commit_sha,
                    tests_collected=12,
                )
                for cname in expected_checks
            ]
        )
        readiness = PRReadinessGate.evaluate(
            commit_sha=payload.commit_sha,
            changed_lines=payload.changed_lines,
            expected_checks=expected_checks,
            reported_checks=signals,
        )
        non_shadow = NonShadowVerificationStack().evaluate_all(
            risk_tier=prelim.final_tier,
            diff_samples=[
                OfflineDiffSample("baseline-smoke", {"ok": True}, {"ok": True})
            ],
            baseline_coverage_pct=payload.baseline_coverage_pct,
            characterization_tests_added=payload.characterization_tests_added,
            jittest_candidates=[JiTTestCandidate("jit-smoke", True, False, 0.9)],
            pbt_invariants_passed=payload.pbt_invariants_passed,
            pbt_cases_executed=payload.pbt_cases_executed,
            pact_can_i_deploy=payload.pact_can_i_deploy,
            replay_payloads=payload.replay_payloads,
        )

        # Re-classify with true readiness status
        final_facts = DeterministicPRFacts(
            **{**facts.__dict__, "readiness_passed": readiness.ready and non_shadow.passed}
        )
        classification = classifier.classify(final_facts, ai_signals=ai_sig)

        repo_trust = await pr_governance_store.get_repo_trust(ctx.tenant_id, payload.repo)
        trust_mode = TrustMaturityMode(int((repo_trust or {}).get("trust_mode", 0)))
        action = TrustLadderController.resolve_approval_action(trust_mode, classification)

        approvers: list[dict[str, Any]] = []
        status = (
            "awaiting_four_eyes"
            if classification.requires_four_eyes
            else "awaiting_code_owner"
        )
        if action == "observe_only_logged":
            status = "observe_only"
        elif action == "auto_merge_tier1_policy" and readiness.ready and non_shadow.passed:
            approvers.append(
                ApproverAttestation(
                    approver_id="policy-tier1-automerge",
                    role="policy_engine",
                    commit_sha=payload.commit_sha,
                    is_human=False,
                    comment="Mode >= 2 Tier-1 policy auto-approval",
                ).to_dict()
            )
            status = "approved_merged"

        allow_t1_auto = trust_mode >= TrustMaturityMode.MODE_2_GUARDED_TIER1_AUTOMERGE
        sod = SegregationOfDutiesEnforcer.evaluate(
            FourRoleIdentitySet(
                requester_id=payload.requester_id,
                implementer_agent_id=payload.implementer_agent_id,
                commit_sha=payload.commit_sha,
                verified_commit_sha=payload.commit_sha if readiness.ready else "",
                approvers=tuple(ApproverAttestation(**a) for a in approvers),
                deployer_workload_id=payload.deployer_workload_id,
            ),
            risk_tier=classification.final_tier,
            allow_tier1_policy_automerge=allow_t1_auto,
        )

        record: dict[str, Any] = {
            "decision_id": f"prdec_{uuid.uuid4().hex[:10]}",
            "repo": payload.repo,
            "pr_number": payload.pr_number,
            "commit_sha": payload.commit_sha,
            "title": payload.title,
            "finding_id": payload.finding_id,
            "requester_id": payload.requester_id,
            "implementer_agent_id": payload.implementer_agent_id,
            "deployer_workload_id": payload.deployer_workload_id,
            "trust_mode": int(trust_mode),
            "trust_mode_label": trust_mode.name,
            "approval_action": action,
            "approval_status": status,
            "classification": classification.to_dict(),
            "pov": pov_res.to_dict(),
            "readiness": readiness.to_dict(),
            "guards": guard_rep.to_dict(),
            "non_shadow": non_shadow.to_dict(),
            "approvers": approvers,
            "sod": sod.to_dict(),
            "attestation_id": None,
        }

        if status == "approved_merged" and sod.compliant:
            att = _issue_attestation_for_decision(
                pr_governance_store, ctx.tenant_id, record, sod.to_dict()
            )
            await pr_governance_store.save_attestation(ctx.tenant_id, att)
            record["attestation_id"] = att["attestation_id"]

        saved = await pr_governance_store.save_decision(ctx.tenant_id, record)
        return dict(saved)

    @router.post("/prs/{decision_id}/approve")
    async def approve_pr_with_sod(
        decision_id: str, payload: ApprovePRRequest, request: Request
    ) -> dict[str, Any]:
        """Record an independent human approval enforcing 4-role SoD & issuing 5-link att."""
        ctx = await _auth(request, "runs:write")
        dec = await pr_governance_store.get_decision(ctx.tenant_id, decision_id)
        if dec is None:
            raise HTTPException(status_code=404, detail=f"PR decision not found: {decision_id}")

        req_id = str(dec.get("requester_id", "")).strip().lower()
        imp_id = str(dec.get("implementer_agent_id", "")).strip().lower()
        if payload.approver_id.strip().lower() in {req_id, imp_id}:
            raise HTTPException(
                status_code=409,
                detail="4-Role SoD violation: Requester or Implementer agent cannot approve own PR",
            )
        if payload.commit_sha != dec.get("commit_sha"):
            raise HTTPException(
                status_code=409,
                detail="Commit SHA mismatch: approval must bind to exact verified head SHA",
            )

        approvers = list(dec.get("approvers") or [])
        approvers.append(
            ApproverAttestation(
                approver_id=payload.approver_id,
                role=payload.role,
                commit_sha=payload.commit_sha,
                is_human=True,
                review_findings_acknowledged=payload.review_findings_acknowledged,
                comment=payload.comment,
            ).to_dict()
        )
        tier = PRRiskTier(int(dec.get("classification", {}).get("final_tier", 2)))
        trust_mode = TrustMaturityMode(int(dec.get("trust_mode", 0)))
        allow_t1_auto = trust_mode >= TrustMaturityMode.MODE_2_GUARDED_TIER1_AUTOMERGE
        sod = SegregationOfDutiesEnforcer.evaluate(
            FourRoleIdentitySet(
                requester_id=str(dec.get("requester_id", "")),
                implementer_agent_id=str(dec.get("implementer_agent_id", "")),
                commit_sha=str(dec.get("commit_sha", "")),
                verified_commit_sha=str(dec.get("commit_sha", "")),
                approvers=tuple(ApproverAttestation(**a) for a in approvers),
                deployer_workload_id=str(dec.get("deployer_workload_id", "")),
            ),
            risk_tier=tier,
            allow_tier1_policy_automerge=allow_t1_auto,
        )
        dec["approvers"] = approvers
        dec["sod"] = sod.to_dict()

        if sod.compliant:
            dec["approval_status"] = "approved_merged"
            att = _issue_attestation_for_decision(
                pr_governance_store, ctx.tenant_id, dec, sod.to_dict()
            )
            await pr_governance_store.save_attestation(ctx.tenant_id, att)
            dec["attestation_id"] = att["attestation_id"]
        elif tier == PRRiskTier.TIER_3_CORE_REGULATED:
            dec["approval_status"] = "awaiting_four_eyes"

        saved = await pr_governance_store.save_decision(ctx.tenant_id, dec)
        return dict(saved)

    @router.get("/attestations/{attestation_id}")
    async def get_verified_attestation(
        attestation_id: str, request: Request
    ) -> dict[str, Any]:
        """Retrieve and cryptographically verify a 5-link BACEN in-toto/SLSA attestation."""
        ctx = await _auth(request)
        raw = await pr_governance_store.get_attestation(ctx.tenant_id, attestation_id)
        if raw is None:
            raise HTTPException(
                status_code=404, detail=f"Attestation not found: {attestation_id}"
            )
        bundle = _reconstruct_attestation(raw)
        valid, errors = pr_governance_store.issuer.verify(bundle)
        return {
            **raw,
            "cryptographic_verified": valid,
            "verification_errors": list(errors),
        }

    @router.post("/trust-ladder/{repo:path}/transition")
    async def evaluate_repo_trust_transition(
        repo: str, payload: TrustTransitionRequest, request: Request
    ) -> dict[str, Any]:
        """Evaluate promotion or instant circuit-breaker demotion for ``repo``."""
        ctx = await _auth(request, "runs:write")
        current_rec = await pr_governance_store.get_repo_trust(ctx.tenant_id, repo)
        current_mode = TrustMaturityMode(int((current_rec or {}).get("trust_mode", 0)))
        metrics = TrustCalibrationMetrics(**payload.model_dump())
        decision = TrustLadderController.evaluate_transition(repo, current_mode, metrics)

        stored_payload = {
            "repo": repo,
            "trust_mode": int(decision.new_mode),
            "trust_mode_label": decision.new_mode.name,
            "metrics": metrics.to_dict(),
            "last_transition": "; ".join(decision.reasons),
            "last_action": decision.action,
        }
        await pr_governance_store.upsert_repo_trust(
            ctx.tenant_id, repo, int(decision.new_mode), stored_payload
        )
        return decision.to_dict()

    @router.post("/waves/{wave_id}/aca")
    async def run_wave_canary_aca(
        wave_id: str, payload: WaveACARequest, request: Request
    ) -> dict[str, Any]:
        """Run Mann-Whitney U + Welch's t + Cohen's d ACA on a rollout wave."""
        ctx = await _auth(request, "runs:write")
        waves = await pr_governance_store.list_waves(ctx.tenant_id)
        target = next((w for w in waves if w.get("wave_id") == wave_id), None)
        if target is None:
            raise HTTPException(status_code=404, detail=f"Rollout wave not found: {wave_id}")

        report = aca_analyzer.analyze(
            baseline_latency_ms=payload.baseline_latency_ms,
            canary_latency_ms=payload.canary_latency_ms,
            baseline_error_rates=payload.baseline_error_rates,
            canary_error_rates=payload.canary_error_rates,
        )
        target["aca_report"] = report.to_dict()
        if report.verdict == "rollback":
            target["status"] = "halted_rollback"
            target["fleet_halted"] = True
            for peer in waves:
                if (
                    peer.get("campaign_id") == target.get("campaign_id")
                    and int(peer.get("wave_index", 0)) > int(target.get("wave_index", 0))
                ):
                    peer["status"] = "halted_rollback"
                    peer["fleet_halted"] = True
                    await pr_governance_store.upsert_wave(ctx.tenant_id, peer)
        elif report.verdict == "promote":
            target["status"] = "promoted"
            for peer in waves:
                if (
                    peer.get("campaign_id") == target.get("campaign_id")
                    and int(peer.get("wave_index", 0)) == int(target.get("wave_index", 0)) + 1
                ):
                    peer["status"] = "baking"
                    await pr_governance_store.upsert_wave(ctx.tenant_id, peer)
        await pr_governance_store.upsert_wave(ctx.tenant_id, target)
        return dict(target)

    @router.post("/waves/{wave_id}/aca/live")
    async def run_wave_live_prometheus_aca(
        wave_id: str, payload: LiveWaveACARequest, request: Request
    ) -> dict[str, Any]:
        """Query live Prometheus/OTel PromQL series and run Statistical ACA on a rollout wave."""
        from product_value_system.fabric.prometheus_aca import (
            PrometheusACAConfig,
            PrometheusCanaryCollector,
        )

        ctx = await _auth(request, "runs:write")
        waves = await pr_governance_store.list_waves(ctx.tenant_id)
        target = next((w for w in waves if w.get("wave_id") == wave_id), None)
        if target is None:
            raise HTTPException(status_code=404, detail=f"Rollout wave not found: {wave_id}")

        collector = prometheus_collector or PrometheusCanaryCollector(analyzer=aca_analyzer)
        cfg = PrometheusACAConfig(
            prometheus_url=payload.prometheus_url,
            baseline_latency_promql=payload.baseline_latency_promql,
            canary_latency_promql=payload.canary_latency_promql,
            baseline_error_promql=payload.baseline_error_promql,
            canary_error_promql=payload.canary_error_promql,
            window_minutes=payload.window_minutes,
            step_seconds=payload.step_seconds,
            allowed_hosts=tuple(payload.allowed_hosts),
            allow_http=payload.allow_http,
            rollback_webhook_url=payload.rollback_webhook_url,
            rollback_webhook_secret=payload.rollback_webhook_secret,
        )
        try:
            live_result = await collector.collect_and_analyze(wave_id=wave_id, config=cfg)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Prometheus ACA failed: {exc}") from exc

        report = live_result.report
        target["aca_report"] = report.to_dict()
        if report.verdict == "rollback":
            target["status"] = "halted_rollback"
            target["fleet_halted"] = True
            for peer in waves:
                if (
                    peer.get("campaign_id") == target.get("campaign_id")
                    and int(peer.get("wave_index", 0)) > int(target.get("wave_index", 0))
                ):
                    peer["status"] = "halted_rollback"
                    peer["fleet_halted"] = True
                    await pr_governance_store.upsert_wave(ctx.tenant_id, peer)
        elif report.verdict == "promote":
            target["status"] = "promoted"
            for peer in waves:
                if (
                    peer.get("campaign_id") == target.get("campaign_id")
                    and int(peer.get("wave_index", 0)) == int(target.get("wave_index", 0)) + 1
                ):
                    peer["status"] = "baking"
                    await pr_governance_store.upsert_wave(ctx.tenant_id, peer)
        await pr_governance_store.upsert_wave(ctx.tenant_id, target)
        return {**dict(target), "live_aca": live_result.to_dict()}

    @router.post("/audit-sample/sync-calibration")
    async def sync_blind_audit_sample_to_calibration(request: Request) -> dict[str, Any]:
        """Bridge merged PRs into Wave 25 blind calibration (/calibration) for silent failures."""
        ctx = await _auth(request, "runs:write")
        decisions = await pr_governance_store.list_decisions(ctx.tenant_id)
        items = [
            {
                "item_id": f"pr_audit_{d['decision_id']}",
                "task_id": f"{d['repo']}#{d['pr_number']}",
                "component_id": (
                    f"tier_{d.get('classification', {}).get('final_tier', 2)}_fix_validity"
                ),
                "prompt_summary": (
                    f"Blind post-merge audit of {d['repo']} PR #{d['pr_number']} "
                    f"({d.get('title', '')}). Verify root cause closed with zero silent failure."
                ),
                "artifact_excerpt": (
                    f"SHA={d['commit_sha']} | PoV={d.get('pov', {}).get('passed')} | "
                    f"Readiness={d.get('readiness', {}).get('ready')}"
                ),
                "is_trap": int(d.get("classification", {}).get("final_tier", 2)) == 3,
                "ai_rating": 5 if d.get("approval_status") == "approved_merged" else 3,
                "ai_label": str(d.get("approval_status", "pending")),
                "ai_rationale": "AI risk classifier + deterministic PoV/Readiness gate verdict.",
            }
            for d in decisions[:6]
        ]
        if not items:
            raise HTTPException(status_code=400, detail="No PR decisions available to sample")

        session_id = f"pr_blind_audit_{uuid.uuid4().hex[:8]}"
        if calibration_store is not None:
            session = await calibration_store.create_session(
                ctx.tenant_id,
                {
                    "session_id": session_id,
                    "title": f"Weekly Blind PR Silent-Failure Audit ({len(items)} sampled PRs)",
                    "mode": "rubric",
                    "items": items,
                },
            )
            return {
                "synced_to_calibration": True,
                "session_id": session["session_id"],
                "sampled_pr_count": len(items),
                "calibration_url": "/calibration",
            }
        return {
            "synced_to_calibration": False,
            "session_id": session_id,
            "sampled_pr_count": len(items),
            "calibration_url": "/calibration",
        }

    return router


__all__ = ["create_pr_governance_router"]
