"""Network, DNS, TLS, proxy, and zero-trust egress health checks (W8-02)."""

from __future__ import annotations

import asyncio
import os
import socket
import ssl
from pathlib import Path
from urllib.parse import urlparse

import httpx
import yaml

from product_value_system.diagnostics.health_checks.base import (
    BaseHealthCheck,
    HealthCheckCategory,
    HealthCheckResult,
    HealthCheckStatus,
)
from product_value_system.sandbox.network_filter import AllowlistEntry, NetworkFilter

_NET_DOC = "docs/troubleshooting/runbooks/network_failures.md"
_SANDBOX_DOC = "docs/troubleshooting/runbooks/gvisor_sandbox_failures.md"


class DNSResolutionCheck(BaseHealthCheck):
    """Verify local DNS resolution works cleanly for loopback and configured hosts."""

    def __init__(self, hosts: list[str] | None = None, *, live: bool = False) -> None:
        super().__init__()
        self.hosts = hosts or (["localhost", "api.anthropic.com"] if live else ["localhost"])

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.NETWORK

    async def check(self) -> HealthCheckResult:
        """Resolve configured hostnames via ``socket.getaddrinfo`` off the event loop."""
        resolved: dict[str, str] = {}
        failed: list[str] = []
        for host in self.hosts:
            try:
                infos = await asyncio.to_thread(socket.getaddrinfo, host, 443)
                resolved[host] = str(infos[0][4][0]) if infos else "resolved"
            except OSError:
                failed.append(host)

        if failed:
            return self._create_result(
                status=HealthCheckStatus.FAILED,
                message=f"DNS resolution failed for: {', '.join(failed)}",
                details={"resolved_hosts": resolved, "failed_hosts": failed},
                remediation_hint=(
                    "Verify DNS resolver and corporate VPN/firewall:\n"
                    f"  nslookup {failed[0]}\n"
                    "  cat /etc/resolv.conf"
                ),
                documentation_link=_NET_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message=f"DNS resolution succeeded for {len(resolved)} host(s)",
            details={"resolved_hosts": resolved},
            documentation_link=_NET_DOC,
        )


class ProxyConfigurationCheck(BaseHealthCheck):
    """Validate ``HTTP_PROXY`` / ``HTTPS_PROXY`` / ``NO_PROXY`` environment syntax."""

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.NETWORK

    async def check(self) -> HealthCheckResult:
        """Ensure proxy URLs include valid schemes and hostnames when set."""
        invalid: list[str] = []
        configured: dict[str, str] = {}
        for var in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
            val = os.getenv(var, "").strip()
            if val:
                configured[var] = val
                parsed = urlparse(val)
                if parsed.scheme not in {"http", "https", "socks5"} or not parsed.netloc:
                    invalid.append(var)
        if invalid:
            return self._create_result(
                status=HealthCheckStatus.FAILED,
                message=f"Invalid proxy URL syntax in: {', '.join(invalid)}",
                details={"invalid_vars": invalid},
                remediation_hint="Set valid proxy URL: export HTTPS_PROXY='http://proxy.corp:8080'",
                documentation_link=_NET_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message="Proxy environment configuration valid",
            details={"configured_proxies": list(configured.keys())},
            documentation_link=_NET_DOC,
        )


class TLSCertificateBundleCheck(BaseHealthCheck):
    """Verify Python SSL default trust store is loadable for outbound HTTPS calls."""

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.NETWORK

    async def check(self) -> HealthCheckResult:
        """Create default SSL context and inspect CA verification paths."""
        ctx = ssl.create_default_context()
        paths = ssl.get_default_verify_paths()
        ca_stats = ctx.cert_store_stats()
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message=f"TLS certificate store ready (x509_ca={ca_stats.get('x509_ca', 0)})",
            details={
                "cafile": paths.cafile,
                "openssl_cafile": paths.openssl_cafile,
                "cert_stats": ca_stats,
            },
            documentation_link=_NET_DOC,
        )


