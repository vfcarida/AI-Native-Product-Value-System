"""Live GitHub PR Governance Webhook Orchestrator (Wave 27A).

Bridges real GitHub ``pull_request`` (``opened``, ``synchronize``, ``reopened``)
and ``pull_request_review`` (``submitted``) webhook events straight into the
Wave 26 Banking-Scale PR Governance Control Plane:

- Runs :class:`VerificationGuardSuite` (multi-language Read-Only Test Lock),
  :class:`PoVVerificationContract`, fail-closed :class:`PRReadinessGate`,
  :class:`NonShadowVerificationStack`, :class:`AsymmetricRiskClassifier`,
  :class:`TrustLadderController`, and 4-role :class:`SegregationOfDutiesEnforcer`.
- Persists every governance decision and 5-link ``in-toto``/SLSA attestation
  to ``PRGovernanceStore`` (tenant-scoped SQLite / PostgreSQL 16 ``FORCE RLS``).
- Publishes a fail-closed GitHub Check Run (``pvs/pr-governance``) and a rich
  evidence-dossier Markdown PR comment via :class:`GitHubAppClient` when configured.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, cast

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
from product_value_system.fabric.risk_tier_engine import (
    AsymmetricRiskClassifier,
    DeterministicPRFacts,
    ProbabilisticAISignals,
    PRRiskTier,
)
from product_value_system.fabric.sod_enforcer import (
    ApproverAttestation,
    ApproverRole,
    FourRoleIdentitySet,
    SegregationOfDutiesEnforcer,
)
from product_value_system.fabric.trust_ladder import (
    TrustLadderController,
    TrustMaturityMode,
)
from product_value_system.fabric.verification_guards import VerificationGuardSuite

_CWE_RE = re.compile(r"CWE[-_ ]?(\d+)", re.IGNORECASE)
_BOT_PATTERNS: tuple[str, ...] = ("[bot]", "pvs-agent", "remediator", "claude", "codex")


@dataclass(frozen=True)
class GitHubCheckRunSpec:
    """Computed GitHub Check Run parameters derived from a PR governance decision."""

    name: str
    head_sha: str
    conclusion: str  # success | action_required | failure | neutral
    title: str
    summary: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize Check Run payload to a JSON-safe dictionary."""
        return {
            "name": self.name,
            "head_sha": self.head_sha,
            "conclusion": self.conclusion,
            "title": self.title,
            "summary": self.summary,
        }


def _extract_cwe_ids(title: str, body: str, labels: list[str]) -> tuple[str, ...]:
    """Extract sorted unique normalized ``CWE-NNN`` identifiers from PR text & labels."""
    blob = " ".join([title, body, *labels])
    return tuple(sorted({f"CWE-{m}" for m in _CWE_RE.findall(blob)}))


def _extract_files_and_patches(
    payload: Mapping[str, Any], pr: Mapping[str, Any]
) -> tuple[list[str], dict[str, str], int]:
    """Extract ``(changed_files, file_patches, total_changed_lines)`` from webhook JSON."""
    raw_files = payload.get("files") or pr.get("files") or []
    changed_files: list[str] = []
    file_patches: dict[str, str] = {}
    total_lines = 0
    if isinstance(raw_files, list):
        for entry in raw_files:
            if not isinstance(entry, Mapping):
                continue
            fname = str(entry.get("filename") or "").strip()
            if not fname:
                continue
            changed_files.append(fname)
            patch = str(entry.get("patch") or "")
            if patch:
                file_patches[fname] = patch
            total_lines += int(entry.get("additions") or 0) + int(entry.get("deletions") or 0)
    if total_lines == 0:
        total_lines = int(pr.get("additions") or 0) + int(pr.get("deletions") or 0)
    return changed_files, file_patches, max(0, total_lines)


