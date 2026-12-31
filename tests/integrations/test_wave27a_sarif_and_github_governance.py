"""Tests for Wave 27A: SARIF 2.1.0 + CycloneDX VEX Ingestor & Live GitHub PR Governance Webhook."""

from __future__ import annotations

import json
from typing import Any

from fastapi.testclient import TestClient

from product_value_system.api.app_factory import ProductionSettings, create_production_app
from product_value_system.api.auth import TenantContext
from product_value_system.fabric.pov_and_readiness import DEFAULT_EXPECTED_CHECKS_BY_TIER
from product_value_system.integrations.github_pr_triage import sign_github_payload
from product_value_system.integrations.sarif_ingestor import (
    parse_cyclonedx_vex,
    triage_sarif_document,
)


class _StubGitHubApp:
    """In-memory spy recording Check Runs and PR comments published by the webhook."""

    def __init__(self) -> None:
        self.check_runs: list[dict[str, Any]] = []
        self.comments: list[dict[str, Any]] = []

    async def create_check_run(self, **kwargs: Any) -> dict[str, Any]:
        self.check_runs.append(dict(kwargs))
        return {"id": len(self.check_runs), **kwargs}

    async def post_pr_comment(self, **kwargs: Any) -> dict[str, Any]:
        self.comments.append(dict(kwargs))
        return {"id": len(self.comments), **kwargs}


def _sample_sarif() -> dict[str, Any]:
    return {
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "CodeQL",
                        "rules": [
                            {
                                "id": "py/sql-injection",
                                "properties": {
                                    "tags": ["security", "external/cwe/cwe-89"],
                                    "security-severity": "9.3",
                                },
                            },
                            {
                                "id": "CVE-2026-41102",
                                "properties": {"security-severity": "7.5"},
                            },
                            {
                                "id": "cobol/legacy-copybook",
                                "properties": {"security-severity": "6.5"},
                            },
                        ],
                    }
                },
                "results": [
                    {
                        "ruleId": "py/sql-injection",
                        "level": "error",
                        "message": {"text": "SQL injection in pix/transfer.py (CVE-2026-99001)"},
                        "locations": [
                            {
                                "physicalLocation": {
                                    "artifactLocation": {"uri": "src/pix/transfer.py"},
                                    "region": {"startLine": 42},
                                }
                            }
                        ],
                    },
                    {
                        "ruleId": "CVE-2026-41102",
                        "level": "error",
                        "message": {"text": "Unused transitive library CVE-2026-41102"},
                        "locations": [
                            {
                                "physicalLocation": {
                                    "artifactLocation": {"uri": "src/reporting/unused.py"},
                                    "region": {"startLine": 10},
                                }
                            }
                        ],
                    },
                    {
                        "ruleId": "cobol/legacy-copybook",
                        "level": "warning",
                        "message": {"text": "Dynamic CALL statement in mainframe batch"},
                        "locations": [
                            {
                                "physicalLocation": {
                                    "artifactLocation": {"uri": "mainframe/STR001.cbl"},
                                    "region": {"startLine": 108},
                                }
                            }
                        ],
                    },
                    {
                        "ruleId": "py/sql-injection",
                        "level": "error",
                        "message": {"text": "Accepted suppressed false positive"},
                        "suppressions": [{"kind": "inSource", "status": "accepted"}],
                        "locations": [
                            {
                                "physicalLocation": {
                                    "artifactLocation": {"uri": "tests/fixture.py"},
                                    "region": {"startLine": 5},
                                }
                            }
                        ],
                    },
                ],
            }
        ],
    }


def _sample_vex() -> dict[str, Any]:
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "vulnerabilities": [
            {
                "id": "CVE-2026-41102",
                "analysis": {
                    "state": "not_affected",
                    "justification": "code_not_reachable",
                },
                "affects": [{"ref": "pkg:pypi/unused-lib@1.0.0"}],
            },
            {
                "id": "CVE-2026-99001",
                "analysis": {"state": "exploitable"},
            },
        ],
    }


