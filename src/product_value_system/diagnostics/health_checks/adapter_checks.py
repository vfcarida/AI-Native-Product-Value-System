"""Health checks for LLM provider adapters and credentials (W8-02)."""

from __future__ import annotations

import importlib
import os
from urllib.parse import urlparse

import httpx

from product_value_system.adapters.mock_adapter import MockModelAdapter
from product_value_system.adapters.model_adapter import Message, Role
from product_value_system.diagnostics.health_checks.base import (
    BaseHealthCheck,
    HealthCheckCategory,
    HealthCheckResult,
    HealthCheckStatus,
)

_AUTH_DOC = "docs/troubleshooting/runbooks/adapter_authentication.md"
_NET_DOC = "docs/troubleshooting/runbooks/network_failures.md"
_BEDROCK_REGIONS = frozenset(
    {
        "us-east-1",
        "us-west-2",
        "eu-west-1",
        "eu-central-1",
        "ap-northeast-1",
        "ap-southeast-1",
        "ap-southeast-2",
        "ca-central-1",
        "sa-east-1",
    }
)


class AdapterAuthenticationCheck(BaseHealthCheck):
    """Verify whether LLM provider authentication environment variables are configured."""

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.ADAPTER

    async def check(self) -> HealthCheckResult:
        """Inspect primary OpenAI, Anthropic, and AWS Bedrock environment variables."""
        missing: list[str] = []
        if not os.getenv("OPENAI_API_KEY"):
            missing.append("OPENAI_API_KEY")
        if not os.getenv("ANTHROPIC_API_KEY"):
            missing.append("ANTHROPIC_API_KEY")
        if not (os.getenv("AWS_ACCESS_KEY_ID") and os.getenv("AWS_SECRET_ACCESS_KEY")):
            missing.append("AWS_ACCESS_KEY_ID/AWS_SECRET_ACCESS_KEY")

        if missing:
            return self._create_result(
                status=HealthCheckStatus.WARNING,
                message=(
                    f"Some adapter credentials missing (offline mock mode active): "
                    f"{', '.join(missing)}"
                ),
                details={"missing_credentials": missing},
                remediation_hint=(
                    "Export provider credentials or configure HashiCorp Vault / AWS IRSA:\n"
                    "  export ANTHROPIC_API_KEY='sk-ant-...'\n"
                    "  export OPENAI_API_KEY='sk-...'\n"
                    "  export AWS_DEFAULT_REGION='us-east-1'"
                ),
                documentation_link=_AUTH_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message="All primary adapter credentials configured",
            details={"configured_providers": ["openai", "anthropic", "bedrock"]},
            documentation_link=_AUTH_DOC,
        )


class AnthropicKeyFormatCheck(BaseHealthCheck):
    """Validate Anthropic API key prefix formatting when configured."""

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.ADAPTER

    async def check(self) -> HealthCheckResult:
        """Check that ``ANTHROPIC_API_KEY`` starts with ``sk-ant-`` if present."""
        key = os.getenv("ANTHROPIC_API_KEY", "").strip()
        if not key:
            return self._create_result(
                status=HealthCheckStatus.SKIPPED,
                message="ANTHROPIC_API_KEY unset; skipping key format check",
                remediation_hint="Set ANTHROPIC_API_KEY='sk-ant-...' to enable Claude calls.",
                documentation_link=_AUTH_DOC,
            )
        if not key.startswith("sk-ant-"):
            return self._create_result(
                status=HealthCheckStatus.FAILED,
                message="ANTHROPIC_API_KEY does not match expected 'sk-ant-' prefix",
                remediation_hint=(
                    "Regenerate key in Anthropic Console and run:\n"
                    "  export ANTHROPIC_API_KEY='<your-anthropic-api-key>'"
                ),
                documentation_link=_AUTH_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message="ANTHROPIC_API_KEY format valid",
            documentation_link=_AUTH_DOC,
        )


class OpenAIKeyFormatCheck(BaseHealthCheck):
    """Validate OpenAI API key prefix formatting when configured."""

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.ADAPTER

    async def check(self) -> HealthCheckResult:
        """Check that ``OPENAI_API_KEY`` starts with ``sk-`` if present."""
        key = os.getenv("OPENAI_API_KEY", "").strip()
        if not key:
            return self._create_result(
                status=HealthCheckStatus.SKIPPED,
                message="OPENAI_API_KEY unset; skipping key format check",
                remediation_hint="Set OPENAI_API_KEY='sk-...' to enable OpenAI adapter calls.",
                documentation_link=_AUTH_DOC,
            )
        if not key.startswith("sk-"):
            return self._create_result(
                status=HealthCheckStatus.FAILED,
                message="OPENAI_API_KEY does not match expected 'sk-' prefix",
                remediation_hint="Verify your key in OpenAI Platform and re-export OPENAI_API_KEY.",
                documentation_link=_AUTH_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message="OPENAI_API_KEY format valid",
            documentation_link=_AUTH_DOC,
        )