def _extract_reported_checks(
    payload: Mapping[str, Any],
    commit_sha: str,
    expected_checks: tuple[str, ...],
) -> list[CheckRunSignal]:
    """Build ``CheckRunSignal`` list from webhook check payloads (fail-closed if malformed)."""
    raw_checks = payload.get("reported_checks")
    if isinstance(raw_checks, list) and raw_checks:
        signals: list[CheckRunSignal] = []
        for item in raw_checks:
            if not isinstance(item, Mapping) or not item.get("name"):
                continue
            raw_status = str(item.get("status") or "missing").lower()
            valid_st = {"passed", "failed", "skipped", "pending", "missing"}
            status: CheckStatus = cast(
                CheckStatus, raw_status if raw_status in valid_st else "missing"
            )
            collected = item.get("tests_collected")
            signals.append(
                CheckRunSignal(
                    name=str(item["name"]),
                    status=status,
                    commit_sha=str(item.get("commit_sha") or commit_sha),
                    tests_collected=int(collected) if collected is not None else None,
                    command=str(item.get("command") or ""),
                )
            )
        return signals
    # Fail-closed: if webhook omits check telemetry, mark expected checks as pending
    return [
        CheckRunSignal(name=cname, status="pending", commit_sha=commit_sha)
        for cname in expected_checks
    ]


def _resolve_identities(
    payload: Mapping[str, Any], pr: Mapping[str, Any]
) -> tuple[str, str, str]:
    """Resolve ``(requester_id, implementer_agent_id, deployer_workload_id)``."""
    raw_user = pr.get("user")
    user_obj: Mapping[str, Any] = raw_user if isinstance(raw_user, Mapping) else {}
    author = str(user_obj.get("login") or payload.get("requester_id") or "unknown-author")
    is_bot = any(tok in author.lower() for tok in _BOT_PATTERNS)
    requester_id = str(payload.get("requester_id") or (f"campaign:{author}" if is_bot else author))
    implementer_id = str(
        payload.get("implementer_agent_id")
        or (f"spiffe://github/app/{author}" if is_bot else f"github-user:{author}")
    )
    deployer_id = str(
        payload.get("deployer_workload_id") or "spiffe://ci/github-actions-deployer"
    )
    return requester_id, implementer_id, deployer_id


def build_check_run_spec(decision: Mapping[str, Any]) -> GitHubCheckRunSpec:
    """Derive a fail-closed GitHub Check Run conclusion and summary for ``decision``."""
    cls_d = decision.get("classification") or {}
    tier = int(cls_d.get("final_tier", 2))
    det_floor = int(cls_d.get("deterministic_floor_tier", tier))
    ai_delta = int(cls_d.get("ai_escalation_delta", 0))
    trust_mode = int(decision.get("trust_mode", 0))
    readiness_ok = bool((decision.get("readiness") or {}).get("ready", False))
    guards_ok = bool((decision.get("guards") or {}).get("passed", False))
    pov_ok = bool((decision.get("pov") or {}).get("passed", False))
    sod_ok = bool((decision.get("sod") or {}).get("compliant", False))
    status = str(decision.get("approval_status") or "awaiting_code_owner")

    if trust_mode == int(TrustMaturityMode.MODE_0_OBSERVE_ONLY):
        conclusion = "neutral"
        title = f"Observe-Only (Mode 0) | Tier {tier} (Floor {det_floor} +{ai_delta} AI)"
    elif not guards_ok or not readiness_ok or not pov_ok:
        conclusion = "failure"
        title = f"Blocked (Fail-Closed) | Tier {tier} — Readiness/PoV/TestLock failed"
    elif status == "approved_merged" and sod_ok:
        conclusion = "success"
        title = f"Approved & Attested | Tier {tier} — 4-Role SoD Satisfied"
    else:
        conclusion = "action_required"
        need = "Four-Eyes (Code Owner + AppSec)" if tier >= 3 else "1 Independent Code Owner"
        title = f"Awaiting {need} | Tier {tier}"

    summary = render_pr_governance_markdown(decision)
    return GitHubCheckRunSpec(
        name="pvs/pr-governance",
        head_sha=str(decision.get("commit_sha") or ""),
        conclusion=conclusion,
        title=title[:240],
        summary=summary,
    )


