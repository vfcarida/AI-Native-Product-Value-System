# How-To: Deploy with Enterprise OIDC PKCE, PostgreSQL 16 FORCE RLS, and Redis

This task-oriented guide configures multi-pod production isolation for the **AI-Native Product
Value System v7.6.0**.

## 1. Apply Cross-Dialect Alembic Migrations (`000 -> 019`)

Ensure your runtime database role is non-superuser (`NOBYPASSRLS`) and run migrations:

```bash
export PVS_DATABASE_URL="postgresql://pvs_app:***@postgres.internal:5432/pvs"
alembic upgrade head
alembic current
```

Migrations `017` (`ab1234567890`) through `019` (`cd3456789012`) enable `FORCE ROW LEVEL SECURITY`
with fail-closed `NULLIF(current_setting('app.current_tenant', true), '')` predicates across all
**60** multi-tenant tables (including Wave 25 calibration and Wave 26 PR governance tables). All
PostgreSQL stores share a single unified `asyncpg` pool.

## 2. Configure Zero-Token AEAD BFF and OIDC PKCE (`web/`)

Generate a 32-byte session secret and configure your identity provider (Entra ID, Okta, or Dex):

```bash
export PVS_WEB_SESSION_SECRET="$(openssl rand -hex 32)"
export PVS_WEB_PUBLIC_ORIGIN="https://portal.corp.internal"
export OIDC_ISSUER="https://login.microsoftonline.com/<tenant-id>/v2.0"
export OIDC_CLIENT_ID="<app-client-id>"
export OIDC_CLIENT_SECRET="<app-client-secret>"
export PVS_ALLOW_DEV_LOGIN="false"
```

Key v7.0.0 invariants enforced automatically:

- Session cookies are encrypted with **AES-256-GCM AEAD** (`v2.<iv>.<ct>.<tag>`) and never expose bearer tokens to browser JavaScript.
- `/api/proxy/*` fails closed with `HTTP 401` when unauthenticated (except credential-free `GET /health/*`).
- OIDC `id_token` signatures (`RS256`/`ES256`), `iss`, `aud`, `exp`, and PKCE `nonce` are verified via JWKS.
- Mutating requests require a verified Same-Origin `Origin`, `Referer`, or `Sec-Fetch-Site: same-origin` header.

## 3. Enable Redis Multi-Pod Coordination

Set `REDIS_URL` on all API pods to enable:

- Atomic Redis Lua sliding-window rate limiting (`DistributedRateLimiter`).
- Cross-pod SSE fan-out for Mission Collaboration and IDP live streams.
- Distributed `SET NX EX` leader election for `IDPBackgroundScheduler`.

## 4. Verify Day-2 Operational Posture

```bash
python scripts/day2-ops-verify.py --repo-root .
```
