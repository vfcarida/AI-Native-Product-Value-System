"""Tests for the automated Root Cause Analysis (RCA) engine (W8-02)."""

from __future__ import annotations

import pytest

from product_value_system.diagnostics.health_checks.base import (
    HealthCheckCategory,
    HealthCheckResult,
    HealthCheckStatus,
)
from product_value_system.diagnostics.rca_engine import (
    RootCauseAnalyzer,
    TelemetrySnapshot,
)


def _make_check(
    name: str,
    category: HealthCheckCategory,
    status: HealthCheckStatus,
    message: str,
    remediation_hint: str | None = None,
) -> HealthCheckResult:
    return HealthCheckResult(
        name=name,
        category=category,
        status=status,
        message=message,
        remediation_hint=remediation_hint,
    )


def test_rca_registers_at_least_12_patterns() -> None:
    """RootCauseAnalyzer ships >= 12 production failure patterns."""
    analyzer = RootCauseAnalyzer()
    assert analyzer.pattern_count >= 12


def test_rca_returns_empty_when_all_checks_pass() -> None:
    """Passing or skipped checks produce zero root causes."""
    analyzer = RootCauseAnalyzer()
    results = [
        _make_check(
            "MockAdapterHealthCheck", HealthCheckCategory.ADAPTER, HealthCheckStatus.PASSED, "ok"
        ),
        _make_check(
            "SQLMigrationsCheck", HealthCheckCategory.DEPENDENCY, HealthCheckStatus.SKIPPED, "skip"
        ),
    ]
    assert analyzer.analyze(results) == []


def test_rca_identifies_authentication_failure_with_high_confidence() -> None:
    """Authentication failures yield >= 0.85 confidence and auth runbook link."""
    analyzer = RootCauseAnalyzer()
    failed = [
        _make_check(
            "AdapterAuthenticationCheck",
            HealthCheckCategory.ADAPTER,
            HealthCheckStatus.FAILED,
            "Anthropic API returned 401 Unauthorized: invalid API key",
        )
    ]
    causes = analyzer.analyze(failed)
    assert len(causes) >= 1
    top = causes[0]
    assert top.category == "authentication"
    assert top.confidence >= 0.90
    assert "adapter_authentication.md" in top.documentation_link
    assert top.to_dict()["pattern_id"] == "adapter_authentication_failure"


def test_rca_identifies_network_timeout_and_dns_tls_failures() -> None:
    """Network timeout and TLS failures map to distinct high-confidence causes."""
    analyzer = RootCauseAnalyzer()
    timeout_causes = analyzer.analyze(
        [
            _make_check(
                "ProxyConfigurationCheck",
                HealthCheckCategory.NETWORK,
                HealthCheckStatus.FAILED,
                "HTTPS_PROXY connection timed out",
            )
        ]
    )
    assert timeout_causes[0].pattern_id == "network_connectivity_timeout"
    assert timeout_causes[0].confidence >= 0.85

    tls_causes = analyzer.analyze(
        [
            _make_check(
                "TLSCertificateBundleCheck",
                HealthCheckCategory.NETWORK,
                HealthCheckStatus.FAILED,
                "SSL certificate_verify_failed on CA bundle",
            )
        ]
    )
    assert tls_causes[0].pattern_id == "dns_or_tls_failure"
    assert tls_causes[0].confidence >= 0.85


def test_rca_multi_failure_sorted_descending_by_confidence() -> None:
    """Multiple simultaneous failures return multiple ranked root causes sorted descending."""
    analyzer = RootCauseAnalyzer()
    failures = [
        _make_check(
            "AdapterAuthenticationCheck",
            HealthCheckCategory.ADAPTER,
            HealthCheckStatus.FAILED,
            "401 Unauthorized invalid API key",
        ),
        _make_check(
            "AnthropicKeyFormatCheck",
            HealthCheckCategory.ADAPTER,
            HealthCheckStatus.FAILED,
            "ANTHROPIC_API_KEY must start with sk-ant-",
        ),
        _make_check(
            "MemoryUsageCheck",
            HealthCheckCategory.PERFORMANCE,
            HealthCheckStatus.WARNING,
            "Memory utilization elevated (86%)",
        ),
        _make_check(
            "SQLMigrationsCheck",
            HealthCheckCategory.DEPENDENCY,
            HealthCheckStatus.FAILED,
            "PostgreSQL migration 009 missing",
        ),
    ]
    causes = analyzer.analyze(failures)
    assert len(causes) >= 3
    confidences = [c.confidence for c in causes]
    assert confidences == sorted(confidences, reverse=True)
    # Corroborated 2-check auth failure should outrank single warning
    assert causes[0].pattern_id == "adapter_authentication_failure"