def test_sarif_and_cyclonedx_vex_triage_funnel() -> None:
    """SARIF + VEX cuts unreachable noise to Tier 0, protects COBOL unanalyzed, flags KEV shield."""
    vex_map = parse_cyclonedx_vex(_sample_vex())
    assert vex_map["CVE-2026-41102"].state == "not_affected"

    report, summary = triage_sarif_document(
        _sample_sarif(),
        repo="bank/pix-gateway",
        team="payments",
        internet_exposed=False,
        vex_doc=_sample_vex(),
        kev_cves=["CVE-2026-99001"],
        epss_scores={"CVE-2026-41102": 0.01, "CVE-2026-99001": 0.94},
        runtime_loaded_paths=["src/pix/transfer.py"],
    )

    assert report.tool_names == ("CodeQL",)
    assert report.raw_result_count == 4
    assert report.skipped_suppressed == 1
    assert report.vex_overrides_applied == 2
    assert report.kev_hits == 1
    assert summary.total_findings == 3
    assert summary.tier0_deferred_count == 1
    assert summary.unanalyzed_count == 1
    assert summary.admitted_count == 1
    assert summary.runtime_shields_required == 1


def _build_test_client(
    *, github_app: _StubGitHubApp | None = None, secret: str = "whsec-wave27-test"
) -> TestClient:
    cfg = ProductionSettings(
        database_url=":memory:",
        api_keys={
            "test-api-key": TenantContext(
                tenant_id="tenant-bank",
                user_id="admin@bank.com",
                role="platform_admin",
                permissions=frozenset({"*"}),
            )
        },
        github_webhook_secret=secret,
        enable_product_platform=True,
        enable_integrations=True,
    )
    app = create_production_app(cfg, github_app_client=github_app)
    return TestClient(app)


