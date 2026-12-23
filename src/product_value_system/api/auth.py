"""
Enterprise authentication (OIDC/JWT + constant-time API keys), multi-tenant
context propagation, and Redis-backed distributed rate limiting (EVO-P3-02).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import inspect
import json
import logging
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import httpx
from fastapi import HTTPException, Request

from product_value_system.idp.executors import validate_outbound_url

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TenantContext:
    """Verified caller identity, squad/tenant scope, OIDC groups, and RBAC permissions."""

    tenant_id: str
    user_id: str
    role: str
    permissions: frozenset[str]
    auth_method: str = "api_key"
    groups: frozenset[str] = frozenset()

    def has_permission(self, permission: str) -> bool:
        """Return whether has permission for ``TenantContext``.

        Args:
            permission: Input value for permission.

        Returns:
            bool: Computed result of ``has_permission``.
        """
        return "*" in self.permissions or permission in self.permissions


DEFAULT_ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "platform_admin": frozenset(
        {
            "runs:read",
            "runs:write",
            "runs:approve",
            "runs:approve_appsec",
            "agents:read",
            "audit:read",
            "gdpr:manage",
            "squads:read",
            "squads:write",
            "finops:read",
            "finops:override",
            "flags:read",
            "flags:write",
        }
    ),
    "admin": frozenset(
        {
            "runs:read",
            "runs:write",
            "runs:approve",
            "agents:read",
            "audit:read",
            "gdpr:manage",
            "squads:read",
            "squads:write",
            "finops:read",
            "finops:override",
            "flags:read",
            "flags:write",
        }
    ),
    "appsec": frozenset(
        {
            "runs:read",
            "runs:approve",
            "runs:approve_appsec",
            "agents:read",
            "audit:read",
            "squads:read",
            "finops:read",
            "flags:read",
        }
    ),
    "approver": frozenset(
        {
            "runs:read",
            "runs:write",
            "runs:approve",
            "agents:read",
            "squads:read",
            "finops:read",
            "flags:read",
            "flags:write",
        }
    ),
    "developer": frozenset(
        {
            "runs:read",
            "runs:write",
            "agents:read",
            "squads:read",
            "finops:read",
            "flags:read",
            "flags:write",
        }
    ),
    "viewer": frozenset({"runs:read", "agents:read", "squads:read", "flags:read"}),
}

_ROLE_PRECEDENCE: dict[str, int] = {
    "viewer": 10,
    "developer": 20,
    "approver": 30,
    "appsec": 40,
    "admin": 50,
    "platform_admin": 60,
}


_KNOWN_PVS_PERMISSIONS: frozenset[str] = frozenset().union(
    *DEFAULT_ROLE_PERMISSIONS.values(),
    {"audit:self", "compliance:admin", "*"},
)


@dataclass(frozen=True)
class OIDCGroupMappingConfig:
    """
    Maps corporate Entra ID / Okta OIDC ``groups`` claims to internal engineering
    ``squad_id`` (``tenant_id``) and RBAC ``role``.

    Supports both:
    - Explicit mapping entries (e.g. ``{"sg-pvs-payments-lead": {"squad_id": "payments"}}``)
    - Convention-based group names: ``pvs-squad-<squad>-<role>`` and ``pvs-role-<role>``
    """

    group_map: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    groups_claim: str = "groups"
    default_squad: str = ""

    @staticmethod
    def _extract_groups(raw_groups: Any) -> list[str]:
        if isinstance(raw_groups, str):
            return [g.strip() for g in raw_groups.split(",") if g.strip()]
        if isinstance(raw_groups, list):
            return [str(g).strip() for g in raw_groups if str(g).strip()]
        return []

    @staticmethod
    def _higher_role(current: str | None, candidate: str) -> str | None:
        norm = candidate.strip().lower()
        if norm not in _ROLE_PRECEDENCE:
            return current
        if current is None or _ROLE_PRECEDENCE[norm] > _ROLE_PRECEDENCE[current]:
            return norm
        return current

    @staticmethod
    def _parse_squad_group(rest: str) -> tuple[str | None, str | None]:
        suffix_roles = {
            "viewer": "viewer",
            "dev": "developer",
            "developer": "developer",
            "lead": "approver",
            "approver": "approver",
            "appsec": "appsec",
            "admin": "admin",
        }
        parts = rest.rsplit("-", 1)
        if len(parts) == 2 and parts[1] in suffix_roles:
            return parts[0] or None, suffix_roles[parts[1]]
        return (rest or None), None

    def resolve(self, claims: Mapping[str, Any]) -> tuple[str | None, str | None, frozenset[str]]:
        """Resolve squad, highest role, and raw group set from OIDC token claims."""
        groups_list = self._extract_groups(claims.get(self.groups_claim) or claims.get("roles"))
        resolved_squad: str | None = None
        resolved_role: str | None = None

        for grp in groups_list:
            explicit = self.group_map.get(grp)
            if explicit:
                if explicit.get("squad_id") and not resolved_squad:
                    resolved_squad = str(explicit["squad_id"]).strip()
                if explicit.get("role"):
                    resolved_role = self._higher_role(resolved_role, str(explicit["role"]))
                continue

            lower = grp.lower()
            if lower.startswith("pvs-role-"):
                resolved_role = self._higher_role(
                    resolved_role, lower.removeprefix("pvs-role-").replace("-", "_")
                )
            elif lower.startswith("pvs-squad-"):
                squad_part, role_part = self._parse_squad_group(lower.removeprefix("pvs-squad-"))
                if squad_part and not resolved_squad:
                    resolved_squad = squad_part
                if role_part:
                    resolved_role = self._higher_role(resolved_role, role_part)

        return (resolved_squad or self.default_squad or None), resolved_role, frozenset(groups_list)


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode((segment + padding).encode("ascii"))


def create_hs256_jwt(
    claims: Mapping[str, Any],
    secret: str,
    *,
    expires_in_seconds: int = 3600,
) -> str:
    """Mint a standards-compliant HS256 JWT (for tests, local dev, and internal service tokens)."""
    now = int(time.time())
    payload: dict[str, Any] = dict(claims)
    payload.setdefault("iat", now)
    payload.setdefault("exp", now + expires_in_seconds)

    header_b64 = _b64url_encode(
        json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8")
    )
    payload_b64 = _b64url_encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header_b64}.{payload_b64}.{_b64url_encode(sig)}"


def _validate_jwt_claims(
    payload: Mapping[str, Any],
    *,
    issuer: str | None,
    audience: str | None,
    leeway_seconds: int,
) -> None:
    """Validate JWT ``exp``, ``nbf``, ``iss``, and ``aud`` claims."""
    now = time.time()
    exp = payload.get("exp")
    if exp is None or not isinstance(exp, (int, float)):
        raise ValueError("JWT missing numeric exp claim")
    if now > float(exp) + leeway_seconds:
        raise ValueError("JWT token expired")

    nbf = payload.get("nbf")
    if nbf is not None and isinstance(nbf, (int, float)) and now < float(nbf) - leeway_seconds:
        raise ValueError("JWT token not yet valid")
    if issuer and payload.get("iss") != issuer:
        raise ValueError("JWT issuer mismatch")
    if not audience:
        return
    aud_claim = payload.get("aud")
    if isinstance(aud_claim, list):
        if audience not in aud_claim:
            raise ValueError("JWT audience mismatch")
    elif aud_claim != audience:
        raise ValueError("JWT audience mismatch")


def verify_hs256_jwt(
    token: str,
    secret: str,
    *,
    issuer: str | None = None,
    audience: str | None = None,
    leeway_seconds: int = 30,
) -> dict[str, Any]:
    """Verify an HS256 JWT in constant time (``alg``, ``exp``, ``nbf``, ``iss``, ``aud``)."""
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Malformed JWT structure")
    header_b64, payload_b64, sig_b64 = parts

    try:
        header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        provided_sig = _b64url_decode(sig_b64)
    except Exception as exc:
        raise ValueError("Invalid JWT encoding") from exc

    if not isinstance(header, dict) or header.get("alg") != "HS256":
        raise ValueError("Unsupported JWT algorithm")
    if not isinstance(payload, dict):
        raise ValueError("Invalid JWT payload")

    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    if not hmac.compare_digest(provided_sig, expected_sig):
        raise ValueError("Invalid JWT signature")

    _validate_jwt_claims(
        payload, issuer=issuer, audience=audience, leeway_seconds=leeway_seconds
    )
    return payload


class JWKSKeyResolver:
    """
    OAuth 2.1 / OIDC Dynamic JWKS Key Resolver with TTL caching and automatic
    cache-miss key rotation (``kid`` lookup -> refresh on unknown ``kid``).
    """

    def __init__(
        self,
        jwks_url: str,
        *,
        cache_ttl_seconds: float = 300.0,
        min_refresh_interval_seconds: float = 1.0,
        timeout: float = 5.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not jwks_url.strip():
            raise ValueError("jwks_url must be non-empty")
        cleaned_url = jwks_url.strip()
        validate_outbound_url(
            cleaned_url,
            allowed_hosts=("testserver",) if transport is not None else (),
            allow_http=True,
            resolve_dns=False,
        )
        self.jwks_url = cleaned_url
        self.cache_ttl_seconds = max(1.0, float(cache_ttl_seconds))
        self.min_refresh_interval_seconds = max(0.0, float(min_refresh_interval_seconds))
        self._timeout = float(timeout)
        self._transport = transport
        self._lock = threading.RLock()
        self._keys_by_kid: dict[str, dict[str, Any]] = {}
        self._expires_at: float = 0.0
        self._last_refresh_at: float = 0.0
        self.refresh_count: int = 0

    def _fetch_jwks(self) -> dict[str, dict[str, Any]]:
        validate_outbound_url(
            self.jwks_url,
            allowed_hosts=("testserver",) if self._transport is not None else (),
            allow_http=True,
            resolve_dns=self._transport is None,
        )
        client_kwargs: dict[str, Any] = {
            "timeout": httpx.Timeout(self._timeout),
            "follow_redirects": False,
        }
        if self._transport is not None:
            client_kwargs["transport"] = self._transport
        with httpx.Client(**client_kwargs) as client:
            resp = client.get(self.jwks_url)
            resp.raise_for_status()
            body = resp.json()
        keys_raw = body.get("keys")
        if not isinstance(keys_raw, list):
            raise ValueError("JWKS document missing 'keys' array")
        indexed: dict[str, dict[str, Any]] = {}
        for item in keys_raw:
            if isinstance(item, dict):
                kid = str(item.get("kid") or "").strip()
                if kid:
                    indexed[kid] = dict(item)
                elif len(keys_raw) == 1:
                    indexed["__default__"] = dict(item)
        return indexed

    def refresh(self, *, force: bool = False) -> dict[str, dict[str, Any]]:
        """Refresh JWK cache respecting TTL and anti-DoS minimum refresh interval."""
        with self._lock:
            now = time.monotonic()
            if not force and self._keys_by_kid and now < self._expires_at:
                return dict(self._keys_by_kid)
            if (
                self._last_refresh_at > 0.0
                and (now - self._last_refresh_at) < self.min_refresh_interval_seconds
                and self._keys_by_kid
            ):
                return dict(self._keys_by_kid)
            fetched = self._fetch_jwks()
            self._keys_by_kid = fetched
            self._last_refresh_at = now
            self._expires_at = now + self.cache_ttl_seconds
            self.refresh_count += 1
            return dict(self._keys_by_kid)

    def resolve_jwk(self, kid: str | None) -> dict[str, Any]:
        """Resolve JWK dict by ``kid``, performing one forced refresh on cache miss."""
        lookup = (kid or "").strip()
        keys = self.refresh(force=False)
        if lookup and lookup in keys:
            return keys[lookup]
        if not lookup and "__default__" in keys:
            return keys["__default__"]

        # Cache miss (possible IdP key rotation): force one refresh
        refreshed = self.refresh(force=True)
        if lookup and lookup in refreshed:
            return refreshed[lookup]
        if not lookup and "__default__" in refreshed:
            return refreshed["__default__"]
        raise ValueError(f"Unknown JWKS signing key id: {lookup or '<missing>'!r}")

    def verify_jwt(
        self,
        token: str,
        *,
        issuer: str | None = None,
        audience: str | None = None,
        allowed_algorithms: tuple[str, ...] = ("RS256", "ES256"),
    ) -> dict[str, Any]:
        """Verify an OIDC/OAuth 2.1 JWT against dynamically resolved JWKS keys."""
        try:
            import jwt as pyjwt
            from jwt import PyJWK
        except ImportError as exc:
            raise ValueError("PyJWT[crypto] required for JWKS OIDC verification") from exc

        header = pyjwt.get_unverified_header(token)
        alg = str(header.get("alg") or "")
        if alg not in allowed_algorithms:
            raise ValueError(f"Disallowed JWT algorithm: {alg!r}")
        kid = str(header.get("kid") or "").strip() or None

        jwk_dict = self.resolve_jwk(kid)
        signing_key = PyJWK.from_dict(jwk_dict).key
        decode_options: Any = {
            "require": ["exp"],
            "verify_aud": bool(audience),
            "verify_iss": bool(issuer),
        }
        decoded: dict[str, Any] = pyjwt.decode(
            token,
            signing_key,
            algorithms=[alg],
            issuer=issuer,
            audience=audience,
            options=decode_options,
        )
        return decoded


class ControlPlaneAuthenticator:
    """
    Authenticates incoming Control Plane HTTP requests via:
    1. OIDC/OAuth 2.1 JWT ``Authorization: Bearer <jwt>`` (dynamic JWKS, static pubkey, or HS256)
    2. Constant-time API keys mapped to ``TenantContext`` (``X-API-Key`` or ``Bearer``)
    """

    def __init__(
        self,
        *,
        api_keys: Mapping[str, TenantContext] | None = None,
        jwt_secret: str | None = None,
        jwt_public_key: str | None = None,
        jwt_issuer: str | None = None,
        jwt_audience: str | None = None,
        jwks_url: str | None = None,
        jwks_resolver: JWKSKeyResolver | None = None,
        jwks_cache_ttl_seconds: float = 300.0,
        oidc_group_mapping: OIDCGroupMappingConfig | None = None,
        allow_anonymous_dev: bool = False,
    ) -> None:
        self._api_keys: dict[str, TenantContext] = dict(api_keys or {})
        self.jwt_secret = jwt_secret or ""
        self.jwt_public_key = jwt_public_key or ""
        self.jwt_issuer = jwt_issuer
        self.jwt_audience = jwt_audience
        self.jwks_url = (jwks_url or "").strip()
        self._jwks_resolver: JWKSKeyResolver | None = jwks_resolver or (
            JWKSKeyResolver(self.jwks_url, cache_ttl_seconds=jwks_cache_ttl_seconds)
            if self.jwks_url
            else None
        )
        if self._jwks_resolver is not None and not self.jwks_url:
            self.jwks_url = self._jwks_resolver.jwks_url
        self._oidc_group_mapping = oidc_group_mapping or OIDCGroupMappingConfig()
        self.allow_anonymous_dev = allow_anonymous_dev

    @staticmethod
    def extract_credential(request: Request) -> tuple[str, bool]:
        """Return ``(credential, is_bearer)`` from ``X-API-Key`` or ``Authorization: Bearer``."""
        api_key_hdr = (request.headers.get("x-api-key") or "").strip()
        if api_key_hdr:
            return api_key_hdr, False
        auth_hdr = (request.headers.get("authorization") or "").strip()
        if auth_hdr.lower().startswith("bearer "):
            return auth_hdr[7:].strip(), True
        return "", False

    @staticmethod
    def _resolve_claim_permissions(
        claims: Mapping[str, Any], default_role_perms: frozenset[str]
    ) -> frozenset[str]:
        """Extract explicit PVS permissions or scope-filtered permissions from JWT claims."""
        explicit_perms = claims.get("permissions")
        if isinstance(explicit_perms, list) and explicit_perms:
            return frozenset(str(p) for p in explicit_perms)
        if isinstance(explicit_perms, str) and explicit_perms.strip():
            return frozenset(explicit_perms.split())

        raw_scopes = claims.get("scope") or claims.get("scp")
        tokens: list[str] = []
        if isinstance(raw_scopes, list):
            tokens = [str(p) for p in raw_scopes]
        elif isinstance(raw_scopes, str) and raw_scopes.strip():
            tokens = raw_scopes.split()
        pvs_scopes = frozenset(tok for tok in tokens if tok in _KNOWN_PVS_PERMISSIONS or ":" in tok)
        return pvs_scopes if pvs_scopes else default_role_perms

    def _claims_to_context(self, claims: Mapping[str, Any]) -> TenantContext:
        user_id = str(
            claims.get("sub") or claims.get("preferred_username") or claims.get("user_id") or ""
        ).strip()
        mapped_squad, mapped_role, groups = self._oidc_group_mapping.resolve(claims)
        tenant_id = str(
            claims.get("tenant_id")
            or claims.get("squad_id")
            or claims.get("org_id")
            or mapped_squad
            or ""
        ).strip()
        if not user_id or not tenant_id:
            raise ValueError("JWT missing required 'sub' or 'tenant_id'/'groups' claims")
        raw_role = str(claims.get("role") or "").strip().lower()
        role = raw_role or mapped_role or "developer"
        default_role_perms = DEFAULT_ROLE_PERMISSIONS.get(role, DEFAULT_ROLE_PERMISSIONS["viewer"])
        perms = self._resolve_claim_permissions(claims, default_role_perms)
        return TenantContext(
            tenant_id=tenant_id,
            user_id=user_id,
            role=role,
            permissions=perms,
            auth_method="jwt",
            groups=groups,
        )

    def _verify_jwt(self, token: str) -> TenantContext:
        if self._jwks_resolver is not None:
            if not self.allow_anonymous_dev and (not self.jwt_issuer or not self.jwt_audience):
                raise ValueError(
                    "OIDC verification requires both jwt_issuer and jwt_audience in non-dev mode"
                )
            decoded = self._jwks_resolver.verify_jwt(
                token,
                issuer=self.jwt_issuer,
                audience=self.jwt_audience,
            )
            return self._claims_to_context(decoded)
        if self.jwt_public_key:
            if not self.allow_anonymous_dev and (not self.jwt_issuer or not self.jwt_audience):
                raise ValueError(
                    "OIDC verification requires both jwt_issuer and jwt_audience in non-dev mode"
                )
            try:
                import jwt as pyjwt

                decode_options: Any = {
                    "verify_aud": bool(self.jwt_audience),
                    "verify_iss": bool(self.jwt_issuer),
                    "require": ["exp"],
                }
                decoded = pyjwt.decode(
                    token,
                    self.jwt_public_key,
                    algorithms=["RS256", "ES256"],
                    issuer=self.jwt_issuer,
                    audience=self.jwt_audience,
                    options=decode_options,
                )
                return self._claims_to_context(decoded)
            except ImportError as exc:
                raise ValueError("PyJWT required for asymmetric OIDC verification") from exc
        if self.jwt_secret:
            decoded = verify_hs256_jwt(
                token,
                self.jwt_secret,
                issuer=self.jwt_issuer,
                audience=self.jwt_audience,
            )
            return self._claims_to_context(decoded)
        raise ValueError("JWT verification not configured")

    def authenticate(self, request: Request) -> TenantContext:
        """Resolve and return verified ``TenantContext`` or raise HTTP 401."""
        credential, is_bearer = self.extract_credential(request)

        if not credential:
            if self.allow_anonymous_dev:
                dev_tenant = (request.headers.get("x-tenant-id") or "default").strip() or "default"
                return TenantContext(
                    tenant_id=dev_tenant,
                    user_id="dev-local",
                    role="admin",
                    permissions=DEFAULT_ROLE_PERMISSIONS["admin"],
                    auth_method="anonymous_dev",
                )
            raise HTTPException(status_code=401, detail="Authentication required")

        # 1. Constant-time API key match
        matched: TenantContext | None = None
        for registered_key, ctx in self._api_keys.items():
            if hmac.compare_digest(credential, registered_key):
                matched = ctx
        if matched is not None:
            return matched

        # 2. OIDC / JWT Bearer verification
        if is_bearer and credential.count(".") == 2:
            try:
                return self._verify_jwt(credential)
            except Exception as exc:
                logger.warning("JWT authentication rejected: %s", exc)
                raise HTTPException(status_code=401, detail="Invalid or expired token") from exc

        raise HTTPException(status_code=401, detail="Invalid credentials")


_REDIS_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window_start = tonumber(ARGV[2])
local max_requests = tonumber(ARGV[3])
local window_seconds = tonumber(ARGV[4])
local member = ARGV[5]

redis.call('ZREMRANGEBYSCORE', key, '-inf', window_start)
local count = redis.call('ZCARD', key)
if count >= max_requests then
    local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    local retry = math.max(1, math.ceil(window_seconds))
    if oldest and oldest[2] then
        retry = math.max(1, math.ceil(window_seconds - (now - tonumber(oldest[2]))))
    end
    return {0, retry}
end
redis.call('ZADD', key, now, member)
redis.call('EXPIRE', key, math.ceil(window_seconds) + 5)
return {1, 0}
"""


