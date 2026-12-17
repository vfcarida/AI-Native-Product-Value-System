"""Tests for RemediationEngine, 55-entry ActionableError catalog, and 20 runbooks (W8-02)."""

from __future__ import annotations

from pathlib import Path

import pytest

from product_value_system.adapters.model_adapter import (
    AuthenticationError,
    LLMAdapterError,
    ModelError,
    NetworkError,
    RateLimitError,
    StructuredOutputError,
)
from product_value_system.diagnostics.errors import (
    ACTIONABLE_ERROR_CATALOG,
    ActionableError,
    build_actionable_error,
    list_error_catalog,
    lookup_error_guidance,
)
from product_value_system.diagnostics.health_checks.base import (
    HealthCheckCategory,
    HealthCheckResult,
    HealthCheckStatus,
)
from product_value_system.diagnostics.remediation import RemediationEngine

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_remediation_engine_suggests_prioritized_plans() -> None:
    """RemediationEngine orders P0 critical issues before P1/P2 plans."""
    engine = RemediationEngine()
    results = [
        HealthCheckResult(
            name="MemoryUsageCheck",
            category=HealthCheckCategory.PERFORMANCE,
            status=HealthCheckStatus.WARNING,
            message="Memory utilization elevated (87%)",
        ),
        HealthCheckResult(
            name="AdapterAuthenticationCheck",
            category=HealthCheckCategory.ADAPTER,
            status=HealthCheckStatus.FAILED,
            message="401 Unauthorized invalid API key",
        ),
    ]
    plans = engine.suggest(results)
    assert len(plans) >= 2
    assert plans[0].priority == "P0"
    assert plans[0].issue_id == "adapter_authentication_failure"
    assert plans[0].steps
    assert plans[0].to_dict()["priority"] == "P0"


def test_remediation_engine_formats_actionable_guide_for_healthy_and_unhealthy() -> None:
    """format_actionable_guide handles both healthy and remediation-needed states."""
    engine = RemediationEngine()
    healthy = engine.format_actionable_guide([])
    assert "healthy" in healthy.lower()

    plans = engine.suggest_for_error("RateLimitError: 429 Too Many Requests")
    assert plans
    guide = engine.format_actionable_guide(plans)
    assert "Verify:" in guide
    assert "Runbook:" in guide


def test_remediation_engine_includes_uncovered_check_hint() -> None:
    """Individual failed check hints appear even if excluded from RCA overrides."""
    engine = RemediationEngine()
    custom = HealthCheckResult(
        name="CustomCheck",
        category=HealthCheckCategory.CONFIG,
        status=HealthCheckStatus.FAILED,
        message="Custom config missing",
        remediation_hint="Create custom.yaml",
    )
    plans = engine.suggest([custom], root_causes=[])
    assert len(plans) == 1
    assert plans[0].steps[0].command == "Create custom.yaml"


def test_actionable_error_catalog_has_55_entries_and_valid_runbook_links() -> None:
    """Catalog contains >= 50 entries and every documentation_link exists on disk."""
    entries = list_error_catalog()
    assert len(entries) >= 55
    assert len(ACTIONABLE_ERROR_CATALOG) == len(entries)
    for entry in entries:
        assert entry.remediation_hint.strip()
        target = REPO_ROOT / entry.documentation_link
        assert target.exists(), f"{entry.code} links to missing file: {entry.documentation_link}"


def test_build_actionable_error_and_serialization() -> None:
    """build_actionable_error builds structured ActionableError with remediation & cause."""
    cause = ValueError("expired token")
    err = build_actionable_error("PVS-AUTH-001", detail="anthropic", original_exception=cause)
    assert isinstance(err, ActionableError)
    rendered = str(err)
    assert "PVS-AUTH-001" in rendered
    assert "Remediation:" in rendered
    assert "ANTHROPIC_API_KEY" in rendered
    assert "ValueError: expired token" in rendered
    payload = err.to_dict()
    assert payload["error_code"] == "PVS-AUTH-001"
    assert payload["caused_by"] == "ValueError: expired token"

    unknown = build_actionable_error("PVS-UNKNOWN-999", detail="custom failure")
    assert unknown.error_code == "PVS-UNKNOWN-999"
    assert "pvs-diagnose" in unknown.remediation_hint


def test_lookup_error_guidance_matches_code_and_keywords() -> None:
    """lookup_error_guidance finds exact catalog code and keyword matches."""
    by_code = lookup_error_guidance("PVS-SEC-009")
    assert by_code and by_code[0].code == "PVS-SEC-009"

    by_kw = lookup_error_guidance("asyncpg connection pool exhausted on postgresql")
    assert by_kw and by_kw[0].code == "PVS-DB-001"

    assert lookup_error_guidance("") == []


def test_model_error_hierarchy_backward_compatible_and_actionable() -> None:
    """Enhanced ModelError subclasses preserve legacy behavior and add hints."""
    plain = ModelError("plain error message")
    assert str(plain) == "plain error message"
    assert plain.remediation_hint is None

    auth_err = AuthenticationError("anthropic", original_exception=RuntimeError("401"))
    assert isinstance(auth_err, LLMAdapterError)
    assert isinstance(auth_err, ModelError)
    assert "ANTHROPIC_API_KEY" in str(auth_err)
    assert "adapter_authentication.md" in str(auth_err)

    rate_num = RateLimitError(30.0)
    assert rate_num.retry_after_seconds == 30.0
    assert "30.0s" in str(rate_num)
    assert rate_num.remediation_hint is not None

    rate_str = RateLimitError("throttled", retry_after_seconds=12.0)
    assert rate_str.retry_after_seconds == 12.0
    assert "throttled" in str(rate_str)

    net_err = NetworkError("socket timed out")
    assert "pvs-diagnose --category=network" in str(net_err)

    struct_err = StructuredOutputError("invalid json", raw_output="{bad", attempts=3)
    assert struct_err.raw_output == "{bad"
    assert struct_err.attempts == 3
    assert struct_err.remediation_hint is not None


def test_twenty_sre_runbooks_exist_with_required_sections() -> None:
    """All 20 Google SRE runbooks exist and include required SRE sections."""
    runbook_dir = REPO_ROOT / "docs" / "troubleshooting" / "runbooks"
    runbooks = sorted(runbook_dir.glob("*.md"))
    assert len(runbooks) >= 20, f"Expected >= 20 runbooks, found {len(runbooks)}"

    required_headings = (
        "## Symptoms",
        "## Impact",
        "## Quick Diagnosis",
        "## Common Root Causes & Remediation",
        "## Verification & Prevention",
        "## Escalation",
    )
    for rb in runbooks:
        text = rb.read_text(encoding="utf-8")
        for heading in required_headings:
            assert heading in text, f"{rb.name} missing required heading: {heading}"
        assert "pvs-diagnose" in text or "pytest" in text, f"{rb.name} missing diagnostic command"


def test_troubleshooting_hub_guides_exist() -> None:
    """Troubleshooting index, quick reference, and emergency procedures exist."""
    base = REPO_ROOT / "docs" / "troubleshooting"
    for name in ("index.md", "quick_reference.md", "emergency_procedures.md"):
        assert (base / name).exists(), f"Missing {name}"


@pytest.mark.parametrize("code", ["PVS-AUTH-001", "PVS-NET-001", "PVS-SEC-001", "PVS-SLO-001"])
def test_spot_check_critical_error_codes(code: str) -> None:
    """Core critical error codes are present in catalog with remediation guidance."""
    assert code in ACTIONABLE_ERROR_CATALOG
    assert len(ACTIONABLE_ERROR_CATALOG[code].remediation_hint) > 30
