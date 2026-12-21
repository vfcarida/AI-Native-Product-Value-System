# AGENTS.md — AI-Native Product Value System

## Repository Mission & Architecture
This repository implements the **AI-Native Product Value System** — an enterprise Internal Engineering Platform (Agentic IDP) and deterministic control plane covering Product Discovery, Spec Studio, Delivery Board, AI Fabric Nested Loops (Loops 1–5), Maturity Scorecards, Self-Service Actions, FinOps, OWASP LLM 10/10 security, and Causal Post-Launch ROI.

- **Backend (`src/product_value_system/`)**: Python 3.12+, FastAPI ASGI control plane (`api/app_factory.py`), PostgreSQL 16 + RLS + SQLite parity, Cedar Policy Engine (`policies/agent_authorization.cedar`), `ModelGateway`, and Temporal/Local workers.
- **Web Portal (`web/`)**: Next.js 15 App Router, TypeScript strict, Tailwind CSS v4, Zero-Token `HttpOnly` OIDC PKCE BFF (`/api/auth/*`, `/api/proxy/*`), Vitest, and Playwright Chromium E2E.
- **Infrastructure (`deploy/`)**: Hardened Helm charts (`values-security-enhanced.yaml`, gVisor `runsc`), Terraform EKS modules, Docker Compose (`oidc` and `staging` profiles), and GitHub Actions CI.

## Deterministic Inner Loop Commands
- **Python Lint**: `ruff check --line-length 100 src tests`
- **Typecheck**: `mypy src/product_value_system`
- **Docstring Coverage**: `interrogate -v -f 90 src/product_value_system`
- **Complexity & Quality Gates**: `python scripts/check_quality_gates.py` (keep all new/modified functions `CC <= 15`)
- **Cedar Policy Sync**: `python scripts/validate-policy-sync.py` (must stay `25/25` / `100%`)
- **Secret Scan**: `python -m product_value_system.security.detect_secrets`
- **Web Checks**: `npm --prefix web run typecheck`, `npm --prefix web run lint`, `npm --prefix web test`, `npm --prefix web run build`
- **Browser E2E**: `npm --prefix web run test:e2e` and `npm --prefix web run test:e2e:oidc`

<!-- paths: src/product_value_system/api/**, src/product_value_system/persistence/** -->
### Backend Control Plane & Persistence Rules
- Maintain strict multi-tenant isolation (`tenant_id` scoping + PostgreSQL RLS parity) across SQLite and PostgreSQL stores.
- Preserve **Slim ASGI Boot**: never eagerly import heavy ML libraries (`numpy`, `pandas`, `scipy`, `sklearn`, `spacy`, `presidio_analyzer`) at module import time.
- Offload blocking `sqlite3` calls inside `async def` via `asyncio.to_thread` protected by a lock.
- Regenerate `web/openapi.json` via `python scripts/export-openapi.py --out web/openapi.json` whenever API routes or schemas change.

<!-- paths: web/** -->
### Web Portal & Zero-Token BFF Rules
- Never expose OIDC JWTs, refresh tokens, or Control Plane API keys to client-side JavaScript (`document.cookie` must remain token-free).
- Proxy all backend calls through `/api/proxy/*` (respecting `web/src/lib/auth/proxy-allowlist.ts`) and keep Same-Origin CSRF checks active on all mutating routes.
- Ensure every interactive page works cleanly in both local dev sessions and Enterprise OIDC PKCE sessions.

## Mandatory Agent Guardrails
- Never commit secrets, real tokens, or high-entropy credential fixtures; always respect `.git/hooks/pre-commit`.
- Never weaken, skip, or delete existing tests to make CI pass.
- Open Draft Pull Requests only; production merges always require human review and quorum approval.
