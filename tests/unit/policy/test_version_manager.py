"""Unit tests for PolicyVersionManager, 20-change accuracy matrix, and CLI gate (W5-03)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

from product_value_system.policy import (
    PolicyVersionManager,
    VersionChange,
    compute_next_version,
    observed_bump,
    parse_semver,
)

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[3]
REAL_POLICY = REPO_ROOT / "policies" / "agent_authorization.cedar"
REAL_GOLDEN = REPO_ROOT / "tests" / "policy" / "fixtures" / "golden_authorization_decisions.jsonl"
BASE_TEXT = REAL_POLICY.read_text(encoding="utf-8")


def _load_gate_module() -> Any:
    spec = importlib.util.spec_from_file_location(
        "check_policy_gates", REPO_ROOT / "scripts" / "check_policy_gates.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# 20 labeled Cedar policy mutations: 10 breaking (ALLOW->DENY) + 10 non-breaking (AR-2.5)
TWENTY_POLICY_MUTATIONS: list[tuple[str, str, bool]] = [
    (
        "break_01_tighten_iteration_to_5",
        BASE_TEXT.replace("context.iteration_count < 10", "context.iteration_count < 5"),
        True,
    ),
    (
        "break_02_tighten_iteration_to_1",
        BASE_TEXT.replace("context.iteration_count < 10", "context.iteration_count < 1"),
        True,
    ),
    (
        "break_03_remove_discovery_call",
        BASE_TEXT.replace(', ProductValueSystem::Action::"call"', ""),
        True,
    ),
    (
        "break_04_remove_spec_write",
        BASE_TEXT.replace(', ProductValueSystem::Action::"write"', ""),
        True,
    ),
    (
        "break_05_restrict_discovery_to_staging",
        BASE_TEXT.replace(
            'context.environment == "sandbox"', 'context.environment == "staging"', 1
        ),
        True,
    ),
    (
        "break_06_restrict_build_deploy_high_trust",
        BASE_TEXT.replace(
            "context.has_human_approval == true\n};",
            'context.has_human_approval == true && principal.trustLevel == "high"\n};',
            1,
        ),
        True,
    ),
    (
        "break_07_forbid_all_reads",
        BASE_TEXT
        + '\nforbid (principal, action == ProductValueSystem::Action::"read", resource);\n',
        True,
    ),
    (
        "break_08_forbid_all_external_api",
        BASE_TEXT
        + '\nforbid (principal, action == ProductValueSystem::Action::"call", '
        + 'resource in ProductValueSystem::Tool::"external_api");\n',
        True,
    ),
    (
        "break_09_forbid_arch_review_read",
        BASE_TEXT.replace(
            'principal in ProductValueSystem::AgentRole::"architecture_review",\n'
            '    action == ProductValueSystem::Action::"read"',
            'principal in ProductValueSystem::AgentRole::"nobody",\n'
            '    action == ProductValueSystem::Action::"read"',
        ),
        True,
    ),
    (
        "break_10_forbid_sec_review_read",
        BASE_TEXT.replace(
            'principal in ProductValueSystem::AgentRole::"security_review",\n'
            '    action == ProductValueSystem::Action::"read"',
            'principal in ProductValueSystem::AgentRole::"nobody",\n'
            '    action == ProductValueSystem::Action::"read"',
        ),
        True,
    ),
    ("safe_01_identical", BASE_TEXT, False),
    ("safe_02_comment_addition", BASE_TEXT + "\n// Documentation clarification comment\n", False),
    ("safe_03_whitespace_reformat", BASE_TEXT.replace(" == ", "   ==   "), False),
    (
        "safe_04_add_approve_permit_rule",
        BASE_TEXT
        + '\npermit (principal in ProductValueSystem::AgentRole::"unknown_role", '
        + 'action == ProductValueSystem::Action::"approve", resource);\n',
        False,
    ),
    (
        "safe_05_add_staging_deploy_permit",
        BASE_TEXT
        + '\npermit (principal in ProductValueSystem::AgentRole::"build", '
        + 'action == ProductValueSystem::Action::"deploy", '
        + 'resource in ProductValueSystem::Environment::"staging");\n',
        False,
    ),
    (
        "safe_06_relax_iteration_limit_to_20",
        BASE_TEXT.replace("context.iteration_count < 10", "context.iteration_count < 20"),
        False,
    ),
    (
        "safe_07_add_discovery_staging_rule",
        BASE_TEXT
        + '\npermit (principal in ProductValueSystem::AgentRole::"discovery", '
        + 'action == ProductValueSystem::Action::"query", '
        + 'resource in ProductValueSystem::Tool::"knowledge_base") '
        + 'when { context.environment == "staging" };\n',
        False,
    ),
    (
        "safe_08_add_spec_staging_rule",
        BASE_TEXT
        + '\npermit (principal in ProductValueSystem::AgentRole::"specification", '
        + 'action == ProductValueSystem::Action::"read", '
        + 'resource in ProductValueSystem::Tool::"spec_editor") '
        + 'when { context.environment == "staging" };\n',
        False,
    ),
    (
        "safe_09_add_unused_role_permit",
        BASE_TEXT
        + '\npermit (principal in ProductValueSystem::AgentRole::"power_user", '
        + "action, resource);\n",
        False,
    ),
    (
        "safe_10_add_policy_id_annotation",
        BASE_TEXT.replace("permit (", '@id("discovery_kb")\npermit (', 1),
        False,
    ),
]


@pytest.mark.parametrize(
    ("label", "mutated", "expect_breaking"),
    TWENTY_POLICY_MUTATIONS,
    ids=[row[0] for row in TWENTY_POLICY_MUTATIONS],
)
def test_twenty_scenario_breaking_change_accuracy_is_100_percent(
    label: str,
    mutated: str,
    expect_breaking: bool,
) -> None:
    mgr = PolicyVersionManager(REAL_POLICY, REAL_GOLDEN)
    report = mgr.detect_breaking_changes(BASE_TEXT, mutated)
    is_breaking = len(report.breaking_changes) > 0
    assert is_breaking is expect_breaking, f"Scenario {label}: {report.changelog}"
    if expect_breaking:
        assert report.recommended_bump == VersionChange.MAJOR
        assert mgr.recommend_version_bump(report) == VersionChange.MAJOR
    else:
        assert report.recommended_bump != VersionChange.MAJOR


def test_strict_privilege_escalation_flags_permissive_change_as_major() -> None:
    mgr = PolicyVersionManager(REAL_POLICY, REAL_GOLDEN)
    expanded = BASE_TEXT.replace("context.iteration_count < 10", "context.iteration_count < 20")
    normal = mgr.detect_breaking_changes(BASE_TEXT, expanded)
    strict = mgr.detect_breaking_changes(BASE_TEXT, expanded, strict_privilege_escalation=True)
    assert normal.recommended_bump == VersionChange.MINOR
    assert len(normal.permissive_changes) > 0
    assert strict.recommended_bump == VersionChange.MAJOR
    assert len(strict.breaking_changes) > 0


def test_get_current_version_and_missing_defaults_to_zero(tmp_path: Path) -> None:
    mgr = PolicyVersionManager(REAL_POLICY, REAL_GOLDEN)
    assert mgr.get_current_version() == "1.0.0"
    missing = tmp_path / "absent.cedar"
    assert mgr.get_current_version(missing) == "0.0.0"
    no_header = tmp_path / "plain.cedar"
    no_header.write_text("permit (principal, action, resource);", encoding="utf-8")
    assert mgr.get_current_version(no_header) == "0.0.0"


def test_bump_version_updates_existing_and_prepends_when_missing(tmp_path: Path) -> None:
    p1 = tmp_path / "p1.cedar"
    p1.write_text("// @version 1.2.3\npermit (principal, action, resource);\n", encoding="utf-8")
    mgr = PolicyVersionManager(p1, REAL_GOLDEN)
    assert mgr.bump_version(p1, VersionChange.PATCH) == "1.2.4"
    assert mgr.bump_version(p1, VersionChange.MINOR) == "1.3.0"
    assert mgr.bump_version(p1, VersionChange.MAJOR) == "2.0.0"
    assert mgr.bump_version(p1, VersionChange.NONE) == "2.0.0"
    assert "// @version 2.0.0" in p1.read_text(encoding="utf-8")

    p2 = tmp_path / "p2.cedar"
    p2.write_text("permit (principal, action, resource);\n", encoding="utf-8")
    assert mgr.bump_version(p2, VersionChange.MINOR) == "0.1.0"
    assert p2.read_text(encoding="utf-8").startswith("// @version 0.1.0\n")


def test_semver_helpers_validation_and_observed_bump() -> None:
    assert parse_semver("2.10.4") == (2, 10, 4)
    with pytest.raises(ValueError, match="Invalid semantic version"):
        parse_semver("1.2")
    assert compute_next_version("1.0.0", VersionChange.MAJOR) == "2.0.0"
    assert observed_bump("1.0.0", "1.0.0") == VersionChange.NONE
    assert observed_bump("2.0.0", "1.9.9") == VersionChange.NONE
    assert observed_bump("1.0.0", "1.0.1") == VersionChange.PATCH
    assert observed_bump("1.0.0", "1.1.0") == VersionChange.MINOR
    assert observed_bump("1.0.0", "2.0.0") == VersionChange.MAJOR


def test_check_version_compliance_blocks_insufficient_or_missing_header() -> None:
    mgr = PolicyVersionManager(REAL_POLICY, REAL_GOLDEN)
    breaking_no_bump = BASE_TEXT.replace(
        "context.iteration_count < 10", "context.iteration_count < 5"
    )
    ok_fail, msg_fail, report = mgr.check_version_compliance(BASE_TEXT, breaking_no_bump)
    assert ok_fail is False
    assert "MAJOR" in msg_fail
    assert report.to_dict()["recommended_bump"] == "major"

    breaking_bumped = breaking_no_bump.replace("// @version 1.0.0", "// @version 2.0.0")
    ok_pass, msg_pass, _ = mgr.check_version_compliance(BASE_TEXT, breaking_bumped)
    assert ok_pass is True
    assert "compliant" in msg_pass

    unversioned = BASE_TEXT.replace("// @version 1.0.0\n", "")
    ok_hdr, msg_hdr, _ = mgr.check_version_compliance(BASE_TEXT, unversioned)
    assert ok_hdr is False
    assert "missing required" in msg_hdr


def test_load_golden_requests_error_handling(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        PolicyVersionManager(REAL_POLICY, tmp_path / "missing.jsonl").load_golden_requests()

    bad_json = tmp_path / "bad.jsonl"
    bad_json.write_text("{not-json}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Malformed JSON"):
        PolicyVersionManager(REAL_POLICY, bad_json).load_golden_requests()

    missing_keys = tmp_path / "keys.jsonl"
    missing_keys.write_text(json.dumps({"id": "1"}) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="missing required keys"):
        PolicyVersionManager(REAL_POLICY, missing_keys).load_golden_requests()

    empty = tmp_path / "empty.jsonl"
    empty.write_text("\n  \n", encoding="utf-8")
    with pytest.raises(ValueError, match="empty"):
        PolicyVersionManager(REAL_POLICY, empty).detect_breaking_changes(BASE_TEXT, BASE_TEXT)


def test_get_policy_lineage_returns_git_entries_or_empty(tmp_path: Path) -> None:
    mgr = PolicyVersionManager(REAL_POLICY, REAL_GOLDEN)
    entries = mgr.get_policy_lineage(limit=3)
    assert isinstance(entries, list)
    assert PolicyVersionManager(tmp_path / "missing.cedar", REAL_GOLDEN).get_policy_lineage() == []


def test_recommend_version_bump_handles_minor_and_none() -> None:
    mgr = PolicyVersionManager(REAL_POLICY, REAL_GOLDEN)
    r_none = mgr.detect_breaking_changes(BASE_TEXT, BASE_TEXT)
    assert mgr.recommend_version_bump(r_none) == VersionChange.NONE
    r_minor = mgr.detect_breaking_changes(
        BASE_TEXT,
        BASE_TEXT
        + '\npermit (principal in ProductValueSystem::AgentRole::"power_user", '
        + "action, resource);\n",
    )
    assert mgr.recommend_version_bump(r_minor) == VersionChange.MINOR
    assert "No authorization decision changes" in r_none.changelog


def test_check_policy_gates_cli_passes_on_repository(tmp_path: Path) -> None:
    gate = _load_gate_module()
    out_dir = tmp_path / "reports"
    rc = gate.main(
        [
            "--policy-dir",
            str(REPO_ROOT / "policies"),
            "--policy-file",
            str(REAL_POLICY),
            "--golden-dataset",
            str(REAL_GOLDEN),
            "--min-coverage",
            "100",
            "--min-golden-size",
            "200",
            "--output-dir",
            str(out_dir),
        ]
    )
    assert rc == 0
    assert (out_dir / "policy-coverage.json").is_file()
    assert (out_dir / "index.html").is_file()
    assert (out_dir / "agent_authorization.cedar.annotated").is_file()


def test_check_policy_gates_cli_fails_on_small_golden_and_mismatch(tmp_path: Path) -> None:
    gate = _load_gate_module()
    tiny = tmp_path / "tiny.jsonl"
    first = json.loads(REAL_GOLDEN.read_text(encoding="utf-8").splitlines()[0])
    first["expected_decision"] = "DENY" if first["expected_decision"] == "ALLOW" else "ALLOW"
    tiny.write_text(json.dumps(first) + "\n", encoding="utf-8")

    rc_small = gate.main(
        [
            "--golden-dataset",
            str(tiny),
            "--min-golden-size",
            "200",
            "--output-dir",
            str(tmp_path / "r1"),
        ]
    )
    assert rc_small == 1
    rc_bad = gate.main(
        [
            "--golden-dataset",
            str(tiny),
            "--min-golden-size",
            "1",
            "--min-coverage",
            "100",
            "--output-dir",
            str(tmp_path / "r2"),
        ]
    )
    assert rc_bad == 1


def test_check_policy_gates_cli_base_ref_missing_file_is_ignored(tmp_path: Path) -> None:
    gate = _load_gate_module()
    rc = gate.main(
        [
            "--policy-dir",
            str(REPO_ROOT / "policies"),
            "--policy-file",
            str(REAL_POLICY),
            "--golden-dataset",
            str(REAL_GOLDEN),
            "--output-dir",
            str(tmp_path / "r3"),
            "--base-ref",
            "nonexistent-ref-xyz",
        ]
    )
    assert rc == 0
