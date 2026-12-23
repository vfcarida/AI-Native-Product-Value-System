"""Task 01 TDD security regression tests: DNS-resolving SSRF, redirect block, and strict OIDC."""

from __future__ import annotations

import socket
import time
from typing import Any

import httpx
import jwt as pyjwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from product_value_system.api.auth import ControlPlaneAuthenticator, JWKSKeyResolver
from product_value_system.idp.executors import (
    execute_webhook_backend,
    validate_outbound_url,
)
from product_value_system.protocols.a2a import A2AClient
from product_value_system.protocols.mcp import MCPClient


def _fake_resolver_returning(ip_addr: str) -> Any:
    """Create a deterministic ``socket.getaddrinfo``-compatible resolver."""

    def _resolve(_host: str, _port: Any, *_args: Any, **_kwargs: Any) -> list[Any]:
        family = socket.AF_INET6 if ":" in ip_addr else socket.AF_INET
        sockaddr = (ip_addr, 0, 0, 0) if family == socket.AF_INET6 else (ip_addr, 0)
        return [(family, socket.SOCK_STREAM, 6, "", sockaddr)]

    return _resolve


def test_ssrf_guard_blocks_dns_rebinding_ipv4_mapped_and_dns_errors() -> None:
    """DNS resolution blocks private, loopback, IMDS, IPv4-mapped IPv6, and unresolved hosts."""
    for bad_ip in (
        "169.254.169.254",
        "::ffff:169.254.169.254",
        "10.0.0.5",
        "127.0.0.1",
        "100.64.0.1",
        "fe80::1",
        "::1",
    ):
        with pytest.raises(ValueError):
            validate_outbound_url(
                "https://imds-rebind.example/hook",
                resolver=_fake_resolver_returning(bad_ip),
            )

    # Literal IPv4-mapped IPv6 IMDS blocked even when DNS resolution is skipped
    with pytest.raises(ValueError):
        validate_outbound_url(
            "https://[::ffff:169.254.169.254]/latest/meta-data/",
            resolve_dns=False,
        )

    # Fail-closed when DNS resolution fails (socket.gaierror)
    def _failing_dns(_host: str, _port: Any, *_args: Any, **_kwargs: Any) -> list[Any]:
        raise socket.gaierror("NXDOMAIN")

    with pytest.raises(ValueError, match="DNS resolution failed"):
        validate_outbound_url("https://unresolvable.invalid/hook", resolver=_failing_dns)

    # Public IP passes cleanly
    assert (
        validate_outbound_url(
            "https://hooks.example.com/deploy",
            resolver=_fake_resolver_returning("93.184.216.34"),
        )
        == "https://hooks.example.com/deploy"
    )

    # Cloud metadata host can NEVER be allowlisted
    with pytest.raises(ValueError, match="metadata"):
        validate_outbound_url(
            "http://169.254.169.254/latest/meta-data/",
            allowed_hosts=("169.254.169.254",),
            allow_http=True,
        )


@pytest.mark.asyncio
async def test_webhook_executor_blocks_http_redirects_to_imds() -> None:
    """Webhook executor disables automatic HTTP redirects so 302 -> IMDS cannot bypass SSRF."""
    seen_urls: list[str] = []

    def _redirecting_handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        return httpx.Response(
            302,
            headers={"Location": "http://169.254.169.254/latest/meta-data/"},
        )

    res = await execute_webhook_backend(
        action_id="act_1",
        action_identifier="notify",
        action_run_id="arun_redir",
        tenant_id="payments-core",
        triggered_by="dev-1",
        inputs={},
        execution_config={"webhook_url": "https://hooks.example.com/redirect"},
        transport=httpx.MockTransport(_redirecting_handler),
    )
    assert res.status == "failed"
    assert seen_urls == ["https://hooks.example.com/redirect"]
    assert res.outputs.get("error") == "HTTP 302"


def test_outbound_jwks_mcp_a2a_clients_enforce_ssrf_guard() -> None:
    """JWKSKeyResolver, MCPClient, and A2AClient reject private/IMDS URLs."""
    with pytest.raises(ValueError):
        JWKSKeyResolver("http://169.254.169.254/jwks.json")

    with pytest.raises(ValueError):
        MCPClient(server_url="https://10.0.0.8/mcp")

    with pytest.raises(ValueError):
        A2AClient(base_url="http://127.0.0.1:9999")


def test_oidc_authenticator_fails_closed_when_issuer_or_audience_unset() -> None:
    """In non-dev mode, OIDC JWKS verification MUST fail closed if iss or aud is unset."""
    import json

    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(RSAAlgorithm.to_jwk(priv.public_key()))
    jwk["kid"] = "k1"
    jwk["alg"] = "RS256"

    resolver = JWKSKeyResolver(
        "https://idp.example.com/jwks.json",
        transport=httpx.MockTransport(lambda _req: httpx.Response(200, json={"keys": [jwk]})),
    )
    token = str(
        pyjwt.encode(
            {
                "sub": "alice",
                "tenant_id": "payments",
                "iss": "https://idp.example.com",
                "aud": "pvs-api",
                "exp": int(time.time()) + 300,
            },
            priv,
            algorithm="RS256",
            headers={"kid": "k1"},
        )
    )

    auth_missing_aud = ControlPlaneAuthenticator(
        jwks_resolver=resolver,
        jwt_issuer="https://idp.example.com",
        jwt_audience=None,
        allow_anonymous_dev=False,
    )
    with pytest.raises(ValueError, match="jwt_issuer and jwt_audience"):
        auth_missing_aud._verify_jwt(token)

    auth_missing_iss = ControlPlaneAuthenticator(
        jwks_resolver=resolver,
        jwt_issuer=None,
        jwt_audience="pvs-api",
        allow_anonymous_dev=False,
    )
    with pytest.raises(ValueError, match="jwt_issuer and jwt_audience"):
        auth_missing_iss._verify_jwt(token)
