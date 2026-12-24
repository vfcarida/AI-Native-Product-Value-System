"""Security edge-case tests for OIDC/JWT auth, rate limiting, and Cedar policy backends."""

from __future__ import annotations

import base64
import json
import subprocess
import time
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import httpx
import jwt as pyjwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from starlette.requests import Request

from product_value_system.api.auth import (
    ControlPlaneAuthenticator,
    DistributedRateLimiter,
    JWKSKeyResolver,
    OIDCGroupMappingConfig,
    create_hs256_jwt,
    verify_hs256_jwt,
)
from product_value_system.policy.engine import Decision, PolicyEngine
from product_value_system.policy.entities import (
    Agent,
    AgentRole,
    AuthorizationContext,
    Classification,
    RiskLevel,
    Tool,
    TrustLevel,
)


def _make_request(headers: dict[str, str] | None = None) -> Request:
    raw_headers = [
        (k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in (headers or {}).items()
    ]
    return Request({"type": "http", "headers": raw_headers, "method": "GET", "path": "/"})


def _b64(obj: Any) -> str:
    return base64.urlsafe_b64encode(json.dumps(obj).encode("utf-8")).rstrip(b"=").decode("ascii")


@pytest.mark.security
def test_oidc_group_mapper_precedence_and_formats() -> None:
    """OIDCGroupMapper handles string/list claims, explicit maps, squad suffixes, and precedence."""
    mapper = OIDCGroupMappingConfig(
        group_map={"corp-sec": {"squad_id": "secops", "role": "appsec"}},
        default_squad="fallback-squad",
    )
    assert mapper._extract_groups("a, b , ") == ["a", "b"]
    assert mapper._extract_groups(["x", " ", "y"]) == ["x", "y"]
    assert mapper._extract_groups(123) == []
    assert mapper._higher_role("viewer", "unknown-role") == "viewer"
    assert mapper._higher_role("admin", "viewer") == "admin"

    squad, role, raw = mapper.resolve(
        {
            "groups": [
                "pvs-squad-payments-dev",
                "pvs-role-approver",
                "corp-sec",
                "pvs-squad-platform",
            ]
        }
    )
    assert squad == "payments"
    assert role == "appsec"
    assert "corp-sec" in raw

    squad_plain, role_plain, _ = mapper.resolve({"roles": "pvs-squad-growth"})
    assert squad_plain == "growth"
    assert role_plain is None

    squad_default, role_default, _ = mapper.resolve({})
    assert squad_default == "fallback-squad"
    assert role_default is None


@pytest.mark.security
def test_verify_hs256_jwt_validation_edge_cases() -> None:
    """HS256 verification rejects malformed, bad-alg, tampered, expired, nbf, iss, and aud JWTs."""
    secret = "unit-test-jwt-secret-key-32-bytes!!"

    with pytest.raises(ValueError, match="Malformed JWT"):
        verify_hs256_jwt("not.a.valid.jwt.token", secret)

    with pytest.raises(ValueError, match="Invalid JWT encoding"):
        verify_hs256_jwt("!!!.@@@.###", secret)

    bad_alg = f"{_b64({'alg': 'none'})}.{_b64({'exp': int(time.time()) + 60})}.sig"
    with pytest.raises(ValueError, match="Unsupported JWT algorithm"):
        verify_hs256_jwt(bad_alg, secret)

    non_dict = f"{_b64({'alg': 'HS256'})}.{_b64([1, 2, 3])}.sig"
    with pytest.raises(ValueError, match="Invalid JWT payload"):
        verify_hs256_jwt(non_dict, secret)

    valid_tok = create_hs256_jwt({"sub": "u1", "iss": "idp", "aud": ["api-a", "api-b"]}, secret)
    assert verify_hs256_jwt(valid_tok, secret, issuer="idp", audience="api-b")["sub"] == "u1"

    with pytest.raises(ValueError, match="Invalid JWT signature"):
        verify_hs256_jwt(valid_tok, "wrong-secret")
    with pytest.raises(ValueError, match="issuer mismatch"):
        verify_hs256_jwt(valid_tok, secret, issuer="other-idp")
    with pytest.raises(ValueError, match="audience mismatch"):
        verify_hs256_jwt(valid_tok, secret, audience="api-c")

    str_aud_tok = create_hs256_jwt({"sub": "u1", "aud": "single-aud"}, secret)
    with pytest.raises(ValueError, match="audience mismatch"):
        verify_hs256_jwt(str_aud_tok, secret, audience="other-aud")

    no_exp = create_hs256_jwt({"sub": "u1", "exp": "bad"}, secret)
    with pytest.raises(ValueError, match="missing numeric exp"):
        verify_hs256_jwt(no_exp, secret)

    expired = create_hs256_jwt({"sub": "u1", "exp": int(time.time()) - 120}, secret)
    with pytest.raises(ValueError, match="expired"):
        verify_hs256_jwt(expired, secret, leeway_seconds=0)

    future_nbf = create_hs256_jwt({"sub": "u1", "nbf": int(time.time()) + 300}, secret)
    with pytest.raises(ValueError, match="not yet valid"):
        verify_hs256_jwt(future_nbf, secret, leeway_seconds=0)


@pytest.mark.security
def test_jwks_resolver_default_key_throttle_and_invalid_doc() -> None:
    """JWKSKeyResolver handles empty URL, invalid JWKS payloads, single keyless JWK, and TTL."""
    with pytest.raises(ValueError, match="non-empty"):
        JWKSKeyResolver("   ")

    bad_transport = httpx.MockTransport(lambda _r: httpx.Response(200, json={"not_keys": []}))
    bad_resolver = JWKSKeyResolver("http://testserver/jwks.json", transport=bad_transport)
    with pytest.raises(ValueError, match="missing 'keys'"):
        bad_resolver.refresh(force=True)

    single_jwk_transport = httpx.MockTransport(
        lambda _r: httpx.Response(200, json={"keys": [{"kty": "RSA", "n": "abc", "e": "AQAB"}]})
    )
    resolver = JWKSKeyResolver(
        "http://testserver/jwks.json",
        cache_ttl_seconds=60.0,
        min_refresh_interval_seconds=60.0,
        transport=single_jwk_transport,
    )
    assert resolver.resolve_jwk(None)["kty"] == "RSA"
    assert resolver.refresh(force=True)  # Throttled by min_refresh_interval_seconds
    assert resolver.refresh_count == 1
    with pytest.raises(ValueError, match="Unknown JWKS signing key id"):
        resolver.resolve_jwk("nonexistent-kid")


@pytest.mark.security
def test_authenticator_asymmetric_public_key_and_unconfigured_jwt() -> None:
    """ControlPlaneAuthenticator verifies RS256 public-key JWTs and fails closed."""
    priv_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub_pem = priv_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")
    token = pyjwt.encode(
        {
            "sub": "alice",
            "tenant_id": "acme",
            "role": "developer",
            "iss": "https://idp.acme.test",
            "aud": "pvs-api",
            "exp": int(time.time()) + 300,
        },
        priv_key,
        algorithm="RS256",
    )

    auth_ok = ControlPlaneAuthenticator(
        jwt_public_key=pub_pem,
        jwt_issuer="https://idp.acme.test",
        jwt_audience="pvs-api",
        allow_anonymous_dev=False,
    )
    ctx = auth_ok.authenticate(_make_request({"Authorization": f"Bearer {token}"}))
    assert ctx.tenant_id == "acme"
    assert ctx.user_id == "alice"

    auth_fail_closed = ControlPlaneAuthenticator(
        jwt_public_key=pub_pem,
        jwt_issuer=None,
        jwt_audience=None,
        allow_anonymous_dev=False,
    )
    with pytest.raises(HTTPException) as exc_info:
        auth_fail_closed.authenticate(_make_request({"Authorization": f"Bearer {token}"}))
    assert exc_info.value.status_code == 401

    auth_unconfigured = ControlPlaneAuthenticator(allow_anonymous_dev=False)
    with pytest.raises(HTTPException) as exc_unconf:
        auth_unconfigured.authenticate(_make_request({"Authorization": f"Bearer {token}"}))
    assert exc_unconf.value.status_code == 401

    with pytest.raises(HTTPException) as exc_bad_cred:
        auth_unconfigured.authenticate(_make_request({"X-API-Key": "invalid-key"}))
    assert exc_bad_cred.value.status_code == 401


@pytest.mark.security
@pytest.mark.asyncio
async def test_distributed_rate_limiter_redis_lua_zset_and_local_lru() -> None:
    """DistributedRateLimiter covers Redis Lua, ZSET fallback, failover, and local LRU."""
    limiter = DistributedRateLimiter(max_requests=2, window_seconds=10.0, max_local_keys=2)

    class _LuaRedis:
        def __init__(self) -> None:
            self.calls = 0

        async def eval(self, *_args: Any) -> list[int]:
            self.calls += 1
            return [1, 0] if self.calls == 1 else [0, 7]

    limiter.set_redis_client(_LuaRedis())
    assert await limiter.check_and_record("t1") == (True, 0)
    assert await limiter.check_and_record("t1") == (False, 7)

    class _ZsetRedis:
        def __init__(self) -> None:
            self.count = 0

        def zremrangebyscore(self, *_a: Any) -> int:
            return 0

        def zcard(self, *_a: Any) -> int:
            return self.count

        def zadd(self, *_a: Any) -> int:
            self.count += 1
            return 1

        def expire(self, *_a: Any) -> bool:
            return True

    limiter.set_redis_client(_ZsetRedis())
    assert await limiter.check_and_record("t2") == (True, 0)
    assert await limiter.check_and_record("t2") == (True, 0)
    allowed_z, retry_z = await limiter.check_and_record("t2")
    assert allowed_z is False and retry_z >= 1

    class _BrokenRedis:
        async def eval(self, *_a: Any) -> Any:
            raise ConnectionError("redis down")

    limiter.set_redis_client(_BrokenRedis())
    # Fails over to local LRU limiter and enforces max_local_keys=2 + max_requests=2
    assert await limiter.check_and_record("k1") == (True, 0)
    assert await limiter.check_and_record("k2") == (True, 0)
    assert await limiter.check_and_record("k3") == (True, 0)  # Evicts k1
    assert await limiter.check_and_record("k3") == (True, 0)
    allowed_loc, retry_loc = await limiter.check_and_record("k3")
    assert allowed_loc is False and retry_loc >= 1


@pytest.mark.security
def test_policy_engine_backends_cache_and_fail_closed_validation(tmp_path: Any) -> None:
    """PolicyEngine covers cedarpy object/dict/error, cedar CLI subprocess, and numeric guards."""
    PolicyEngine.clear_policy_cache()

    with pytest.raises(FileNotFoundError):
        PolicyEngine(policies_file=tmp_path / "missing.cedar")

    agent = Agent(
        id="discovery-001",
        role=AgentRole(name="discovery", trust_level=TrustLevel.MEDIUM),
        version="0.1.0",
        cost_budget=Decimal("10.0"),
        allowed_environments={"sandbox"},
    )
    tool = Tool(
        name="knowledge_base",
        classification=Classification.READ,
        risk_level=RiskLevel.LOW,
        data_access={"filesystem"},
        requires_approval=False,
    )
    ctx_ok = AuthorizationContext(
        environment="sandbox",
        stage="discovery",
        cost_so_far=Decimal("0.0"),
        iteration_count=1,
        has_human_approval=False,
    )

    # 1. Native cedarpy object-style allow + dict-style deny + exception fallback
    obj_cedarpy = SimpleNamespace(
        is_authorized=lambda *_a: SimpleNamespace(
            allowed=True, diagnostics=SimpleNamespace(reason=["policy0"])
        )
    )
    eng_obj = PolicyEngine(cedarpy_module=obj_cedarpy)
    assert eng_obj.active_backend == "cedarpy_rust"
    dec_allow = eng_obj.authorize(principal=agent, action="query", resource=tool, context=ctx_ok)
    assert dec_allow.decision == Decision.ALLOW
    assert dec_allow.policies_matched == ["policy0"]

    dict_cedarpy = SimpleNamespace(
        is_authorized=lambda *_a: {"decision": "Deny", "policies": ["forbid_prod"]}
    )
    eng_dict = PolicyEngine(cedarpy_module=dict_cedarpy)
    dec_deny = eng_dict.authorize(principal=agent, action="query", resource=tool, context=ctx_ok)
    assert dec_deny.decision == Decision.DENY
    assert dec_deny.policies_matched == ["forbid_prod"]

    err_cedarpy = SimpleNamespace(
        is_authorized=lambda *_a: (_ for _ in ()).throw(RuntimeError("cedarpy boom"))
    )
    eng_err = PolicyEngine(cedarpy_module=err_cedarpy)
    dec_fb = eng_err.authorize(principal=agent, action="query", resource=tool, context=ctx_ok)
    assert dec_fb.decision == Decision.ALLOW

    # 2. Fail-closed numeric validation (NaN / non-finite / negative costBudget / iterationCount)
    dec_nan = eng_obj.authorize(
        principal="discovery_agent",
        action="query",
        resource="knowledge_base",
        context={"environment": "sandbox", "stage": "discovery", "cost_so_far": float("nan")},
    )
    assert dec_nan.decision == Decision.DENY
    dec_neg_iter = eng_obj.authorize(
        principal="build_agent",
        action="execute",
        resource="sandbox",
        context={"environment": "sandbox", "stage": "build", "iteration_count": -1},
    )
    assert dec_neg_iter.decision == Decision.DENY

    # 3. External cedar CLI backend (validate + authorize + timeout fallback)
    PolicyEngine.clear_policy_cache()
    with (
        patch.object(PolicyEngine, "_resolve_cedarpy", return_value=None),
        patch.object(PolicyEngine, "_resolve_cedar_bin", return_value="/usr/bin/cedar"),
        patch(
            "product_value_system.policy.engine.subprocess.run",
            side_effect=[
                SimpleNamespace(returncode=1, stdout="", stderr="warn"),
                SimpleNamespace(
                    returncode=0,
                    stdout=json.dumps({"decision": "Allow", "reason": "cli", "policies": ["p1"]}),
                    stderr="",
                ),
                subprocess.TimeoutExpired(cmd="cedar", timeout=5),
            ],
        ),
    ):
        eng_cli = PolicyEngine()
        assert eng_cli.active_backend == "cedar_cli"
        cli_allow = eng_cli.authorize(
            principal=agent, action="query", resource=tool, context=ctx_ok
        )
        assert cli_allow.decision == Decision.ALLOW and cli_allow.reason == "cli"
        cli_fb = eng_cli.authorize(
            principal=agent, action="query", resource=tool, context=ctx_ok
        )
        assert cli_fb.decision == Decision.ALLOW

    PolicyEngine.clear_policy_cache()
    with (
        patch.object(PolicyEngine, "_resolve_cedarpy", return_value=None),
        patch.object(PolicyEngine, "_resolve_cedar_bin", return_value=None),
    ):
        eng_py = PolicyEngine()
        assert eng_py.active_backend == "python_fallback"