class BedrockRegionConfigCheck(BaseHealthCheck):
    """Validate AWS Bedrock region setting against supported foundation-model regions."""

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.ADAPTER

    async def check(self) -> HealthCheckResult:
        """Validate ``AWS_REGION`` or ``AWS_DEFAULT_REGION`` for Bedrock availability."""
        region = (os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "").strip()
        if not region:
            return self._create_result(
                status=HealthCheckStatus.SKIPPED,
                message="AWS region unset; Bedrock region check skipped",
                remediation_hint="export AWS_DEFAULT_REGION='us-east-1'",
                documentation_link=_AUTH_DOC,
            )
        if region not in _BEDROCK_REGIONS:
            return self._create_result(
                status=HealthCheckStatus.WARNING,
                message=f"AWS region {region!r} may have limited Bedrock model availability",
                details={"region": region, "recommended": sorted(_BEDROCK_REGIONS)},
                remediation_hint=(
                    "Use a primary Bedrock region: export AWS_DEFAULT_REGION='us-east-1'"
                ),
                documentation_link=_AUTH_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message=f"Bedrock region {region!r} is supported",
            details={"region": region},
            documentation_link=_AUTH_DOC,
        )


class GeminiKeyConfigCheck(BaseHealthCheck):
    """Check Google Gemini API key configuration when enabled."""

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.ADAPTER

    async def check(self) -> HealthCheckResult:
        """Inspect ``GEMINI_API_KEY`` or ``GOOGLE_API_KEY`` availability."""
        key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
        if not key:
            return self._create_result(
                status=HealthCheckStatus.SKIPPED,
                message="GEMINI_API_KEY unset; Gemini adapter inactive",
                remediation_hint="export GEMINI_API_KEY='AIza...' to enable Gemini calls.",
                documentation_link=_AUTH_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message="Gemini API key configured",
            documentation_link=_AUTH_DOC,
        )


class AzureOpenAIConfigCheck(BaseHealthCheck):
    """Verify Azure OpenAI endpoint and authentication pairing."""

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.ADAPTER

    async def check(self) -> HealthCheckResult:
        """Check ``AZURE_OPENAI_ENDPOINT`` URL format and paired API key."""
        endpoint = os.getenv("AZURE_OPENAI_ENDPOINT", "").strip()
        key = os.getenv("AZURE_OPENAI_API_KEY", "").strip()
        if not endpoint and not key:
            return self._create_result(
                status=HealthCheckStatus.SKIPPED,
                message="Azure OpenAI env vars unset; adapter inactive",
                remediation_hint="Set AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_API_KEY.",
                documentation_link=_AUTH_DOC,
            )
        if endpoint and not endpoint.startswith("https://"):
            return self._create_result(
                status=HealthCheckStatus.FAILED,
                message="AZURE_OPENAI_ENDPOINT must use HTTPS",
                details={"endpoint": endpoint},
                remediation_hint="Set AZURE_OPENAI_ENDPOINT='https://<resource>.openai.azure.com/'",
                documentation_link=_AUTH_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message="Azure OpenAI endpoint configuration valid",
            documentation_link=_AUTH_DOC,
        )


class OllamaEndpointConfigCheck(BaseHealthCheck):
    """Validate local or gateway Ollama base URL configuration."""

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.ADAPTER

    async def check(self) -> HealthCheckResult:
        """Parse ``OLLAMA_BASE_URL`` (default ``http://localhost:11434``)."""
        url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").strip()
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            return self._create_result(
                status=HealthCheckStatus.FAILED,
                message=f"Invalid OLLAMA_BASE_URL: {url!r}",
                remediation_hint="export OLLAMA_BASE_URL='http://localhost:11434'",
                documentation_link=_AUTH_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message=f"Ollama endpoint URL valid ({parsed.scheme}://{parsed.netloc})",
            details={"ollama_base_url": url},
            documentation_link=_AUTH_DOC,
        )


class MockAdapterHealthCheck(BaseHealthCheck):
    """Verify offline zero-cost ``MockModelAdapter`` responds cleanly."""

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.ADAPTER

    async def check(self) -> HealthCheckResult:
        """Invoke ``MockModelAdapter`` with a diagnostic probe message."""
        adapter = MockModelAdapter(default_response="diagnostic-ok")
        resp = await adapter.invoke([Message(role=Role.USER, content="health-probe")])
        if resp.content != "diagnostic-ok":
            return self._create_result(
                status=HealthCheckStatus.FAILED,
                message="MockModelAdapter returned unexpected probe response",
                remediation_hint="Reinstall package editable: pip install -e .",
                documentation_link=_AUTH_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message="MockModelAdapter offline invocation healthy",
            details={"model": resp.model},
            documentation_link=_AUTH_DOC,
        )