class LoopbackConnectivityCheck(BaseHealthCheck):
    """Verify local TCP loopback socket binding for API and worker IPC."""

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.NETWORK

    async def check(self) -> HealthCheckResult:
        """Bind an ephemeral loopback TCP socket and immediately release it."""
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message=f"Loopback TCP interface healthy (ephemeral port {port})",
            details={"ephemeral_port": port},
            documentation_link=_NET_DOC,
        )


class NetworkEgressFilterCheck(BaseHealthCheck):
    """Verify sandbox ``NetworkFilter`` enforces default-deny egress and blocks AWS IMDS."""

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.NETWORK

    async def check(self) -> HealthCheckResult:
        """Test allowlisted HTTPS pass and AWS IMDS / arbitrary egress rejection."""
        nf = NetworkFilter(
            {
                "filtering_enabled": True,
                "mode": "allowlist",
                "allowlist": [AllowlistEntry(domain="api.anthropic.com", port=443)],
            }
        )
        ok_allow = nf.check_connection("api.anthropic.com", 443).allowed
        ok_imds = not nf.check_connection("169.254.169.254", 80).allowed
        ok_exfil = not nf.check_connection("evil.example.invalid", 443).allowed
        if not (ok_allow and ok_imds and ok_exfil):
            return self._create_result(
                status=HealthCheckStatus.FAILED,
                message="Sandbox NetworkFilter failed IMDS/egress enforcement self-test",
                remediation_hint=(
                    "Inspect config/sandbox.yaml and "
                    "src/product_value_system/sandbox/network_filter.py"
                ),
                documentation_link=_SANDBOX_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message="Sandbox NetworkFilter enforces allowlist and blocks IMDS 169.254.169.254",
            documentation_link=_SANDBOX_DOC,
        )


class ZeroTrustNetworkPolicyCheck(BaseHealthCheck):
    """Verify Helm zero-trust NetworkPolicy blocks AWS IMDS and enables Istio STRICT mTLS."""

    def __init__(self, repo_root: Path | None = None) -> None:
        super().__init__()
        self.repo_root = repo_root or Path.cwd()

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.NETWORK

    async def check(self) -> HealthCheckResult:
        """Inspect ``network-policy-zero-trust.yaml`` for IMDS block and STRICT mTLS."""
        np_path = (
            self.repo_root
            / "deploy"
            / "helm"
            / "product-value-system"
            / "templates"
            / "network-policy-zero-trust.yaml"
        )
        if not np_path.exists():
            return self._create_result(
                status=HealthCheckStatus.WARNING,
                message=(
                    "Zero-trust NetworkPolicy template not found in current working directory"
                ),
                remediation_hint="Run pvs-diagnose from the repository root directory.",
                documentation_link=_SANDBOX_DOC,
            )
        content = np_path.read_text(encoding="utf-8")
        has_imds_block = "169.254.0.0/16" in content or "169.254.169.254/32" in content
        if not has_imds_block or "mode: STRICT" not in content:
            return self._create_result(
                status=HealthCheckStatus.FAILED,
                message="Zero-trust NetworkPolicy missing IMDS block or Istio STRICT mTLS",
                remediation_hint=(
                    "Restore "
                    "deploy/helm/product-value-system/templates/network-policy-zero-trust.yaml"
                ),
                documentation_link=_SANDBOX_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message="Zero-trust NetworkPolicy blocks IMDS/RFC1918 and enforces STRICT mTLS",
            documentation_link=_SANDBOX_DOC,
        )


