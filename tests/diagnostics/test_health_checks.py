"""Unit and integration tests for all 54 diagnostic health checks (W8-02)."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest

from product_value_system.diagnostics.health_checks import (
    AdapterAuthenticationCheck,
    BaseHealthCheck,
    ConfigurationValidationCheck,
    DNSResolutionCheck,
    HealthCheckCategory,
    HealthCheckResult,
    HealthCheckStatus,
    MemoryUsageCheck,
    OWASPCompleteControlsCheck,
    PythonVersionCheck,
    build_health_checks,
    run_all_health_checks,
    run_all_health_checks_async,
)
from product_value_system.diagnostics.health_checks.adapter_checks import (
    AnthropicKeyFormatCheck,
    MockAdapterHealthCheck,
    OpenAIKeyFormatCheck,
)
from product_value_system.diagnostics.health_checks.config_checks import (
    HelmSecurityValuesCheck,
    _deep_merge,
)
from product_value_system.diagnostics.health_checks.network_checks import (
    NetworkEgressFilterCheck,
    ProxyConfigurationCheck,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


class _SlowCheck(BaseHealthCheck):
    """Test helper check that intentionally exceeds timeout."""

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.NETWORK

    async def check(self) -> HealthCheckResult:
        await asyncio.sleep(2.0)
        return self._create_result(HealthCheckStatus.PASSED, "never reached")


class _CrashingCheck(BaseHealthCheck):
    """Test helper check that raises an unexpected exception."""

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.INTEGRATION

    async def check(self) -> HealthCheckResult:
        raise RuntimeError("boom during health check")


def test_registry_registers_at_least_50_unique_health_checks() -> None:
    """All 6 diagnostic categories register >= 50 uniquely named checks."""
    checks = build_health_checks(repo_root=REPO_ROOT)
    names = [c.name for c in checks]
    assert len(checks) >= 50
    assert len(set(names)) == len(names), "Duplicate health check names detected"


@pytest.mark.parametrize(
    ("category", "min_expected"),
    [
        (HealthCheckCategory.ADAPTER, 10),
        (HealthCheckCategory.NETWORK, 9),
        (HealthCheckCategory.CONFIG, 10),
        (HealthCheckCategory.INTEGRATION, 10),
        (HealthCheckCategory.PERFORMANCE, 8),
        (HealthCheckCategory.DEPENDENCY, 7),
    ],
)
def test_registry_category_counts(category: HealthCheckCategory, min_expected: int) -> None:
    """Each of the 6 categories exposes its expected health checks."""
    checks = build_health_checks(category=category, repo_root=REPO_ROOT)
    assert len(checks) >= min_expected
    assert all(c.category is category for c in checks)


def test_health_check_result_properties_and_serialization() -> None:
    """HealthCheckResult boolean helpers and to_dict() work cleanly."""
    passed = HealthCheckResult(
        name="SamplePass",
        category=HealthCheckCategory.CONFIG,
        status=HealthCheckStatus.PASSED,
        message="ok",
        duration_ms=1.234,
    )
    assert passed.passed is True
    assert passed.warning is False
    assert passed.failed is False
    payload = passed.to_dict()
    assert payload["category"] == "config"
    assert payload["status"] == "passed"
    assert payload["duration_ms"] == 1.23

    warn = HealthCheckResult(
        name="SampleWarn",
        category=HealthCheckCategory.ADAPTER,
        status=HealthCheckStatus.WARNING,
        message="warn",
    )
    assert warn.warning is True and not warn.failed

    fail = HealthCheckResult(
        name="SampleFail",
        category=HealthCheckCategory.NETWORK,
        status=HealthCheckStatus.FAILED,
        message="fail",
    )
    assert fail.failed is True and not fail.passed


@pytest.mark.asyncio
async def test_base_health_check_timeout_isolation() -> None:
    """Slow health check is safely converted to WARNING upon timeout."""
    res = await _SlowCheck().run(timeout=0.15)
    assert res.status is HealthCheckStatus.WARNING
    assert "timed out" in res.message.lower()
    assert res.remediation_hint is not None
    assert res.duration_ms > 0.0


@pytest.mark.asyncio
async def test_base_health_check_exception_isolation() -> None:
    """Unhandled exception inside check() is isolated as FAILED result."""
    res = await _CrashingCheck().run(timeout=2.0)
    assert res.status is HealthCheckStatus.FAILED
    assert "boom during health check" in res.message
    assert res.details == {"exception_type": "RuntimeError"}


@pytest.mark.asyncio
async def test_adapter_auth_check_detects_missing_and_present_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AdapterAuthenticationCheck reflects configured vs missing credentials."""
    for key in (
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
    ):
        monkeypatch.delenv(key, raising=False)
    res_missing = await AdapterAuthenticationCheck().run()
    assert res_missing.status is HealthCheckStatus.WARNING

    monkeypatch.setenv("OPENAI_API_KEY", "-".join(("sk", "test", "placeholder", "123456")))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "-".join(("sk", "ant", "placeholder", "123456")))
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIA" + "UNITTESTKEY00000")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "placeholder-secret-value-for-unit-test")
    res_ok = await AdapterAuthenticationCheck().run()
    assert res_ok.status is HealthCheckStatus.PASSED