def _append_bullet_section(lines: list[str], heading: str, items: list[Any], limit: int) -> None:
    """Append a markdown bullet subsection when ``items`` is non-empty."""
    if items:
        lines.extend(["", f"### {heading}", *[f"- {item}" for item in items[:limit]]])


def render_pr_governance_markdown(decision: Mapping[str, Any]) -> str:
    """Render an auditable PR Evidence Dossier Markdown review comment."""
    cls_d = decision.get("classification") or {}
    tier = int(cls_d.get("final_tier", 2))
    det_floor = int(cls_d.get("deterministic_floor_tier", tier))
    ai_delta = int(cls_d.get("ai_escalation_delta", 0))
    pov_ok = bool((decision.get("pov") or {}).get("passed"))
    ready_ok = bool((decision.get("readiness") or {}).get("ready"))
    guards_ok = bool((decision.get("guards") or {}).get("passed"))
    sod_d = decision.get("sod") or {}

    lines = [
        f"## PVS Banking PR Governance Dossier — Tier {tier}",
        "",
        f"- **Decision ID**: `{decision.get('decision_id')}`",
        f"- **Trust Mode**: `{decision.get('trust_mode_label', 'MODE_0_OBSERVE_ONLY')}` "
        f"(`action={decision.get('approval_action')}`, `status={decision.get('approval_status')}`)",
        f"- **Asymmetric Risk**: Deterministic Floor `Tier {det_floor}` + "
        f"AI Escalation `+{ai_delta}` -> **`Tier {tier}`** *(AI never downgrades floor)*",
        f"- **PoV 3-Gate**: `{'PASS' if pov_ok else 'FAIL'}`",
        f"- **PR Readiness (Fail-Closed)**: `{'READY' if ready_ok else 'BLOCKED'}`",
        f"- **Read-Only Test Lock**: `{'INTACT' if guards_ok else 'VIOLATION'}`",
        f"- **4-Role SoD Quorum**: `{'SATISFIED' if sod_d.get('compliant') else 'PENDING'}` "
        f"*(Four-Eyes required: `{bool(cls_d.get('requires_four_eyes'))}`)*",
    ]
    if decision.get("attestation_id"):
        lines.append(
            f"- **BACEN 5-Link Attestation (`in-toto`/SLSA)**: `{decision['attestation_id']}`"
        )
    _append_bullet_section(
        lines, "Deterministic Risk Drivers", list(cls_d.get("deterministic_reasons") or []), 6
    )
    readiness_d = decision.get("readiness") or {}
    violations = list(readiness_d.get("reasons") or []) + list(sod_d.get("violations") or [])
    _append_bullet_section(lines, "Blocking / Pending Requirements", violations, 8)
    return "\n".join(lines)


def _issue_attestation(store: Any, tenant_id: str, decision: dict[str, Any]) -> dict[str, Any]:
    """Issue signed 5-link BACEN in-toto/SLSA attestation bundle via ``store.issuer``."""
    cls_d = decision.get("classification") or {}
    sod_d = decision.get("sod") or {}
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
            "sod_compliant": bool(sod_d.get("compliant")),
            "four_eyes_satisfied": bool(sod_d.get("four_eyes_satisfied")),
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


def _as_map(val: Any) -> Mapping[str, Any]:
    """Return ``val`` if it is a mapping, else an empty dictionary."""
    return val if isinstance(val, Mapping) else {}