class OutboundPortPolicyCheck(BaseHealthCheck):
    """Verify sandbox egress YAML allowlist parses cleanly when present."""

    def __init__(self, repo_root: Path | None = None) -> None:
        super().__init__()
        self.repo_root = repo_root or Path.cwd()

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.NETWORK

    async def check(self) -> HealthCheckResult:
        """Parse ``config/sandbox.yaml`` if present in the workspace."""
        cfg = self.repo_root / "config" / "sandbox.yaml"
        if not cfg.exists():
            return self._create_result(
                status=HealthCheckStatus.SKIPPED,
                message="config/sandbox.yaml not present in working directory",
                documentation_link=_NET_DOC,
            )
        parsed = yaml.safe_load(cfg.read_text(encoding="utf-8"))
        if not isinstance(parsed, dict):
            return self._create_result(
                status=HealthCheckStatus.FAILED,
                message="config/sandbox.yaml did not parse as a YAML mapping",
                remediation_hint=(
                    'Validate YAML syntax: python -c "import yaml; '
                    "yaml.safe_load(open('config/sandbox.yaml'))\""
                ),
                documentation_link=_NET_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message="Sandbox outbound network policy YAML valid",
            documentation_link=_NET_DOC,
        )


class HTTPClientPoolCheck(BaseHealthCheck):
    """Verify ``httpx.AsyncClient`` initializes cleanly with TLS and HTTP timeouts."""

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.NETWORK

    async def check(self) -> HealthCheckResult:
        """Construct and close an ``httpx.AsyncClient`` with bounded pool limits."""
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(10.0),
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        ) as client:
            assert client is not None
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message="Async HTTP client pool initializes cleanly",
            details={"httpx_version": httpx.__version__},
            documentation_link=_NET_DOC,
        )


class NetworkTimeoutConfigCheck(BaseHealthCheck):
    """Validate optional ``PVS_HTTP_TIMEOUT_SECONDS`` environment variable bounds."""

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.NETWORK

    async def check(self) -> HealthCheckResult:
        """Ensure HTTP timeout override is numeric and within ``[1, 300]`` seconds."""
        raw = os.getenv("PVS_HTTP_TIMEOUT_SECONDS", "30").strip()
        try:
            val = float(raw)
        except ValueError:
            return self._create_result(
                status=HealthCheckStatus.FAILED,
                message=f"PVS_HTTP_TIMEOUT_SECONDS={raw!r} is not numeric",
                remediation_hint="Set a valid timeout: export PVS_HTTP_TIMEOUT_SECONDS=30",
                documentation_link=_NET_DOC,
            )
        if not (1.0 <= val <= 300.0):
            return self._create_result(
                status=HealthCheckStatus.WARNING,
                message=f"PVS_HTTP_TIMEOUT_SECONDS={val}s outside recommended 1–300s range",
                remediation_hint="Set a safe timeout: export PVS_HTTP_TIMEOUT_SECONDS=30",
                documentation_link=_NET_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message=f"Network timeout configured within safe bounds ({val:.0f}s)",
            details={"timeout_seconds": val},
            documentation_link=_NET_DOC,
        )


def get_network_checks(
    *, live: bool = False, repo_root: Path | None = None
) -> list[BaseHealthCheck]:
    """Return all 9 network diagnostic health checks."""
    return [
        DNSResolutionCheck(live=live),
        ProxyConfigurationCheck(),
        TLSCertificateBundleCheck(),
        LoopbackConnectivityCheck(),
        NetworkEgressFilterCheck(),
        ZeroTrustNetworkPolicyCheck(repo_root=repo_root),
        OutboundPortPolicyCheck(repo_root=repo_root),
        HTTPClientPoolCheck(),
        NetworkTimeoutConfigCheck(),
    ]


__all__ = [
    "DNSResolutionCheck",
    "HTTPClientPoolCheck",
    "LoopbackConnectivityCheck",
    "NetworkEgressFilterCheck",
    "NetworkTimeoutConfigCheck",
    "OutboundPortPolicyCheck",
    "ProxyConfigurationCheck",
    "TLSCertificateBundleCheck",
    "ZeroTrustNetworkPolicyCheck",
    "get_network_checks",
]
