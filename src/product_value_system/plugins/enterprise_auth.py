"""Reference Enterprise ``AuthPort`` verifying signed federated assertions (v7.2.0)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException

from product_value_system.api.auth import DEFAULT_ROLE_PERMISSIONS, TenantContext

ENTERPRISE_ASSERTION_HEADER = "x-pvs-enterprise-assertion"


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(token: str) -> bytes:
    padding = "=" * (-len(token) % 4)
    return base64.urlsafe_b64decode(token + padding)


@dataclass(frozen=True)
class EnterpriseGroupMapping:
    """Maps an IdP group claim (Entra ID / Okta) to a tenant squad and RBAC role."""

    tenant_id: str
    role: str
    extra_permissions: frozenset[str] = frozenset()


class EnterpriseSignedHeaderAuthAdapter:
    """Reference ``AuthPort`` verifying HMAC-SHA256 signed federated assertions."""

    def __init__(
        self,
        *,
        signing_secret: str,
        issuer: str = "https://idp.enterprise.internal",
        group_mappings: Mapping[str, EnterpriseGroupMapping],
        header_name: str = ENTERPRISE_ASSERTION_HEADER,
        clock_skew_seconds: int = 30,
    ) -> None:
        if len(signing_secret) < 16:
            raise ValueError("signing_secret must be at least 16 characters")
        self._secret = signing_secret.encode("utf-8")
        self.issuer = issuer
        self.group_mappings = dict(group_mappings)
        self.header_name = header_name.lower()
        self.clock_skew_seconds = max(0, int(clock_skew_seconds))

    def issue_assertion(
        self,
        *,
        user_id: str,
        groups: list[str],
        ttl_seconds: int = 300,
        now: float | None = None,
    ) -> str:
        """Create a signed enterprise assertion token for testing or gateway forwarding."""
        issued = int(time.time() if now is None else now)
        payload = {
            "iss": self.issuer,
            "sub": user_id,
            "groups": list(groups),
            "iat": issued,
            "exp": issued + int(ttl_seconds),
        }
        encoded = _b64url_encode(
            json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        )
        sig = hmac.new(self._secret, encoded.encode("ascii"), hashlib.sha256).hexdigest()
        return f"{encoded}.{sig}"

    def _parse_and_verify_token(self, raw_token: str) -> dict[str, Any]:
        if "." not in raw_token:
            raise HTTPException(status_code=401, detail="Malformed enterprise assertion")
        encoded, provided_sig = raw_token.rsplit(".", 1)
        expected_sig = hmac.new(
            self._secret, encoded.encode("ascii"), hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(provided_sig, expected_sig):
            raise HTTPException(status_code=401, detail="Invalid enterprise assertion signature")
        try:
            payload = json.loads(_b64url_decode(encoded).decode("utf-8"))
        except Exception as exc:
            raise HTTPException(status_code=401, detail="Corrupt enterprise assertion") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=401, detail="Invalid enterprise assertion payload")
        return payload

    def _resolve_mapping(self, groups: list[str]) -> EnterpriseGroupMapping:
        for group in groups:
            mapping = self.group_mappings.get(group)
            if mapping is not None:
                return mapping
        raise HTTPException(
            status_code=403,
            detail="Authenticated enterprise identity is not mapped to any authorized tenant group",
        )

    def authenticate(self, request: Any) -> TenantContext:
        """Authenticate an inbound request via signed enterprise assertion (fail-closed)."""
        headers = getattr(request, "headers", {})
        raw_token = headers.get(self.header_name) or headers.get(self.header_name.title())
        if not raw_token or not isinstance(raw_token, str):
            raise HTTPException(status_code=401, detail="Missing enterprise identity assertion")

        payload = self._parse_and_verify_token(raw_token.strip())
        if payload.get("iss") != self.issuer:
            raise HTTPException(status_code=401, detail="Untrusted enterprise assertion issuer")

        exp = payload.get("exp")
        if not isinstance(exp, (int, float)) or exp + self.clock_skew_seconds < time.time():
            raise HTTPException(status_code=401, detail="Expired enterprise identity assertion")

        user_id = str(payload.get("sub", "")).strip()
        raw_groups = payload.get("groups", [])
        if not user_id or not isinstance(raw_groups, list):
            raise HTTPException(status_code=401, detail="Incomplete enterprise identity claims")

        groups = [str(g) for g in raw_groups if isinstance(g, str) and g.strip()]
        mapping = self._resolve_mapping(groups)
        base_perms = DEFAULT_ROLE_PERMISSIONS.get(mapping.role, frozenset({"runs:read"}))
        return TenantContext(
            tenant_id=mapping.tenant_id,
            user_id=user_id,
            role=mapping.role,
            permissions=base_perms | mapping.extra_permissions,
            auth_method="enterprise_signed_assertion",
            groups=frozenset(groups),
        )


__all__ = [
    "ENTERPRISE_ASSERTION_HEADER",
    "EnterpriseGroupMapping",
    "EnterpriseSignedHeaderAuthAdapter",
]