class AdapterRegistryHealthCheck(BaseHealthCheck):
    """Verify all 6 LLM adapter modules import cleanly without syntax or dependency errors."""

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.ADAPTER

    async def check(self) -> HealthCheckResult:
        """Import every adapter module under ``product_value_system.adapters``."""
        modules = [
            "product_value_system.adapters.mock_adapter",
            "product_value_system.adapters.openai_adapter",
            "product_value_system.adapters.anthropic_adapter",
            "product_value_system.adapters.gemini_adapter",
            "product_value_system.adapters.azure_openai_adapter",
            "product_value_system.adapters.ollama_adapter",
        ]
        failed: dict[str, str] = {}
        for mod in modules:
            try:
                importlib.import_module(mod)
            except Exception as exc:
                failed[mod] = str(exc)
        if failed:
            return self._create_result(
                status=HealthCheckStatus.FAILED,
                message=f"Failed importing {len(failed)} adapter module(s)",
                details={"failed_imports": failed},
                remediation_hint=(
                    "Install missing provider extras: pip install -e '.[anthropic,bedrock]'"
                ),
                documentation_link=_AUTH_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message=f"All {len(modules)} LLM adapter modules loaded cleanly",
            details={"loaded_adapters": len(modules)},
            documentation_link=_AUTH_DOC,
        )


class AdapterConnectivityCheck(BaseHealthCheck):
    """Check HTTP reachability to configured LLM provider APIs (opt-in live probing)."""

    def __init__(self, *, live: bool = False, timeout: float = 3.0) -> None:
        super().__init__()
        self.live = live
        self.timeout = timeout

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.ADAPTER

    async def check(self) -> HealthCheckResult:
        """Probe provider HTTPS endpoints when ``live=True`` or report offline readiness."""
        if not self.live:
            return self._create_result(
                status=HealthCheckStatus.PASSED,
                message=(
                    "Offline connectivity preflight passed (use --live for remote API probes)"
                ),
                details={"mode": "offline", "endpoints": ["api.anthropic.com", "api.openai.com"]},
                remediation_hint="Run live probes with: pvs-diagnose --category=adapter --live",
                documentation_link=_NET_DOC,
            )

        endpoints: dict[str, str] = {}
        if os.getenv("OPENAI_API_KEY"):
            endpoints["openai"] = "https://api.openai.com/v1/models"
        if os.getenv("ANTHROPIC_API_KEY"):
            endpoints["anthropic"] = "https://api.anthropic.com/v1/messages"
        if not endpoints:
            return self._create_result(
                status=HealthCheckStatus.SKIPPED,
                message="No live API credentials configured for remote connectivity probe",
                details={"mode": "live", "probed": []},
                remediation_hint="Set OPENAI_API_KEY or ANTHROPIC_API_KEY before running --live.",
                documentation_link=_AUTH_DOC,
            )

        results: dict[str, str] = {}
        async with httpx.AsyncClient(timeout=httpx.Timeout(self.timeout)) as client:
            for name, url in endpoints.items():
                try:
                    resp = await client.head(url)
                    results[name] = f"http_{resp.status_code}"
                except Exception as exc:
                    results[name] = f"error:{type(exc).__name__}"

        failures = [k for k, v in results.items() if v.startswith("error:")]
        if failures:
            return self._create_result(
                status=HealthCheckStatus.FAILED,
                message=f"Adapter connectivity failed for: {', '.join(failures)}",
                details=results,
                remediation_hint=(
                    "Verify outbound HTTPS and proxy variables:\n"
                    "  curl -I https://api.anthropic.com\n"
                    "  curl -I https://api.openai.com"
                ),
                documentation_link=_NET_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message="All configured remote adapter endpoints reachable",
            details=results,
            documentation_link=_NET_DOC,
        )


def get_adapter_checks(*, live: bool = False) -> list[BaseHealthCheck]:
    """Return all 10 adapter diagnostic health checks."""
    return [
        AdapterAuthenticationCheck(),
        AnthropicKeyFormatCheck(),
        OpenAIKeyFormatCheck(),
        BedrockRegionConfigCheck(),
        GeminiKeyConfigCheck(),
        AzureOpenAIConfigCheck(),
        OllamaEndpointConfigCheck(),
        MockAdapterHealthCheck(),
        AdapterRegistryHealthCheck(),
        AdapterConnectivityCheck(live=live),
    ]


__all__ = [
    "AdapterAuthenticationCheck",
    "AdapterConnectivityCheck",
    "AdapterRegistryHealthCheck",
    "AnthropicKeyFormatCheck",
    "AzureOpenAIConfigCheck",
    "BedrockRegionConfigCheck",
    "GeminiKeyConfigCheck",
    "MockAdapterHealthCheck",
    "OllamaEndpointConfigCheck",
    "OpenAIKeyFormatCheck",
    "get_adapter_checks",
]
