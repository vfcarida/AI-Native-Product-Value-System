"""Real RFC 7636 PKCE + RS256 JWKS OIDC Identity Provider for Playwright E2E (Wave 15).

Generates an ephemeral RSA-2048 keypair on startup (zero keys stored in Git), serves
``/.well-known/openid-configuration``, ``/jwks.json``, interactive ``/authorize`` login,
and ``/token`` (both ``authorization_code`` with strict S256 PKCE verification and
``refresh_token`` rotation).
"""

from __future__ import annotations

import base64
import hashlib
import html
import os
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import jwt as pyjwt
import uvicorn
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, Form, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

PORT = int(os.environ.get("PVS_E2E_OIDC_PORT", "8019"))
ISSUER = f"http://127.0.0.1:{PORT}"
KEY_ID = "pvs-e2e-rsa-1"
CLIENT_ID = os.environ.get("PVS_E2E_OIDC_CLIENT_ID", "pvs-web-portal")

_PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_PUBLIC_NUMBERS = _PRIVATE_KEY.public_key().public_numbers()


def _int_to_b64url(val: int) -> str:
    raw = val.to_bytes((val.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


_JWK: dict[str, Any] = {
    "kty": "RSA",
    "use": "sig",
    "alg": "RS256",
    "kid": KEY_ID,
    "n": _int_to_b64url(_PUBLIC_NUMBERS.n),
    "e": _int_to_b64url(_PUBLIC_NUMBERS.e),
}

_PERSONAS: dict[str, dict[str, Any]] = {
    "tech-lead-1": {
        "sub": "oidc-tech-lead-1",
        "email": "tech-lead-1@internal.corp",
        "name": "Ana Silva (OIDC SSO)",
        "groups": ["pvs-squad-payments-core-admin", "pvs-role-platform-admin"],
    },
    "viewer-1": {
        "sub": "oidc-viewer-1",
        "email": "viewer-1@internal.corp",
        "name": "Lucas Viewer (OIDC SSO)",
        "groups": ["pvs-squad-checkout-viewer"],
    },
}

_AUTH_CODES: dict[str, dict[str, Any]] = {}
_REFRESH_TOKENS: dict[str, dict[str, Any]] = {}

app = FastAPI(title="PVS E2E RS256 OIDC Identity Provider")


def _mint_tokens(persona_key: str, audience: str, *, nonce: str = "") -> dict[str, Any]:
    """Mint signed RS256 ``id_token``, ``access_token``, and opaque ``refresh_token``."""
    persona = _PERSONAS[persona_key]
    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": ISSUER,
        "aud": audience,
        "sub": persona["sub"],
        "email": persona["email"],
        "name": persona["name"],
        "groups": persona["groups"],
        "iat": now,
        "exp": now + 3600,
        "jti": secrets.token_hex(8),
    }
    if nonce:
        claims["nonce"] = nonce
    signed = str(
        pyjwt.encode(claims, _PRIVATE_KEY, algorithm="RS256", headers={"kid": KEY_ID})
    )
    refresh_tok = f"rt_{secrets.token_urlsafe(24)}"
    _REFRESH_TOKENS[refresh_tok] = {"persona": persona_key, "audience": audience}
    return {
        "token_type": "Bearer",
        "expires_in": 3600,
        "access_token": signed,
        "id_token": signed,
        "refresh_token": refresh_tok,
    }


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    """Readiness probe for Playwright webServer orchestration."""
    return {"status": "ok", "issuer": ISSUER}


@app.get("/.well-known/openid-configuration")
async def openid_configuration() -> dict[str, Any]:
    """Standard OIDC Provider Metadata discovery document."""
    return {
        "issuer": ISSUER,
        "authorization_endpoint": f"{ISSUER}/authorize",
        "token_endpoint": f"{ISSUER}/token",
        "jwks_uri": f"{ISSUER}/jwks.json",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "subject_types_supported": ["public"],
        "id_token_signing_alg_values_supported": ["RS256"],
        "code_challenge_methods_supported": ["S256"],
    }


@app.get("/jwks.json")
async def jwks() -> dict[str, Any]:
    """Publish ephemeral RSA-2048 public JWK for backend ``JWKSKeyResolver``."""
    return {"keys": [_JWK]}


@app.get("/authorize", response_class=HTMLResponse)
async def authorize_page(
    client_id: str = Query(...),
    redirect_uri: str = Query(...),
    state: str = Query(...),
    code_challenge: str = Query(...),
    code_challenge_method: str = Query("S256"),
    nonce: str = Query(""),
) -> HTMLResponse:
    """Render interactive Enterprise SSO persona login page."""
    if client_id != CLIENT_ID:
        raise HTTPException(status_code=400, detail="Unknown OIDC client_id")
    if code_challenge_method != "S256":
        raise HTTPException(status_code=400, detail="PKCE S256 is required")

    page = f"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Enterprise SSO — PVS OIDC IdP</title></head>
<body style="font-family:sans-serif;background:#0f172a;color:#f8fafc;padding:2rem;">
  <h1>Enterprise OIDC Identity Provider (RS256 + PKCE S256)</h1>
  <p>Select a corporate identity to authenticate to <strong>{html.escape(client_id)}</strong>:</p>
  <form method="post" action="/authorize/approve" style="display:flex;gap:1rem;margin-top:1.5rem;">
    <input type="hidden" name="client_id" value="{html.escape(client_id)}" />
    <input type="hidden" name="redirect_uri" value="{html.escape(redirect_uri)}" />
    <input type="hidden" name="state" value="{html.escape(state)}" />
    <input type="hidden" name="code_challenge" value="{html.escape(code_challenge)}" />
    <input type="hidden" name="nonce" value="{html.escape(nonce)}" />
    <button type="submit" name="persona" value="tech-lead-1" data-testid="idp-login-admin"
      style="padding:12px 20px;background:#4f46e5;color:#fff;border:0;border-radius:8px;">
      Sign in as Ana Silva (payments-core / platform_admin)
    </button>
    <button type="submit" name="persona" value="viewer-1" data-testid="idp-login-viewer"
      style="padding:12px 20px;background:#334155;color:#fff;border:0;border-radius:8px;">
      Sign in as Lucas Viewer (checkout / viewer)
    </button>
  </form>
</body>
</html>"""
    return HTMLResponse(page)


@app.post("/authorize/approve")
async def authorize_approve(
    client_id: str = Form(...),
    redirect_uri: str = Form(...),
    state: str = Form(...),
    code_challenge: str = Form(...),
    nonce: str = Form(""),
    persona: str = Form("tech-lead-1"),
) -> RedirectResponse:
    """Issue a one-time PKCE-bound authorization code and redirect to the BFF callback."""
    if persona not in _PERSONAS:
        raise HTTPException(status_code=400, detail="Unknown persona")
    code = f"code_{secrets.token_urlsafe(16)}"
    _AUTH_CODES[code] = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "code_challenge": code_challenge,
        "nonce": nonce,
        "persona": persona,
        "created_at": time.time(),
    }
    sep = "&" if "?" in redirect_uri else "?"
    return RedirectResponse(
        url=f"{redirect_uri}{sep}{urlencode({'code': code, 'state': state})}",
        status_code=302,
    )


@app.post("/token")
async def token_endpoint(
    grant_type: str = Form(...),
    client_id: str = Form(...),
    code: str = Form(""),
    redirect_uri: str = Form(""),
    code_verifier: str = Form(""),
    refresh_token: str = Form(""),
) -> JSONResponse:
    """Verify RFC 7636 PKCE S256 or rotate refresh tokens and issue signed RS256 JWTs."""
    if client_id != CLIENT_ID:
        raise HTTPException(status_code=401, detail="Invalid client_id")

    if grant_type == "authorization_code":
        entry = _AUTH_CODES.pop(code, None)
        if not entry or entry["redirect_uri"] != redirect_uri:
            raise HTTPException(status_code=400, detail="Invalid authorization code")
        computed = (
            base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode("ascii")).digest())
            .rstrip(b"=")
            .decode("ascii")
        )
        if not secrets.compare_digest(computed, entry["code_challenge"]):
            raise HTTPException(status_code=400, detail="PKCE S256 code_verifier mismatch")
        return JSONResponse(
            _mint_tokens(entry["persona"], client_id, nonce=str(entry.get("nonce", "")))
        )

    if grant_type == "refresh_token":
        ref = _REFRESH_TOKENS.pop(refresh_token, None)
        if not ref:
            raise HTTPException(status_code=401, detail="Invalid or expired refresh_token")
        return JSONResponse(_mint_tokens(ref["persona"], ref["audience"]))

    raise HTTPException(status_code=400, detail=f"Unsupported grant_type: {grant_type}")


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
