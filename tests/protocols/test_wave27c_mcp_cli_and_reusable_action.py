"""Tests for Wave 27C: Curated MCP Governance Tools, ``pvs pr-gov`` CLI & Reusable Action."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from product_value_system.api.app_factory import ProductionSettings, create_production_app
from product_value_system.api.auth import TenantContext
from product_value_system.cli.main import main as cli_main
from product_value_system.compliance.pr_attestation import PRAttestationIssuer
from product_value_system.compliance.signing import AuditSigner
from product_value_system.fabric.runtime_shield import RuntimeShieldController

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.asyncio
async def test_mcp_gateway_exposes_and_executes_4_curated_governance_tools() -> None:
    """MCPGateway registers 4 curated read-only governance tools discoverable & callable."""
    cfg = ProductionSettings(
        database_url=":memory:",
        api_keys={
            "k": TenantContext(
                tenant_id="tenant-bank",
                user_id="agent@bank.com",
                role="platform_admin",
                permissions=frozenset({"*"}),
            )
        },
        enable_protocols=True,
        enable_product_platform=True,
    )
    app = create_production_app(cfg)
    mcp = app.state.mcp_server
    assert mcp is not None

    # 1. Progressive discovery finds governance tools
    search_resp = await mcp.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "mcp.search_tools", "arguments": {"query": "pr_governance"}},
        }
    )
    search_text = search_resp["result"]["content"][0]["text"]
    assert "pvs.pr_governance.evaluate_readiness" in search_text
    assert "pvs.pr_governance.trust_mode" in search_text

    # 2. Call pvs.context.cross_repo_blast_radius
    blast_resp = await mcp.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "pvs.context.cross_repo_blast_radius",
                "arguments": {"repo": "bank/pix-core", "changed_files": ["src/pix/auth.py"]},
            },
        }
    )
    blast_data = json.loads(blast_resp["result"]["content"][0]["text"])
    assert blast_data["repo"] == "bank/pix-core"
    assert "shared_lib_fanout" in blast_data

    # 3. Call pvs.pr_governance.evaluate_readiness (detects Tier-3 CWE-89 + missing checks)
    ready_resp = await mcp.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "pvs.pr_governance.evaluate_readiness",
                "arguments": {
                    "repo": "bank/pix-core",
                    "commit_sha": "abc1234567890",
                    "changed_files": ["src/pix/transfer.py"],
                    "changed_lines": 12,
                    "cwe_ids": ["CWE-89"],
                    "reported_checks": [],
                },
            },
        }
    )
    ready_data = json.loads(ready_resp["result"]["content"][0]["text"])
    assert ready_data["classification"]["final_tier"] == 3
    assert ready_data["readiness"]["ready"] is False

    # 4. Call pvs.pr_governance.trust_mode (safe default Mode 0 Observe-Only)
    trust_resp = await mcp.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "pvs.pr_governance.trust_mode",
                "arguments": {"repo": "bank/brand-new-service", "tenant_id": "tenant-bank"},
            },
        }
    )
    trust_data = json.loads(trust_resp["result"]["content"][0]["text"])
    assert trust_data["trust_mode"] == 0
    assert trust_data["tier3_four_eyes_mandatory"] is True

    # 5. Call pvs.eval.open_outcome_verify (Wave 25 EverydayBench bridge)
    eval_resp = await mcp.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "pvs.eval.open_outcome_verify",
                "arguments": {
                    "task_id": "pdlc_bacen_lgpd_01",
                    "deliverable": {"summary": "Incomplete stub"},
                },
            },
        }
    )
    eval_data = json.loads(eval_resp["result"]["content"][0]["text"])
    assert "overall_score" in eval_data
    assert "passed" in eval_data


def test_cli_pr_gov_all_4_subcommands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """``pvs pr-gov`` executes triage-sarif, check-readiness, verify-attestation, export-shield."""
    # 1. triage-sarif
    sarif_file = tmp_path / "scan.sarif.json"
    sarif_file.write_text(
        json.dumps(
            {
                "version": "2.1.0",
                "runs": [
                    {
                        "tool": {"driver": {"name": "Semgrep", "rules": []}},
                        "results": [
                            {
                                "ruleId": "CWE-89",
                                "level": "error",
                                "message": {"text": "SQLi"},
                                "locations": [
                                    {
                                        "physicalLocation": {
                                            "artifactLocation": {"uri": "src/pix/pay.py"},
                                            "region": {"startLine": 12},
                                        }
                                    }
                                ],
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    rc1 = cli_main(
        ["pr-gov", "triage-sarif", str(sarif_file), "--repo", "bank/pix-core", "--json"]
    )
    assert rc1 == 0
    out1 = json.loads(capsys.readouterr().out)
    assert out1["total_findings"] == 1

    # 2. check-readiness (observe_only returns 0; enforced returns 6 when checks fail)
    diff_file = tmp_path / "pr.diff"
    diff_file.write_text(
        "diff --git a/tests/test_pay.py b/tests/test_pay.py\n"
        "--- a/tests/test_pay.py\n"
        "+++ b/tests/test_pay.py\n"
        "+@pytest.mark.skip(reason='flaky')\n",
        encoding="utf-8",
    )
    checks_file = tmp_path / "checks.json"
    checks_file.write_text(
        json.dumps([{"name": "unit-tests", "status": "passed", "commit_sha": "deadbeef01"}]),
        encoding="utf-8",
    )
    rc_obs = cli_main(
        [
            "pr-gov",
            "check-readiness",
            "--repo",
            "bank/pix-core",
            "--commit-sha",
            "deadbeef01",
            "--diff",
            str(diff_file),
            "--checks",
            str(checks_file),
            "--mode",
            "observe_only",
            "--json",
        ]
    )
    assert rc_obs == 0
    out_obs = json.loads(capsys.readouterr().out)
    assert out_obs["passed"] is False

    rc_enf = cli_main(
        [
            "pr-gov",
            "check-readiness",
            "--repo",
            "bank/pix-core",
            "--commit-sha",
            "deadbeef01",
            "--diff",
            str(diff_file),
            "--checks",
            str(checks_file),
            "--mode",
            "enforced",
            "--json",
        ]
    )
    assert rc_enf == 6
    capsys.readouterr()

    # 3. verify-attestation (valid -> 0; tampered -> 6)
    secret = "pvs-cli-attestation-test-key-32bytes!"
    monkeypatch.setenv("PVS_TEST_ATT_KEY", secret)
    issuer = PRAttestationIssuer(signer=AuditSigner(secret.encode("utf-8")))
    bundle = issuer.issue(
        tenant_id="tenant-bank",
        repo="bank/pix-core",
        pr_number=42,
        commit_sha="deadbeef01",
        intention={"risk_tier": 2},
        provenance={"requester_id": "req", "implementer_agent_id": "spiffe://agent"},
        verification={"commit_sha": "deadbeef01", "pov_passed": True},
        approval={"commit_sha": "deadbeef01", "sod_compliant": True},
        release={"commit_sha": "deadbeef01", "deployer_workload_id": "spiffe://ci"},
    )
    att_file = tmp_path / "attestation.json"
    att_file.write_text(json.dumps(bundle.to_dict()), encoding="utf-8")
    rc_att = cli_main(
        [
            "pr-gov",
            "verify-attestation",
            str(att_file),
            "--secret-env",
            "PVS_TEST_ATT_KEY",
            "--json",
        ]
    )
    assert rc_att == 0
    assert json.loads(capsys.readouterr().out)["verified"] is True

    # Tamper 1 field -> must fail-closed with exit code 6
    tampered: dict[str, Any] = bundle.to_dict()
    tampered["in_toto_statement"]["predicate"]["links"]["4_approval"]["sod_compliant"] = False
    att_file.write_text(json.dumps(tampered), encoding="utf-8")
    rc_bad = cli_main(
        [
            "pr-gov",
            "verify-attestation",
            str(att_file),
            "--secret-env",
            "PVS_TEST_ATT_KEY",
            "--json",
        ]
    )
    assert rc_bad == 6
    capsys.readouterr()

    # 4. export-shield
    shield = RuntimeShieldController().create_shield(
        tenant_id="tenant-bank",
        finding_id="f-1",
        repo="bank/pix-core",
        service_name="pix-core",
        technology="ebpf_tetragon",
        rule_spec={"block_syscall": "execve"},
    )
    sh_file = tmp_path / "shield.json"
    sh_file.write_text(json.dumps(shield.to_dict()), encoding="utf-8")
    out_yaml = tmp_path / "shield.tetragon.yaml"
    rc_sh = cli_main(
        [
            "pr-gov",
            "export-shield",
            str(sh_file),
            "--format",
            "tetragon",
            "--output",
            str(out_yaml),
            "--json",
        ]
    )
    assert rc_sh == 0
    assert out_yaml.is_file()
    assert "kind: TracingPolicy" in out_yaml.read_text(encoding="utf-8")


def test_reusable_github_action_workflow_contract() -> None:
    """Reusable PR Governance workflow uses SHA-pinned actions and Mode 0 safe default."""
    wf_path = REPO_ROOT / ".github" / "workflows" / "pvs-pr-governance-reusable.yml"
    assert wf_path.is_file()
    doc = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
    on_block = doc.get(True) or doc.get("on")
    assert "workflow_call" in on_block
    assert on_block["workflow_call"]["inputs"]["mode"]["default"] == "observe_only"
    assert doc["permissions"] == {"contents": "read"}

    sha_re = re.compile(r"^[^@]+@[0-9a-f]{40}$")
    for job in doc["jobs"].values():
        for step in job.get("steps", []):
            uses = step.get("uses")
            if uses:
                assert sha_re.match(uses), f"Action not 40-char SHA-pinned: {uses}"