def test_rca_handles_unclassified_check_with_fallback_root_cause() -> None:
    """Unknown check name with non-matching wording falls back cleanly."""
    analyzer = RootCauseAnalyzer()
    causes = analyzer.analyze(
        [
            _make_check(
                "CustomFluxCapacitorCheck",
                HealthCheckCategory.INTEGRATION,
                HealthCheckStatus.FAILED,
                "Quantum flux capacitor oscillation drift detected",
                remediation_hint="Recalibrate flux capacitor to 1.21 GW",
            )
        ]
    )
    assert len(causes) == 1
    assert causes[0].pattern_id == "unclassified_diagnostic_anomaly"
    assert causes[0].confidence >= 0.80
    assert "Recalibrate flux capacitor" in causes[0].remediation[0]


@pytest.mark.parametrize(
    ("error_text", "expected_pattern"),
    [
        ("LLMAdapterError: 401 Unauthorized invalid API key", "adapter_authentication_failure"),
        ("RateLimitError: HTTP 429 Too Many Requests retry-after 30s", "provider_rate_limiting"),
        ("httpx.ConnectTimeout: connection timed out via proxy", "network_connectivity_timeout"),
        ("ssl.SSLCertVerificationError: certificate verify_failed", "dns_or_tls_failure"),
        ("yaml.scanner.ScannerError: invalid YAML config schema", "configuration_or_schema_error"),
        ("Cedar PolicyEngine forbid: authorization denied", "security_policy_or_owasp_control"),
        ("gVisor runsc seccomp violation blocking ptrace", "zero_trust_sandbox_violation"),
        ("Container OOMKilled out of memory", "resource_or_memory_exhaustion"),
        (
            "SLO error budget burn rate exceeded 6x, p95 latency degraded",
            "latency_or_slo_budget_degradation",
        ),
        ("Saga compensation failed leaving partial rollback", "orchestration_or_saga_failure"),
        (
            "asyncpg.PostgresError: relation does not exist after migration",
            "database_or_migration_failure",
        ),
        ("ModuleNotFoundError: No module named 'anthropic'", "dependency_or_runtime_mismatch"),
    ],
)
def test_rca_error_message_classification_covers_all_12_patterns(
    error_text: str,
    expected_pattern: str,
) -> None:
    """Every canonical production failure mode is classified with >= 80% confidence."""
    analyzer = RootCauseAnalyzer()
    matches = analyzer.analyze_error_message(error_text)
    assert matches, f"No match for: {error_text}"
    assert matches[0].pattern_id == expected_pattern
    assert matches[0].confidence >= 0.80


def test_rca_error_message_empty_returns_empty() -> None:
    """Blank error string yields an empty list."""
    assert RootCauseAnalyzer().analyze_error_message("   ") == []


def test_rca_telemetry_correlates_falco_slo_429_memory_and_error_rate() -> None:
    """TelemetrySnapshot triggers high-confidence root causes across all telemetry alerts."""
    analyzer = RootCauseAnalyzer()
    snapshot = TelemetrySnapshot(
        error_rate=0.12,
        p95_latency_ms=7200.0,
        memory_usage_pct=91.5,
        slo_burn_rate=8.5,
        cache_hit_rate=0.22,
        rate_limit_429_count=19,
        falco_alert_count=3,
    )
    findings = analyzer.analyze_telemetry(snapshot)
    ids = {f.pattern_id for f in findings}
    assert "zero_trust_sandbox_violation" in ids
    assert "provider_rate_limiting" in ids
    assert "latency_or_slo_budget_degradation" in ids
    assert "resource_or_memory_exhaustion" in ids
    assert findings[0].confidence >= 0.90


def test_rca_telemetry_boosts_corroborated_check_confidence() -> None:
    """Combining a failed check with corroborating telemetry raises confidence."""
    analyzer = RootCauseAnalyzer()
    check = _make_check(
        "MemoryUsageCheck",
        HealthCheckCategory.PERFORMANCE,
        HealthCheckStatus.WARNING,
        "Memory utilization elevated (86%)",
    )
    without_tele = analyzer.analyze([check])[0].confidence
    with_tele = analyzer.analyze(
        [check],
        telemetry=TelemetrySnapshot(memory_usage_pct=92.0),
    )[0].confidence
    assert with_tele > without_tele
