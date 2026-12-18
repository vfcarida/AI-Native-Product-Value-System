"""Tests for DevX Rich ActionableError formatter and 55-entry catalog (W8-04)."""

from __future__ import annotations

import io
from pathlib import Path

from rich.console import Console

from product_value_system.devx.error_formatter import (
    DEVX_ERROR_TEMPLATES,
    ActionableError,
    AdapterAuthenticationError,
    create_devx_error,
    format_exception_rich,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_actionable_error_includes_remediation_context_and_docs() -> None:
    """ActionableError renders error code, context, numbered steps, and docs link."""
    err = ActionableError(
        message="Test failure with Unicode: ação 日本語",
        error_code="TEST_001",
        remediation_steps=["Step 1: run check", "Step 2: fix config"],
        documentation_link="docs/troubleshooting/index.md",
        context={"stage": "discovery", "attempt": 2},
    )
    rendered = str(err)
    assert "TEST_001" in rendered
    assert "ação 日本語" in rendered
    assert "stage: discovery" in rendered
    assert "1. Step 1: run check" in rendered
    assert "2. Step 2: fix config" in rendered
    assert "docs/troubleshooting/index.md" in rendered
    payload = err.to_dict()
    assert payload["error_code"] == "TEST_001"
    assert len(payload["remediation_steps"]) == 2


def test_adapter_authentication_error_includes_provider_env_and_runbook() -> None:
    """AdapterAuthenticationError formats provider-specific env check and runbook."""
    err = AdapterAuthenticationError("anthropic", original_error=RuntimeError("401 Unauthorized"))
    rendered = str(err)
    assert "AUTH_001" in rendered
    assert "ANTHROPIC_API_KEY" in rendered
    assert "401 Unauthorized" in rendered
    assert "adapter_authentication.md" in rendered


def test_devx_error_catalog_has_55_templates_and_all_doc_links_exist() -> None:
    """Catalog provides >= 50 templates with non-empty steps and valid repo doc links."""
    assert len(DEVX_ERROR_TEMPLATES) >= 55
    for code, tpl in DEVX_ERROR_TEMPLATES.items():
        assert tpl.error_code == code
        assert len(tpl.remediation_steps) >= 2
        doc_path = REPO_ROOT / tpl.documentation_link
        assert doc_path.exists(), f"{code} links to missing doc: {tpl.documentation_link}"


def test_create_devx_error_known_and_unknown_codes() -> None:
    """create_devx_error instantiates both registered and fallback ActionableError objects."""
    known = create_devx_error("SEC_001", detail="agent denied write", context={"role": "viewer"})
    assert known.error_code == "SEC_001"
    assert "agent denied write" in str(known)
    assert "role: viewer" in str(known)

    unknown = create_devx_error("CUSTOM_999", detail="unexpected local state")
    assert unknown.error_code == "CUSTOM_999"
    assert "pvs-diagnose" in str(unknown)


def test_format_exception_rich_wraps_generic_and_actionable_errors() -> None:
    """format_exception_rich enriches arbitrary exceptions using W8-02 RCA."""
    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False, width=100, color_system=None)

    out_generic = format_exception_rich(
        RuntimeError("RateLimitError: HTTP 429 Too Many Requests"),
        console=console,
    )
    assert "429" in out_generic
    assert "rate_limiting.md" in out_generic

    actionable = create_devx_error("CFG_001")
    out_act = format_exception_rich(actionable)
    assert "CFG_001" in out_act