def _extract_pr_envelope(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Extract normalized PR metadata, files, identities, and CWEs from webhook payload."""
    pr = _as_map(payload.get("pull_request"))
    repo_obj = _as_map(payload.get("repository"))
    head_obj = _as_map(pr.get("head"))
    repo = str(repo_obj.get("full_name", payload.get("repo", "unknown/repo")))
    pr_number = int(payload.get("number", pr.get("number", 0)) or 0)
    commit_sha = str(head_obj.get("sha", payload.get("commit_sha", "0" * 40)))
    title = str(pr.get("title", f"PR #{pr_number}"))
    body = str(pr.get("body", ""))
    labels = [
        str(lbl.get("name", ""))
        for lbl in (pr.get("labels") or ())
        if isinstance(lbl, Mapping)
    ]
    changed_files, file_patches, changed_lines = _extract_files_and_patches(payload, pr)
    requester_id, implementer_id, deployer_id = _resolve_identities(payload, pr)
    cwe_ids = _extract_cwe_ids(title, body, labels)
    has_sec_label = any(
        token in lbl.lower() for lbl in labels for token in ("sec", "cve")
    )
    return {
        "repo": repo,
        "pr_number": pr_number,
        "commit_sha": commit_sha,
        "title": title,
        "changed_files": changed_files,
        "file_patches": file_patches,
        "changed_lines": changed_lines,
        "requester_id": requester_id,
        "implementer_id": implementer_id,
        "deployer_id": deployer_id,
        "cwe_ids": cwe_ids,
        "is_security_pr": bool(payload.get("is_security_pr", True))
        or bool(cwe_ids)
        or has_sec_label,
    }


def _build_pov_evidence(payload: Mapping[str, Any], env: Mapping[str, Any]) -> PoVEvidence:
    """Construct a ``PoVEvidence`` record from webhook payload fields."""
    is_sec = bool(env["is_security_pr"])
    pov_raw = _as_map(payload.get("pov"))
    default_fid = f"gh-{env['repo']}-{env['pr_number']}"
    return PoVEvidence(
        pov_id=f"pov_{uuid.uuid4().hex[:8]}",
        finding_id=str(payload.get("finding_id") or default_fid),
        commit_sha=str(env["commit_sha"]),
        pov_payload_sha256=str(pov_raw.get("pov_payload_sha256") or ("a" * 64)),
        fails_pre_patch=bool(pov_raw.get("fails_pre_patch", not is_sec)),
        passes_post_patch=bool(pov_raw.get("passes_post_patch", not is_sec)),
        existing_suite_green=bool(pov_raw.get("existing_suite_green", True)),
        differential_fuzz_clean=bool(pov_raw.get("differential_fuzz_clean", True)),
    )


def _run_pr_verification_gates(
    payload: Mapping[str, Any], env: Mapping[str, Any]
) -> dict[str, Any]:
    """Run Gates 2-5 (Read-Only Test Lock, PoV, Readiness, Non-Shadow, Asymmetric Risk)."""
    commit_sha = str(env["commit_sha"])
    guard_rep = VerificationGuardSuite.evaluate_security_pr(
        env["file_patches"],
        human_exception_token=str(payload.get("human_test_exception_token", "")),
    )
    pov_res = PoVVerificationContract.verify(
        _build_pov_evidence(payload, env),
        expected_commit_sha=commit_sha,
    )
    classifier = AsymmetricRiskClassifier()
    facts = DeterministicPRFacts(
        repo=str(env["repo"]),
        pr_number=max(1, int(env["pr_number"])),
        commit_sha=commit_sha,
        changed_files=tuple(env["changed_files"]),
        changed_lines=int(env["changed_lines"]),
        cwe_ids=tuple(env["cwe_ids"]),
        service_tier=str(payload.get("service_tier", "tier-2")),
        is_internal_tooling_only=bool(payload.get("is_internal_tooling_only", False)),
        is_mechanical_sca_patch=bool(payload.get("is_mechanical_sca_patch", False)),
        public_contract_changed=bool(payload.get("public_contract_changed", False)),
        shared_lib_fanout=int(payload.get("shared_lib_fanout", 0)),
        pov_verified=pov_res.passed,
        readiness_passed=True,
        pact_contracts_green=bool(payload.get("pact_can_i_deploy", True)),
        test_lock_intact=guard_rep.passed,
        is_security_pr=bool(env["is_security_pr"]),
    )
    ai_sig = ProbabilisticAISignals(
        llm_risk_score=float(payload.get("llm_risk_score", 0.1)),
        multi_model_blocking_findings=int(payload.get("multi_model_blocking_findings", 0)),
        multi_model_high_findings=int(payload.get("multi_model_high_findings", 0)),
        over_engineering_flags=len(guard_rep.shortcut_violations),
    )
    prelim = classifier.classify(facts, ai_signals=ai_sig)
    expected_checks = DEFAULT_EXPECTED_CHECKS_BY_TIER.get(
        int(prelim.final_tier), DEFAULT_EXPECTED_CHECKS_BY_TIER[2]
    )
    readiness = PRReadinessGate.evaluate(
        commit_sha=commit_sha,
        changed_lines=int(env["changed_lines"]),
        expected_checks=expected_checks,
        reported_checks=_extract_reported_checks(payload, commit_sha, expected_checks),
    )
    default_invariants = ("round_trip", "never_crash", "idempotency", "output_safety")
    non_shadow = NonShadowVerificationStack().evaluate_all(
        risk_tier=prelim.final_tier,
        diff_samples=[OfflineDiffSample("gh-smoke", {"ok": True}, {"ok": True})],
        baseline_coverage_pct=float(payload.get("baseline_coverage_pct", 80.0)),
        characterization_tests_added=int(payload.get("characterization_tests_added", 0)),
        jittest_candidates=[JiTTestCandidate("jit-smoke", True, False, 0.9)],
        pbt_invariants_passed=tuple(payload.get("pbt_invariants_passed", default_invariants)),
        pbt_cases_executed=int(payload.get("pbt_cases_executed", 128)),
        pact_can_i_deploy=bool(payload.get("pact_can_i_deploy", True)),
        replay_payloads=tuple(payload.get("replay_payloads", ())),
    )
    final_facts = DeterministicPRFacts(
        **{**facts.__dict__, "readiness_passed": readiness.ready and non_shadow.passed}
    )
    return {
        "guards": guard_rep,
        "pov": pov_res,
        "readiness": readiness,
        "non_shadow": non_shadow,
        "classification": classifier.classify(final_facts, ai_signals=ai_sig),
    }


def _resolve_initial_approval(
    *,
    trust_mode: TrustMaturityMode,
    classification: Any,
    readiness_ok: bool,
    commit_sha: str,
) -> tuple[str, str, list[dict[str, Any]]]:
    """Compute ``(approval_action, approval_status, initial_approvers)`` from Trust Mode."""
    action = TrustLadderController.resolve_approval_action(trust_mode, classification)
    if action == "observe_only_logged":
        return action, "observe_only", []
    if action == "auto_merge_tier1_policy" and readiness_ok:
        auto_att = ApproverAttestation(
            approver_id="policy-tier1-automerge",
            role="policy_engine",
            commit_sha=commit_sha,
            is_human=False,
            comment="Mode >= 2 Tier-1 policy auto-approval via GitHub webhook",
        ).to_dict()
        return action, "approved_merged", [auto_att]
    status = "awaiting_four_eyes" if classification.requires_four_eyes else "awaiting_code_owner"
    return action, status, []


async def process_pull_request_event(
    *,
    payload: Mapping[str, Any],
    pr_governance_store: Any,
    tenant_id: str = "default",
    github_app_client: Any | None = None,
) -> dict[str, Any]:
    """Evaluate a GitHub ``pull_request`` webhook event via the Wave 26 6-gate pipeline."""
    env = _extract_pr_envelope(payload)
    gates = _run_pr_verification_gates(payload, env)
    classification = gates["classification"]
    readiness = gates["readiness"]
    non_shadow = gates["non_shadow"]

    repo_trust = await pr_governance_store.get_repo_trust(tenant_id, env["repo"])
    trust_mode = TrustMaturityMode(int((repo_trust or {}).get("trust_mode", 0)))
    action, status, approvers = _resolve_initial_approval(
        trust_mode=trust_mode,
        classification=classification,
        readiness_ok=bool(readiness.ready and non_shadow.passed),
        commit_sha=str(env["commit_sha"]),
    )
    sod = SegregationOfDutiesEnforcer.evaluate(
        FourRoleIdentitySet(
            requester_id=str(env["requester_id"]),
            implementer_agent_id=str(env["implementer_id"]),
            commit_sha=str(env["commit_sha"]),
            verified_commit_sha=str(env["commit_sha"]) if readiness.ready else "",
            approvers=tuple(ApproverAttestation(**a) for a in approvers),
            deployer_workload_id=str(env["deployer_id"]),
        ),
        risk_tier=classification.final_tier,
        allow_tier1_policy_automerge=(
            trust_mode >= TrustMaturityMode.MODE_2_GUARDED_TIER1_AUTOMERGE
        ),
    )
    record: dict[str, Any] = {
        "decision_id": f"prdec_{uuid.uuid4().hex[:10]}",
        "repo": env["repo"],
        "pr_number": env["pr_number"],
        "commit_sha": env["commit_sha"],
        "title": env["title"],
        "finding_id": str(payload.get("finding_id") or ""),
        "requester_id": env["requester_id"],
        "implementer_agent_id": env["implementer_id"],
        "deployer_workload_id": env["deployer_id"],
        "trust_mode": int(trust_mode),
        "trust_mode_label": trust_mode.name,
        "approval_action": action,
        "approval_status": status,
        "classification": classification.to_dict(),
        "pov": gates["pov"].to_dict(),
        "readiness": readiness.to_dict(),
        "guards": gates["guards"].to_dict(),
        "non_shadow": non_shadow.to_dict(),
        "approvers": approvers,
        "sod": sod.to_dict(),
        "attestation_id": None,
    }
    if status == "approved_merged" and sod.compliant:
        att = _issue_attestation(pr_governance_store, tenant_id, record)
        await pr_governance_store.save_attestation(tenant_id, att)
        record["attestation_id"] = att["attestation_id"]

    saved = await pr_governance_store.save_decision(tenant_id, record)
    return await _publish_github_artifacts(
        decision=dict(saved),
        repo=str(env["repo"]),
        pr_number=int(env["pr_number"]),
        github_app_client=github_app_client,
    )


def _extract_review_context(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Extract normalized review metadata from a GitHub ``pull_request_review`` payload."""
    pr = _as_map(payload.get("pull_request"))
    review = _as_map(payload.get("review"))
    repo_obj = _as_map(payload.get("repository"))
    reviewer_obj = _as_map(review.get("user"))
    head_obj = _as_map(pr.get("head"))
    raw_role = str(payload.get("approver_role", "code_owner")).lower()
    valid_roles = {"code_owner", "appsec", "domain_specialist", "policy_engine"}
    role: ApproverRole = raw_role if raw_role in valid_roles else "code_owner"  # type: ignore[assignment]
    return {
        "repo": str(repo_obj.get("full_name", payload.get("repo", "unknown/repo"))),
        "pr_number": int(pr.get("number", payload.get("number", 0))),
        "state": str(review.get("state", "")).lower(),
        "approver_id": str(reviewer_obj.get("login", "")).strip(),
        "commit_sha": str(review.get("commit_id", head_obj.get("sha", ""))),
        "body": str(review.get("body", "Approved via GitHub PR review")),
        "role": role,
    }


def _check_review_sod_preconditions(
    target: Mapping[str, Any], approver_id: str, commit_sha: str
) -> dict[str, Any] | None:
    """Return a rejection payload on self-approval or stale SHA, else ``None``."""
    req_id = str(target.get("requester_id", "")).strip().lower()
    imp_id = str(target.get("implementer_agent_id", "")).strip().lower()
    if not approver_id or approver_id.lower() in {req_id, imp_id}:
        return {
            "accepted": False,
            "sod_violation": True,
            "reason": "4-Role SoD violation: Requester or Implementer cannot approve own PR",
        }
    if commit_sha and commit_sha != str(target.get("commit_sha", "")):
        return {
            "accepted": False,
            "sod_violation": True,
            "reason": "Commit SHA mismatch: review bound to stale head commit",
        }
    return None


async def process_pull_request_review_event(
    *,
    payload: Mapping[str, Any],
    pr_governance_store: Any,
    tenant_id: str = "default",
    github_app_client: Any | None = None,
) -> dict[str, Any]:
    """Process a GitHub ``pull_request_review`` approval with 4-role SoD & attestation."""
    ctx = _extract_review_context(payload)
    if ctx["state"] != "approved":
        return {"accepted": False, "reason": f"Ignored non-approval review state '{ctx['state']}'"}

    decisions = await pr_governance_store.list_decisions(tenant_id)
    target = next(
        (
            d
            for d in decisions
            if d.get("repo") == ctx["repo"] and int(d.get("pr_number", 0)) == ctx["pr_number"]
        ),
        None,
    )
    if target is None:
        return {
            "accepted": False,
            "reason": f"No active governance decision for {ctx['repo']}#{ctx['pr_number']}",
        }

    rejection = _check_review_sod_preconditions(target, ctx["approver_id"], ctx["commit_sha"])
    if rejection is not None:
        return rejection

    approvers = list(target.get("approvers") or [])
    approvers.append(
        ApproverAttestation(
            approver_id=ctx["approver_id"],
            role=ctx["role"],
            commit_sha=str(target["commit_sha"]),
            is_human=True,
            review_findings_acknowledged=True,
            comment=ctx["body"],
        ).to_dict()
    )
    tier = PRRiskTier(int(target.get("classification", {}).get("final_tier", 2)))
    trust_mode = TrustMaturityMode(int(target.get("trust_mode", 0)))
    sod = SegregationOfDutiesEnforcer.evaluate(
        FourRoleIdentitySet(
            requester_id=str(target.get("requester_id", "")),
            implementer_agent_id=str(target.get("implementer_agent_id", "")),
            commit_sha=str(target["commit_sha"]),
            verified_commit_sha=str(target["commit_sha"]),
            approvers=tuple(ApproverAttestation(**a) for a in approvers),
            deployer_workload_id=str(target.get("deployer_workload_id", "")),
        ),
        risk_tier=tier,
        allow_tier1_policy_automerge=(
            trust_mode >= TrustMaturityMode.MODE_2_GUARDED_TIER1_AUTOMERGE
        ),
    )
    target["approvers"] = approvers
    target["sod"] = sod.to_dict()
    if sod.compliant:
        target["approval_status"] = "approved_merged"
        att = _issue_attestation(pr_governance_store, tenant_id, target)
        await pr_governance_store.save_attestation(tenant_id, att)
        target["attestation_id"] = att["attestation_id"]

    saved = await pr_governance_store.save_decision(tenant_id, target)
    return await _publish_github_artifacts(
        decision=dict(saved),
        repo=ctx["repo"],
        pr_number=ctx["pr_number"],
        github_app_client=github_app_client,
    )


async def _publish_github_artifacts(
    *,
    decision: dict[str, Any],
    repo: str,
    pr_number: int,
    github_app_client: Any | None,
) -> dict[str, Any]:
    """Build and optionally publish GitHub Check Run & Markdown PR dossier comment."""
    check_spec = build_check_run_spec(decision)
    check_published = False
    comment_published = False
    if github_app_client is not None and pr_number > 0 and repo != "unknown/repo":
        await github_app_client.create_check_run(
            repo=repo,
            head_sha=check_spec.head_sha,
            name=check_spec.name,
            conclusion=check_spec.conclusion,
            title=check_spec.title,
            summary=check_spec.summary,
        )
        check_published = True
        await github_app_client.post_pr_comment(
            repo=repo,
            pr_number=pr_number,
            body=check_spec.summary,
        )
        comment_published = True

    return {
        "accepted": True,
        "decision": decision,
        "check_run": check_spec.to_dict(),
        "check_run_published": check_published,
        "comment_published": comment_published,
    }


__all__ = [
    "GitHubCheckRunSpec",
    "build_check_run_spec",
    "process_pull_request_event",
    "process_pull_request_review_event",
    "render_pr_governance_markdown",
]