@pytest.mark.asyncio
async def test_api_key_format_checks_validate_prefixes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Anthropic and OpenAI format checks catch invalid prefixes."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "bad-prefix-value")
    res_bad_ant = await AnthropicKeyFormatCheck().run()
    assert res_bad_ant.status is HealthCheckStatus.FAILED

    monkeypatch.setenv("ANTHROPIC_API_KEY", "-".join(("sk", "ant", "unit", "placeholder")))
    res_ok_ant = await AnthropicKeyFormatCheck().run()
    assert res_ok_ant.status is HealthCheckStatus.PASSED

    monkeypatch.setenv("OPENAI_API_KEY", "not-an-openai-key")
    res_bad_oai = await OpenAIKeyFormatCheck().run()
    assert res_bad_oai.status is HealthCheckStatus.FAILED

    monkeypatch.setenv("OPENAI_API_KEY", "-".join(("sk", "unit", "placeholder", "0000")))
    res_ok_oai = await OpenAIKeyFormatCheck().run()
    assert res_ok_oai.status is HealthCheckStatus.PASSED


@pytest.mark.asyncio
async def test_mock_adapter_health_check_passes() -> None:
    """Offline MockModelAdapter check passes cleanly."""
    res = await MockAdapterHealthCheck().run()
    assert res.status is HealthCheckStatus.PASSED


@pytest.mark.asyncio
async def test_proxy_check_rejects_malformed_url(monkeypatch: pytest.MonkeyPatch) -> None:
    """ProxyConfigurationCheck flags invalid proxy scheme."""
    monkeypatch.setenv("HTTPS_PROXY", "ftp://invalid-proxy.local:8080")
    res = await ProxyConfigurationCheck().run()
    assert res.status is HealthCheckStatus.FAILED


@pytest.mark.asyncio
async def test_network_egress_and_dns_checks_pass() -> None:
    """Local DNS and IMDS-blocking NetworkFilter checks pass."""
    dns_res = await DNSResolutionCheck(live=False).run()
    assert dns_res.status is HealthCheckStatus.PASSED

    egress_res = await NetworkEgressFilterCheck().run()
    assert egress_res.status is HealthCheckStatus.PASSED


def test_deep_merge_preserves_nested_base_keys() -> None:
    """Helm _deep_merge merges nested dicts recursively without clobbering siblings."""
    base = {"config": {"logLevel": "INFO", "devxAggregateOnly": "true"}, "replicas": 2}
    override = {"config": {"environment": "production"}}
    merged = _deep_merge(base, override)
    assert merged["config"]["devxAggregateOnly"] == "true"
    assert merged["config"]["environment"] == "production"
    assert merged["replicas"] == 2


@pytest.mark.asyncio
async def test_helm_security_values_and_config_validation_pass() -> None:
    """Helm zero-trust deep-merged values and repo configs validate cleanly."""
    helm_res = await HelmSecurityValuesCheck(repo_root=REPO_ROOT).run()
    assert helm_res.status is HealthCheckStatus.PASSED

    cfg_res = await ConfigurationValidationCheck(repo_root=REPO_ROOT).run()
    assert cfg_res.status is HealthCheckStatus.PASSED


@pytest.mark.asyncio
async def test_owasp_memory_and_python_version_checks_pass() -> None:
    """Core integration, performance, and dependency checks pass."""
    owasp_res = await OWASPCompleteControlsCheck().run()
    assert owasp_res.status is HealthCheckStatus.PASSED

    mem_res = await MemoryUsageCheck().run()
    assert mem_res.status in {HealthCheckStatus.PASSED, HealthCheckStatus.WARNING}

    py_res = await PythonVersionCheck().run()
    assert py_res.status is HealthCheckStatus.PASSED


@pytest.mark.asyncio
async def test_run_all_health_checks_async_completes_under_30s_with_zero_failures() -> None:
    """All 54 health checks execute concurrently in < 30s with 0 critical failures."""
    t0 = time.perf_counter()
    results = await run_all_health_checks_async(repo_root=REPO_ROOT, timeout=30.0)
    elapsed = time.perf_counter() - t0
    assert len(results) >= 50
    assert elapsed < 30.0, f"Diagnostic sweep took {elapsed:.2f}s (> 30s SLA)"
    failed = [r for r in results if r.status is HealthCheckStatus.FAILED]
    assert not failed, f"Unexpected failed checks: {[(r.name, r.message) for r in failed]}"


def test_run_all_health_checks_sync_category_filter() -> None:
    """Synchronous runner filters cleanly to a single category."""
    results = run_all_health_checks(
        category=HealthCheckCategory.DEPENDENCY,
        repo_root=REPO_ROOT,
        timeout=15.0,
    )
    assert len(results) >= 7
    assert all(r.category is HealthCheckCategory.DEPENDENCY for r in results)
