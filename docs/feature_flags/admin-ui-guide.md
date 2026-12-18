# Feature Flags Admin UI Guide (W3-03 / Wave 9.2)

The Feature Flags administration console is integrated directly into the unified **Next.js 15 Control Plane Portal** (`web/src/app/flags/page.tsx`) at `/flags`. All browser requests flow through the server-side BFF proxy (`/api/proxy/api/v1/flags`) backed by HMAC-signed `HttpOnly` session cookies—eliminating `sessionStorage` credential exposure and `?token=` WebSocket query strings.

## Running Locally

```bash
# 1. Start the Control Plane API (mounts /api/v1/flags automatically)
uvicorn product_value_system.api.app_factory:create_production_app --factory --port 8000

# 2. Start the unified Next.js 15 BFF Portal
cd web
npm install
npm run dev
```

Open `http://localhost:3000/flags`. Set `PVS_API_BASE_URL` on the Next.js server if the FastAPI backend runs on a different host/port.

## Authentication & RBAC

- **Production**: Sign in via OIDC PKCE (`/api/auth/login`). The BFF stores the access token in an `HttpOnly`, HMAC-signed `pvs_session` cookie and injects `Authorization: Bearer` server-side.
- **Local Development**: Enable `PVS_ALLOW_DEV_LOGIN=true` on the portal and `PVS_ALLOW_ANONYMOUS_DEV=true` (or configure `PVS_API_KEYS_JSON`) on the backend.
- **Permissions**:
  - `flags:read` (`viewer`, `appsec`, `developer`, `approver`, `admin`, `platform_admin`): list, inspect, evaluate, analytics, and audit log.
  - `flags:write` (`developer`, `approver`, `admin`, `platform_admin`): create, update rollout, toggle kill switch, replace targeting rules, delete, and ingest evaluations. Every mutation writes an HMAC-signed audit log entry.

## Console Capabilities (`/flags`)

- **Flag Catalog & Filters**: Full-text search across key/name/description, status filter (`All` / `Enabled` / `Disabled`), optional 10-second auto-refresh over the BFF, inline kill-switch toggle, quick rollout buttons (`0%`, `10%`, `25%`, `50%`, `100%`), and delete control.
- **Create Flag Form**: Creates a flag with lowercase slug key, display name, initial rollout percentage, tags, and immediate enablement toggle.
- **Live Inspector Panel**:
  - **Live Evaluator**: Test any `user_id` + JSON attributes payload directly against `GET /api/v1/flags/{key}/evaluate`.
  - **Analytics**: View live evaluation counts and variant distributions.
  - **Audit Trail**: Inspect recent mutation history (`created`, `updated`, `toggled`, `deleted`) with actor attribution.
