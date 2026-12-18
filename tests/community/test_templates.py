"""Validation tests for GitHub issue/PR templates and community workflows (W8-05)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
ISSUE_DIR = REPO_ROOT / ".github" / "ISSUE_TEMPLATE"


@pytest.mark.parametrize(
    "filename",
    [
        "bug_report.yml",
        "feature_request.yml",
        "documentation.yml",
        "performance.yml",
    ],
)
def test_yaml_issue_forms_are_valid_with_required_fields(filename: str) -> None:
    """Every YAML issue form parses cleanly and enforces required input fields."""
    path = ISSUE_DIR / filename
    assert path.exists(), f"Missing issue template: {filename}"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    for key in ("name", "description", "title", "labels", "body"):
        assert key in data, f"{filename} missing top-level key: {key}"
    assert isinstance(data["body"], list) and len(data["body"]) >= 3
    has_required = any(
        isinstance(item, dict) and item.get("validations", {}).get("required") is True
        for item in data["body"]
    )
    assert has_required, f"{filename} must validate at least one required field"


def test_at_least_five_issue_templates_and_config_exist() -> None:
    """Repository provides >= 5 issue templates plus config.yml with private security link."""
    templates = [
        p for p in ISSUE_DIR.iterdir() if p.is_file() and p.name != "config.yml"
    ]
    assert len(templates) >= 5, f"Expected >= 5 issue templates, found {len(templates)}"

    cfg = yaml.safe_load((ISSUE_DIR / "config.yml").read_text(encoding="utf-8"))
    assert cfg["blank_issues_enabled"] is False
    links = cfg.get("contact_links", [])
    assert any("security/advisories" in str(link.get("url", "")) for link in links)
    assert any("discussions" in str(link.get("url", "")) for link in links)


def test_pull_request_template_includes_required_sections() -> None:
    """PR template includes summary, verification, checklist, and breaking changes."""
    pr_path = REPO_ROOT / ".github" / "PULL_REQUEST_TEMPLATE.md"
    assert pr_path.exists()
    text = pr_path.read_text(encoding="utf-8")
    for required in (
        "## Summary",
        "## Type of Change",
        "## Verification & Testing",
        "## Quality Checklist",
        "## Breaking Changes",
        "CONTRIBUTING.md",
        "CHANGELOG.md",
    ):
        assert required in text, f"PR template missing: {required}"


@pytest.mark.parametrize(
    "workflow",
    [
        "stale.yml",
        "greet-new-contributors.yml",
        "community-health.yml",
    ],
)
def test_community_github_workflows_are_valid_yaml(workflow: str) -> None:
    """Community automation workflows parse cleanly and define least-privilege permissions."""
    wf_path = REPO_ROOT / ".github" / "workflows" / workflow
    assert wf_path.exists(), f"Missing workflow: {workflow}"
    data = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    assert "permissions" in data
    assert "jobs" in data