class DistributedRateLimiter:
    """
    Multi-replica sliding-window rate limiter supporting atomic Redis Lua ``EVAL``
    (when configured) with bounded LRU in-memory fallback for single-node dev/testing.
    """

    def __init__(
        self,
        *,
        max_requests: int = 120,
        window_seconds: float = 60.0,
        redis_client: Any | None = None,
        key_prefix: str = "pvs:ratelimit:",
        max_local_keys: int = 10_000,
    ) -> None:
        self.max_requests = max(1, int(max_requests))
        self.window_seconds = max(1.0, float(window_seconds))
        self._redis = redis_client
        self._key_prefix = key_prefix
        self._max_local_keys = max(1, int(max_local_keys))
        self._local_hits: OrderedDict[str, deque[float]] = OrderedDict()
        self._seq = 0

    def set_redis_client(self, redis_client: Any | None) -> None:
        """Attach or replace the async Redis client after lifespan startup."""
        self._redis = redis_client

    async def check_and_record(self, key: str) -> tuple[bool, int]:
        """Return ``(allowed, retry_after_seconds)`` across replicas."""
        if self._redis is not None:
            try:
                return await self._check_redis(key)
            except Exception as exc:
                logger.warning(
                    "Redis rate limiter unavailable (%s); falling back to local limiter", exc
                )
        return self._check_local(key)

    async def _check_redis(self, key: str) -> tuple[bool, int]:
        redis_client = self._redis
        assert redis_client is not None
        redis_key = f"{self._key_prefix}{key}"
        now = time.time()
        window_start = now - self.window_seconds
        self._seq += 1
        member = f"{now:.6f}-{self._seq}"

        async def _call(fn: Any, *args: Any) -> Any:
            res = fn(*args)
            return await res if inspect.isawaitable(res) else res

        eval_fn = getattr(redis_client, "eval", None)
        if callable(eval_fn):
            raw = await _call(
                eval_fn,
                _REDIS_SLIDING_WINDOW_LUA,
                1,
                redis_key,
                str(now),
                str(window_start),
                str(self.max_requests),
                str(self.window_seconds),
                member,
            )
            allowed = bool(int(raw[0]))
            retry_after = int(raw[1]) if len(raw) > 1 else 0
            return allowed, retry_after

        await _call(redis_client.zremrangebyscore, redis_key, "-inf", window_start)
        count = int(await _call(redis_client.zcard, redis_key))
        if count >= self.max_requests:
            return False, max(1, int(self.window_seconds))
        await _call(redis_client.zadd, redis_key, {member: now})
        await _call(redis_client.expire, redis_key, int(self.window_seconds) + 5)
        return True, 0

    def _check_local(self, key: str) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        bucket = self._local_hits.get(key)
        if bucket is None:
            if len(self._local_hits) >= self._max_local_keys:
                self._local_hits.popitem(last=False)
            bucket = deque()
            self._local_hits[key] = bucket
        else:
            self._local_hits.move_to_end(key)
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= self.max_requests:
            retry_after = max(1, int(self.window_seconds - (now - bucket[0])))
            return False, retry_after
        bucket.append(now)
        return True, 0