def test_sarif_intake_api_endpoint_persists_and_stages_shield() -> None:
    """POST /api/v1/pr-governance/intake/sarif persists findings and stages runtime shields."""
    client = _build_test_client()
    headers = {"X-API-Key": "test-api-key", "X-Tenant-ID": "tenant-bank"}

    resp = client.post(
        "/api/v1/pr-governance/intake/sarif",
        headers=headers,
        json={
            "sarif": _sample_sarif(),
            "repo": "bank/pix-gateway",
            "team": "payments",
            "vex": _sample_vex(),
            "kev_cves": ["CVE-2026-99001"],
            "epss_scores": {"CVE-2026-41102": 0.01, "CVE-2026-99001": 0.94},
            "runtime_loaded_paths": ["src/pix/transfer.py"],
            "auto_stage_runtime_shields": True,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["sarif_report"]["skipped_suppressed"] == 1
    assert data["tier0_deferred_count"] == 1
    assert data["unanalyzed_count"] == 1
    assert data["admitted_count"] == 1
    assert len(data["staged_runtime_shields"]) == 1


def test_github_pr_governance_webhook_end_to_end_sod_and_check_runs() -> None:
    """Signed GitHub pull_request + pull_request_review webhooks run Tier-3 Four-Eyes SoD."""
    secret = "whsec-wave27-test"
    spy_gh = _StubGitHubApp()
    client = _build_test_client(github_app=spy_gh, secret=secret)

    # Promote repo out of Mode 0 so Check Run enforces action_required -> success
    auth_headers = {"X-API-Key": "test-api-key", "X-Tenant-ID": "tenant-bank"}
    promo = client.post(
        "/api/v1/pr-governance/trust-ladder/bank/pix-gateway/transition",
        headers=auth_headers,
        json={
            "days_in_current_mode": 35,
            "counterfactual_decisions_observed": 40,
            "human_agreement_rate": 0.92,
            "weighted_kappa": 0.81,
            "tricorder_effective_fp_rate": 0.04,
            "flaky_test_rate": 0.001,
            "revert_rate_per_1k": 1.0,
            "silent_failure_audit_rate": 0.01,
            "sev1_sev2_escaped_incidents": 0,
            "aca_canary_validated": True,
        },
    )
    assert promo.status_code == 200

    sha = "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2"
    pr_payload = {
        "action": "opened",
        "number": 701,
        "repository": {"full_name": "bank/pix-gateway"},
        "pull_request": {
            "number": 701,
            "title": "Fix CWE-89 SQL injection in pix/transfer.py",
            "body": "Remediates Mythos finding in Pix transfer path.",
            "user": {"login": "pvs-agent[bot]"},
            "head": {"sha": sha},
            "labels": [{"name": "security"}],
        },
        "files": [
            {
                "filename": "src/pix/transfer.py",
                "additions": 8,
                "deletions": 2,
                "patch": "+cursor.execute('SELECT 1 WHERE id = %s', (tx_id,))",
            }
        ],
        "pov": {
            "fails_pre_patch": True,
            "passes_post_patch": True,
            "existing_suite_green": True,
            "differential_fuzz_clean": True,
        },
        "reported_checks": [
            {
                "name": cname,
                "status": "passed",
                "commit_sha": sha,
                "tests_collected": 48,
            }
            for cname in DEFAULT_EXPECTED_CHECKS_BY_TIER[3]
        ],
    }
    raw_pr = json.dumps(pr_payload).encode("utf-8")
    sig_pr = sign_github_payload(raw_pr, secret)
    resp = client.post(
        "/api/v1/webhooks/github/pr-governance",
        content=raw_pr,
        headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": sig_pr,
            "X-GitHub-Event": "pull_request",
            "X-Tenant-ID": "tenant-bank",
        },
    )
    assert resp.status_code == 200, resp.text
    res = resp.json()
    assert res["accepted"] is True
    assert res["decision"]["classification"]["final_tier"] == 3
    assert res["decision"]["approval_status"] == "awaiting_four_eyes"
    assert res["check_run"]["conclusion"] == "action_required"
    assert res["check_run_published"] is True
    assert len(spy_gh.check_runs) == 1
    assert len(spy_gh.comments) == 1

    # Self-approval attempt by requester must be rejected by 4-Role SoD
    self_rev = {
        "action": "submitted",
        "repository": {"full_name": "bank/pix-gateway"},
        "pull_request": {"number": 701, "head": {"sha": sha}},
        "review": {
            "state": "approved",
            "commit_id": sha,
            "user": {"login": "campaign:pvs-agent[bot]"},
        },
    }
    raw_self = json.dumps(self_rev).encode("utf-8")
    resp_self = client.post(
        "/api/v1/webhooks/github/pr-governance",
        content=raw_self,
        headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": sign_github_payload(raw_self, secret),
            "X-GitHub-Event": "pull_request_review",
            "X-Tenant-ID": "tenant-bank",
        },
    )
    assert resp_self.status_code == 200
    assert resp_self.json()["accepted"] is False
    assert resp_self.json()["sod_violation"] is True

    # Two independent reviewers (Code Owner + AppSec) satisfy Tier-3 Four-Eyes & issue attestation
    for reviewer, role, expected_status in (
        ("ana.owner@bank.com", "code_owner", "awaiting_four_eyes"),
        ("carlos.appsec@bank.com", "appsec", "approved_merged"),
    ):
        rev_payload = {
            "action": "submitted",
            "repository": {"full_name": "bank/pix-gateway"},
            "pull_request": {"number": 701, "head": {"sha": sha}},
            "review": {
                "state": "approved",
                "commit_id": sha,
                "user": {"login": reviewer},
                "body": f"Verified by {role}",
            },
            "approver_role": role,
        }
        raw_rev = json.dumps(rev_payload).encode("utf-8")
        r = client.post(
            "/api/v1/webhooks/github/pr-governance",
            content=raw_rev,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": sign_github_payload(raw_rev, secret),
                "X-GitHub-Event": "pull_request_review",
                "X-Tenant-ID": "tenant-bank",
            },
        )
        assert r.status_code == 200, r.text
        assert r.json()["decision"]["approval_status"] == expected_status

    assert spy_gh.check_runs[-1]["conclusion"] == "success"
    assert r.json()["decision"]["attestation_id"] is not None
