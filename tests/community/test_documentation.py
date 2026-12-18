"""Tests verifying 100% GitHub Community Health files and OSS documentation (W8-05)."""

from __future__ import annotations

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_all_github_community_health_files_present() -> None:
    """All required GitHub Community Health standards files exist and are non-empty."""
    required_files = [
        "README.md",
        "LICENSE",
        "CONTRIBUTING.md",
        "CODE_OF_CONDUCT.md",
        "SECURITY.md",
        "CITATION.cff",
        ".zenodo.json",
        ".github/GOVERNANCE.md",
        ".github/SECURITY.md",
        ".github/FUNDING.yml",
        ".github/PULL_REQUEST_TEMPLATE.md",
        ".github/ISSUE_TEMPLATE/bug_report.yml",
        ".github/ISSUE_TEMPLATE/feature_request.yml",
        ".github/ISSUE_TEMPLATE/documentation.yml",
        ".github/ISSUE_TEMPLATE/performance.yml",
        ".github/ISSUE_TEMPLATE/config.yml",
    ]
    for rel in required_files:
        path = REPO_ROOT / rel
        assert path.exists(), f"Missing community health file: {rel}"
        assert path.stat().st_size > 20, f"Community health file unexpectedly empty: {rel}"


def test_contributing_and_code_of_conduct_standards() -> None:
    """CONTRIBUTING.md links W8-04 setup script and CoC adheres to Contributor Covenant 2.1."""
    contrib = (REPO_ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "./scripts/setup_dev_env.sh" in contrib
    assert "Conventional Commits" in contrib
    assert "check_quality_gates.py" in contrib
    assert "[org]" not in contrib

    coc = (REPO_ROOT / "CODE_OF_CONDUCT.md").read_text(encoding="utf-8")
    assert "Contributor Covenant" in coc
    assert "2.1" in coc
    assert "code_of_conduct_enforcement.md" in coc


def test_governance_defines_roles_voting_and_rfc_process() -> None:
    """.github/GOVERNANCE.md documents roles, lazy consensus, majority vote, and RFCs."""
    gov = (REPO_ROOT / ".github" / "GOVERNANCE.md").read_text(encoding="utf-8")
    for term in (
        "Contributors",
        "Committers",
        "Maintainers",
        "Lazy Consensus",
        "Majority Vote",
        "RFC",
        "Conflict Resolution",
    ):
        assert term in gov, f"GOVERNANCE.md missing section/term: {term}"


def test_funding_yml_valid() -> None:
    """.github/FUNDING.yml parses as valid YAML."""
    data = yaml.safe_load((REPO_ROOT / ".github" / "FUNDING.yml").read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    assert "github" in data


def test_community_and_maintainer_docs_complete() -> None:
    """All 7 community guides and 6 maintainer guides exist."""
    expected_docs = [
        "docs/community/index.md",
        "docs/community/communication.md",
        "docs/community/recognition.md",
        "docs/community/code_of_conduct_enforcement.md",
        "docs/community/faq.md",
        "docs/community/rfc_template.md",
        "docs/community/meeting_notes/README.md",
        "docs/maintainers/index.md",
        "docs/maintainers/review_guidelines.md",
        "docs/maintainers/release_process.md",
        "docs/maintainers/triage_guide.md",
        "docs/maintainers/onboarding.md",
        "docs/maintainers/security_response.md",
    ]
    for rel in expected_docs:
        path = REPO_ROOT / rel
        assert path.exists(), f"Missing documentation file: {rel}"
        assert path.stat().st_size > 100
